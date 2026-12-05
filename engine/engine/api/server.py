"""Loopback-only HTTP server exposing the engine to the desktop app.

ADR-0003: local-only API, no remote servers. The server refuses to bind any
address other than a loopback one.

Run:  python -m engine.api.server            (default 127.0.0.1:47811)
      TMODEL_ENGINE_PORT=0 python -m engine.api.server   (any free port)
"""

from __future__ import annotations

import ipaddress
import json
import os
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from engine import core
from engine.api import import_route
from engine.api.reviews import ERROR_STATUS, MAX_BODY, OPERATIONS, ReviewAPI
from engine.review_workspace import ReviewError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 47811

# Origins the Tauri webview (production and `tauri dev`) may call from.
ALLOWED_ORIGINS = frozenset(
    {
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
        "http://localhost:1420",
        "http://127.0.0.1:1420",
    }
)


def allowed_origin(value: str | None) -> str | None:
    """The app's origin that `value` names, as this module's own string, or None. An
    answer's header carries that string, never the request's, so no request text reaches
    a header (CodeQL's response splitting check); the two are equal."""
    for origin in ALLOWED_ORIGINS:
        if value == origin:
            return origin
    return None


def _attack_paths(query: dict[str, str]) -> dict[str, Any]:
    if "file" not in query:
        raise ValueError("missing query parameter: file")
    return core.attack_paths(query["file"], query.get("goal"))


def _risk(query: dict[str, str]) -> dict[str, Any]:
    for parameter in ("file", "matrix"):
        if parameter not in query:
            raise ValueError(f"missing query parameter: {parameter}")
    return core.risk_assessments(query["file"], query["matrix"], query.get("goal"))


def _tara(query: dict[str, str]) -> dict[str, Any]:
    if set(query) - {"file", "matrix"}:
        raise ValueError("tara: only file and matrix query parameters are supported")
    for parameter in ("file", "matrix"):
        if parameter not in query:
            raise ValueError(f"missing query parameter: {parameter}")
    return core.collect_tara(query["file"], query["matrix"])


def _graph(query: dict[str, str]) -> dict[str, Any]:
    if "file" not in query:
        raise ValueError("missing query parameter: file")
    return core.model_graph(query["file"])


# Each route takes the query parameters; a ValueError becomes a 400 with its message,
# and core.Unavailable a 503 with its message.
ROUTES: dict[str, Callable[[dict[str, str]], dict[str, Any]]] = {
    "/health": lambda _q: core.health(),
    "/version": lambda _q: core.version(),
    "/models": lambda _q: core.list_models(),  # the example models a reader can open (#208)
    "/graph": _graph,
    "/coverage": core.requirement_coverage,
    "/attack-paths": _attack_paths,
    "/risk": _risk,  # explicit matrix profile, with unresolved/missing ratings visible (#63)
    "/tara": _tara,  # read-only collection; file writes happen only in the CLI (#181)
    "/library": core.library_records,  # filters: id, type, topic, status (#140)
    "/library/table": core.library_table,  # rows for the table views (#141, #58)
    "/weaknesses": core.weaknesses,  # the pinned CWE release: import report, or one entry (#144)
    "/weaknesses/table": core.weakness_table,  # rows for the weakness table view (#144, #234)
    "/weaknesses/relationships": core.weakness_relationships,  # by view, with inverses (#145)
    "/attack-patterns": core.attack_patterns,  # the pinned CAPEC release, or one entry (#244)
    "/attack-patterns/table": core.attack_pattern_table,  # rows for the CAPEC table view (#236)
    "/sdl": core.sdl,  # SDL program view; no file = list SDL models (DL-0043)
    "/proposals": core.pending_proposals,  # pending proposals + saved KG views (DL-0046)
}


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# The request headers each POST route accepts, for its CORS preflight (#287).
PREFLIGHT_HEADERS = {import_route.PATH: "Content-Type"}


class _ClientGone(Exception):
    """The client closed the connection part way through its request body: there is
    nobody to answer, so the request ends without a reply."""


class EngineHandler(BaseHTTPRequestHandler):
    server_version = "tmodel-engine"
    review_api: ReviewAPI | None = None
    # The Import New Product route (#287) runs only when the host enables it.
    import_enabled: bool = False
    # The host's AI project operations (#302, DL-0086): engine/api/ai_routes.py turns
    # this on with them.
    ai_operations: bool = False

    def handle(self) -> None:
        """Serve the connection. A client that goes away part way (a reset or a broken
        pipe) ends it quietly, on every route, the workspace routes' too, instead of
        printing a traceback for a reply nobody can read."""
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _local_host(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        return is_loopback(host)

    def do_OPTIONS(self) -> None:  # noqa: N802 (http.server naming)
        """The webview's CORS preflight, which a JSON POST needs. It is answered for the
        app's origins whether or not the route is enabled, so that the app reads the
        POST's `not_enabled` rather than a failed request."""
        headers = PREFLIGHT_HEADERS.get(self.path)
        if self.path in OPERATIONS and self.review_api is not None:
            headers = "Authorization, Content-Type"
        origin = allowed_origin(self.headers.get("Origin"))
        if headers is None or origin is None or not self._local_host():
            self._send_json(
                403, {"error": {"code": "permission_denied", "message": "Forbidden preflight."}}
            )
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", headers)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802 (http.server naming)
        if self.path in OPERATIONS:
            self._post_review()
            return
        try:
            if not self._local_host() or self.headers.get("Origin") not in (None, *ALLOWED_ORIGINS):
                raise import_route.ImportRouteError(
                    403, "permission_denied", "Forbidden host or origin."
                )
            if self.path != import_route.PATH:
                raise import_route.ImportRouteError(404, "not_found", "Unknown operation.")
            self._send_json(200, self._post_import())
        except _ClientGone:
            self.close_connection = True
        except import_route.ImportRouteError as exc:
            self._send_json(exc.status, exc.to_dict())
        except Exception:  # never drop the connection, and never send a path or a traceback
            self._send_json(
                500, {"error": {"code": "internal_error", "message": "The import failed."}}
            )

    def _post_review(self) -> None:
        try:
            if not self._local_host() or self.headers.get("Origin") not in (None, *ALLOWED_ORIGINS):
                raise ReviewError("permission_denied", "Forbidden host or origin.")
            if self.path not in OPERATIONS:
                self._send_json(
                    404, {"error": {"code": "not_found", "message": "Unknown operation."}}
                )
                return
            if self.review_api is None:
                raise ReviewError(
                    "workspace_failure", "Editable review sessions are not configured."
                )
            principal = self.review_api.authenticate(self.headers.get("Authorization", ""))
            if self.headers.get_content_type() != "application/json":
                raise ReviewError("validation_error", "Content-Type must be application/json.")
            lengths = self.headers.get_all("Content-Length", [])
            if (
                self.headers.get("Transfer-Encoding") is not None
                or len(lengths) != 1
                or len(lengths[0]) > 6
                or not lengths[0].isascii()
                or not lengths[0].isdigit()
                or not 0 < int(lengths[0])
            ):
                raise ReviewError(
                    "validation_error", "Provide a JSON body of at most 262144 bytes."
                )
            self.connection.settimeout(5)
            length = int(lengths[0])
            if length > MAX_BODY:
                # Drain only a bounded, modest oversize after authentication.
                # Closing with unread bytes can reset the TCP connection before
                # the frontend receives the structured validation error.
                if length <= 2 * MAX_BODY:
                    try:
                        self.rfile.read(length)
                    except OSError:
                        pass
                raise ReviewError(
                    "validation_error", "Provide a JSON body of at most 262144 bytes."
                )
            body = self.rfile.read(int(lengths[0]))
            if len(body) != int(lengths[0]):
                raise ReviewError("validation_error", "Incomplete request body.")
            self._send_json(200, self.review_api.dispatch(self.path, principal, body))
        except ReviewError as exc:
            self._send_json(ERROR_STATUS.get(exc.code, 503), exc.to_dict())
        except Exception:
            self._send_json(
                500, {"error": {"code": "internal_error", "message": "Review operation failed."}}
            )

    def _post_import(self) -> dict[str, Any]:
        lengths = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get("Transfer-Encoding") is not None
            or len(lengths) != 1
            or not lengths[0].isascii()
            or not lengths[0].isdigit()
            or len(lengths[0]) > 12
            or int(lengths[0]) == 0
        ):
            raise import_route.invalid("Send one JSON body with its Content-Length.")
        length = int(lengths[0])
        if length > import_route.MAX_BODY_BYTES:  # refused unread: the app checks sizes first
            raise import_route.invalid(
                f"The request is too large: each file may be at most {import_route.MAX_MIB} MiB."
            )
        # A client sends the whole body before it reads the answer, so every later refusal
        # reads and discards the body first; otherwise the client sees a closed connection.
        refusal = None
        if not self.import_enabled:
            refusal = import_route.ImportRouteError(
                503, "not_enabled", "Importing is not enabled in this engine."
            )
        elif self.headers.get_content_type() != "application/json":
            refusal = import_route.invalid("Content-Type must be application/json.")
        elif not import_route.acquire_slot():
            refusal = import_route.busy()
        if refusal is not None:
            self._drain(length, import_route.READ_SECONDS)
            raise refusal
        try:
            body = self._read_body(length, import_route.READ_SECONDS)
            return import_route.run_import(body)
        finally:
            import_route.release_slot()

    def _drain(self, length: int, seconds: float) -> None:
        """Read and discard a body the engine refuses, so that the client can read the
        refusal. Best effort, within `seconds`; nothing is kept."""
        deadline = time.monotonic() + seconds
        remaining = length
        try:
            while remaining:
                left = deadline - time.monotonic()
                if left <= 0:
                    return
                self.connection.settimeout(left)
                chunk = self.rfile.read1(min(remaining, 1024 * 1024))
                if not chunk:
                    return
                remaining -= len(chunk)
        except OSError:  # the deadline, or the client went away
            return
        finally:
            self.connection.settimeout(seconds)  # for sending the answer

    def _read_body(self, length: int, seconds: float) -> bytes:
        """The request body, all of which must arrive within `seconds`: one deadline for
        the whole body, so a client sending a byte at a time cannot hold the thread."""
        deadline = time.monotonic() + seconds
        chunks: list[bytes] = []
        remaining = length
        try:
            while remaining:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                self.connection.settimeout(left)
                chunk = self.rfile.read1(min(remaining, 1024 * 1024))
                if not chunk:
                    raise import_route.invalid("Incomplete request body.")
                chunks.append(chunk)
                remaining -= len(chunk)
        except TimeoutError:
            raise import_route.ImportRouteError(
                408, "request_timeout", f"The request did not arrive within {seconds} seconds."
            ) from None
        except OSError:  # the client reset the connection, or went away
            raise _ClientGone from None
        finally:
            self.connection.settimeout(seconds)  # for sending the answer
        return b"".join(chunks)

    def _send_json(self, status: int, payload: dict[str, Any], *, keep_alive: bool = False) -> None:
        try:
            body = json.dumps(payload).encode("utf-8")
        except (TypeError, ValueError):
            status, body = 500, b'{"error": "internal error: response not serialisable"}'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if keep_alive:
            self.send_header("Connection", "keep-alive")
        origin = allowed_origin(self.headers.get("Origin"))
        if origin is not None:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if not is_loopback(host):  # DNS rebinding: a foreign Host is not this app
            self._send_json(403, {"error": "forbidden host"})
            return
        try:
            url = urlsplit(self.path)
            if url.path == "/host/health":
                proof = getattr(self.review_api, "host_proof", None)
                if self.headers.get("Origin") is not None:
                    raise ReviewError(
                        "permission_denied", "Only the desktop host can verify its session."
                    )
                if proof is None:
                    raise ReviewError(
                        "workspace_failure", "Desktop project sessions are not configured."
                    )
                query = parse_qs(url.query, keep_blank_values=True)
                if set(query) != {"challenge"} or len(query["challenge"]) != 1:
                    raise ReviewError("validation_error", "Provide exactly one host challenge.")
                answer = proof(query["challenge"][0])
                keep_alive = (
                    self.headers.get("X-Tmodel-Project") == "1"
                    or self.headers.get("X-Tmodel-Import") == "1"
                    and self.import_enabled
                    or self.headers.get("X-Tmodel-Ai") == "1"
                    and self.ai_operations
                )
                if keep_alive:
                    # Native project grants, imports and AI project operations stay on the
                    # verified socket; an import or AI probe only when that is enabled.
                    # Ordinary health probes keep their existing close-after-reply behavior.
                    self.connection.settimeout(30)
                    self.close_connection = False
                self._send_json(200, answer, keep_alive=keep_alive)
                return
            route = ROUTES.get(url.path)
            if route is None:
                self._send_json(404, {"error": "not found", "path": self.path})
                return
            query = {k: v[-1] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
            status, payload = 200, route(query)
        except ReviewError as exc:
            status, payload = ERROR_STATUS.get(exc.code, 503), exc.to_dict()
        except ValueError as exc:
            status, payload = 400, {"error": str(exc)}
        except core.Unavailable as exc:
            status, payload = 503, {"error": str(exc)}
        except Exception as exc:  # never drop the connection: the CLI would say "not running"
            status, payload = 500, {"error": f"internal error: {type(exc).__name__}"}
        self._send_json(status, payload)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass  # quiet by default; the GUI polls /health


def make_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    import_enabled: bool = False,
    review_api: ReviewAPI | None = None,
) -> ThreadingHTTPServer:
    """Create (but do not start) the server. Raises ValueError for non-loopback hosts.
    `import_enabled` turns on the Import New Product route (#287)."""
    if not is_loopback(host):
        raise ValueError(
            f"refusing to bind non-loopback host {host!r}: the engine API is local-only"
        )
    # Per-server handler class: enabling the route on one server must not enable another.
    handler = type(
        "ConfiguredEngineHandler",
        (EngineHandler,),
        {"import_enabled": import_enabled, "review_api": review_api},
    )
    return ThreadingHTTPServer((host, port), handler)


def _shutdown_when_stdin_closes(httpd: ThreadingHTTPServer) -> None:
    """Stop the server once stdin reaches end-of-file.

    The desktop app holds the write end of the engine's stdin, so the pipe
    closes whenever the app exits, even if it crashes or is killed (#124).
    """

    def watch() -> None:
        try:
            while sys.stdin.buffer.read(4096):
                pass
        except (OSError, ValueError):
            pass
        httpd.shutdown()

    threading.Thread(target=watch, name="stdin-watch", daemon=True).start()


def make_desktop_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    host_token: str | None = None,
    import_enabled: bool = False,
    reviewer_identity: str | None = None,
    review_api: ReviewAPI | None = None,
) -> ThreadingHTTPServer:
    """Configure the actual workspace and native reviewer on one loopback server.

    No token means read-only startup. A token alone enables workspace operations;
    only the trusted host's OS-bound identity enables the review session as well.
    Validate the configuration before binding, never leaving a partial server.
    """
    from engine.api.host_reviews import HostReviewAPI
    from engine.api.workspace import check_host_token, install_workspace_routes
    from engine.model_workspace import ProjectWorkspace

    projects = None
    if host_token is not None:
        check_host_token(host_token)
        projects = ProjectWorkspace()
    if reviewer_identity is not None:
        if projects is None or review_api is not None:
            raise ValueError("A native reviewer requires one configured project workspace.")
        try:
            review_api = HostReviewAPI(
                projects, host_token, reviewer_identity, list_models=projects.list_models
            )
        except ReviewError as exc:
            raise ValueError(exc.message) from exc
    httpd = make_server(host, port, review_api=review_api, import_enabled=import_enabled)
    install_workspace_routes(httpd, projects, host_token)
    return httpd


def serve(
    host: str = DEFAULT_HOST,
    port: int | None = None,
    exit_with_parent: bool = False,
    *,
    host_token: str | None = None,
    import_enabled: bool = False,
    reviewer_identity: str | None = None,
    review_api: ReviewAPI | None = None,
    ai_enabled: bool = False,
) -> None:
    """Run one desktop API; workspace, review, import and AI remain opt-in."""
    from engine.api.ai_routes import AiService, install_ai_routes

    if port is None:
        port = int(os.environ.get("TMODEL_ENGINE_PORT", DEFAULT_PORT))
    ai = None
    ai_configuration_error = None
    if ai_enabled:
        try:
            ai = AiService()
        except ValueError as exc:
            ai_configuration_error = str(exc)
    httpd = make_desktop_server(
        host,
        port,
        host_token=host_token,
        import_enabled=import_enabled,
        reviewer_identity=reviewer_identity,
        review_api=review_api,
    )
    # With project folders on too, the host's AI project operations are (DL-0086).
    configured = httpd.RequestHandlerClass
    install_ai_routes(
        httpd,
        ai,
        workspace=getattr(configured, "workspace", None),
        host_token=getattr(configured, "host_token", None),
        configuration_error=ai_configuration_error,
    )
    bound_host, bound_port = httpd.server_address[:2]
    print(
        f"tmodel-engine {core.version()['version']} listening on http://{bound_host}:{bound_port}",
        flush=True,
    )
    if host_token is not None:
        print("project folders: on, for callers with the host token (#288)", flush=True)
    if ai is not None:
        print(
            f"AI proposals: on, with {ai.llm.model} through Ollama at {ai.llm.url} (#302)",
            flush=True,
        )
        if httpd.RequestHandlerClass.ai_operations:
            print("AI proposals for projects: on, for the host (DL-0086)", flush=True)
    elif ai_configuration_error:
        print(f"AI proposals: disabled; {ai_configuration_error}.", flush=True)
    if exit_with_parent:
        _shutdown_when_stdin_closes(httpd)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    serve()
