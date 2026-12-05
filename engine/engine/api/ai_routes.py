"""Opt-in HTTP routes for AI-proposed attack paths (#302, DL-0082, DL-0086).

`serve()` installs them on every server it starts. Drafting works only when the engine
starts with `tmodel serve --enable-ai`; otherwise `POST /ai/attack-paths` answers 503
not_enabled, and `GET /ai/status` says so. Like the other routes, they answer only a
loopback Host and the app's origins (or no Origin, for a local process).

    GET  /ai/status          is the local LLM ready? If not, why, and the setup steps
    POST /ai/attack-paths    {"model_text", "max_paths"?}: the model with the AI's attack
                             paths added, each a proposal (engine/ai_paths.py)

These two write nothing. One draft runs at a time. Errors use the envelope of the other
app routes, `{"error": {"code", "message", ...}}`.

With project folders on too (`--projects`), the desktop host gets three more, for a
project's exact version (engine/ai_projects.py, DL-0086). They need the host's secret
(`Authorization: Bearer`) and refuse any request with an Origin header, so no webview
page can call them:

    POST /ai/project/generate  {"model_id", "revision", "max_paths"?}: a draft for the
                               project's current version, read by the engine
    POST /ai/project/save      {"model_id", "expected_revision", "operation_id",
                               "model_text"}: save a draft this engine made as the
                               project's next version
    POST /ai/project/lookup    {"model_id", "revision", "operation_id"}: what became of
                               a save whose answer was lost
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from http.server import ThreadingHTTPServer
from secrets import compare_digest
from typing import Any
from urllib.parse import urlsplit

from engine.ai_paths import (
    DEFAULT_PATHS,
    DRAFT_SECONDS,
    MAX_MODEL_BYTES,
    AiError,
    Catalogs,
    draft,
)
from engine.ai_projects import MAX_DRAFT_BYTES, ProjectAi
from engine.api.server import ALLOWED_ORIGINS, is_loopback
from engine.api.workspace import check_host_token
from engine.llm import Ollama
from engine.model_workspace import ProjectWorkspace
from engine.review_workspace import ReviewError

PREFIX = "/ai"
STATUS = "/ai/status"
ATTACK_PATHS = "/ai/attack-paths"
PROJECT_GENERATE = "/ai/project/generate"
PROJECT_SAVE = "/ai/project/save"
PROJECT_LOOKUP = "/ai/project/lookup"
PROJECT_PATHS = frozenset({PROJECT_GENERATE, PROJECT_SAVE, PROJECT_LOOKUP})
MAX_BODY = MAX_MODEL_BYTES + 65536  # the model's text, JSON-escaped, and a few fields
SMALL_BODY = 16384  # a project operation's ids, operation id and number
SAVE_BODY = 2 * MAX_DRAFT_BYTES + 65536  # the draft's text, JSON-escaped, and its ids
BODY_SECONDS = 30.0  # how long a whole request body may take to arrive
ERROR_STATUS = {
    "validation_error": 422,
    "nothing_to_draft": 422,
    "generation_failed": 422,
    "permission_denied": 403,
    "not_found": 404,
    "not_enabled": 503,
    "ai_unavailable": 503,
    "busy": 503,
    "generation_timeout": 504,
}
# Save and lookup errors: the review and workspace routes' codes (engine/review_workspace.py).
SAVE_STATUS = {
    "validation_error": 422,
    "permission_denied": 403,
    "not_found": 404,
    "revision_conflict": 409,
    "save_failure": 503,
    "workspace_failure": 503,
    "not_enabled": 503,
}
INTERNAL_ERROR = {"error": {"code": "internal_error", "message": "The draft failed."}}
SAVE_INTERNAL_ERROR = {"error": {"code": "internal_error", "message": "The operation failed."}}


@dataclass
class AiService:
    """What the routes draft with, and the lock that keeps it to one draft at a time."""

    llm: Ollama = field(default_factory=Ollama)
    catalogs: Catalogs = field(default_factory=Catalogs)
    lock: threading.Lock = field(default_factory=threading.Lock)
    clock: Callable[[], datetime] | None = None  # the Assertions' time; tests fix it

    def status(self) -> dict[str, Any]:
        out = {"enabled": True, **self.llm.status()}
        out["setup"] = None if out["ready"] else self.llm.setup_steps(out["reason"])
        return out

    def attack_paths(self, request: Mapping[str, Any]) -> dict[str, Any]:
        unknown = sorted(set(request) - {"model_text", "max_paths"})
        if unknown:
            raise AiError("validation_error", f"Unknown field {unknown[0]!r}.")
        text = request.get("model_text")
        if not isinstance(text, str) or not text.strip():
            raise AiError("validation_error", "model_text: give the model as YAML text.")
        return self.draft_answer(text, request.get("max_paths", DEFAULT_PATHS))

    def draft_answer(
        self, text: str, paths: Any, *, seconds: float = DRAFT_SECONDS
    ) -> dict[str, Any]:
        """The answer for a draft of `text`, one draft at a time: `busy` while one runs,
        whichever route asked for it. The draft has `seconds`, every attempt included."""
        if isinstance(paths, bool) or not isinstance(paths, int):
            raise AiError("validation_error", "max_paths: give a whole number.")
        if not self.lock.acquire(blocking=False):
            raise AiError("busy", "A draft is already running; try again when it finishes.")
        try:
            now = self.clock() if self.clock else None
            result = draft(
                text,
                llm=self.llm,
                catalogs=self.catalogs,
                max_paths=paths,
                now=now,
                seconds=seconds,
            )
        finally:
            self.lock.release()
        added = result.record["objects"]
        return {
            "model_text": result.model_text,
            "summary": {
                key: len(added.get(key) or [])
                for key in ("threat_instances", "attack_steps", "attack_paths")
            },
            "paths": result.paths,
            "warnings": result.warnings,
            "generated_by": result.generated_by,
        }


def _not_enabled_status(configuration_error: str | None) -> dict[str, Any]:
    start = "Start the engine with: tmodel serve --enable-ai"
    if configuration_error is None:
        try:
            llm = Ollama()
        except ValueError as exc:
            configuration_error = str(exc)
    if configuration_error is not None:
        return {
            "enabled": False,
            "ready": False,
            "reason": "not_enabled",
            "ollama": {"url": None, "running": None, "version": None},
            "model": {"name": None, "installed": None},
            "setup": [f"Change the engine's settings: {configuration_error}.", start],
        }
    return {
        "enabled": False,
        "ready": False,
        "reason": "not_enabled",
        "ollama": {"url": llm.url, "running": None, "version": None},
        "model": {"name": llm.model, "installed": None},
        "setup": [start, *llm.setup_steps()],
    }


class AiRoutes:
    """Mixed in ahead of the engine's handler: answers /ai/*, passes the rest on. Its
    helpers all start with `_ai_`, so none can replace a helper of the handlers behind
    it (#297's `_read_body` clash)."""

    ai: AiService | None = None
    ai_configuration_error: str | None = None
    ai_projects: ProjectAi | None = None  # the host's project operations, when on
    ai_host_token: str | None = None

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        if self._ai_path():
            self._ai_reply(*self._ai_answer("GET"))
        else:
            super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if not self._ai_path():
            self._ai_pass_on("do_POST")
        elif path == PROJECT_GENERATE:
            self._ai_send(*self._ai_generate())
        elif path in PROJECT_PATHS:
            self._ai_reply(*self._ai_persist(path))
        else:
            self._ai_reply(*self._ai_answer("POST"))

    def do_OPTIONS(self) -> None:  # noqa: N802
        if self._ai_path():
            self._ai_preflight()
        else:
            self._ai_pass_on("do_OPTIONS")

    def _ai_pass_on(self, method: str) -> None:
        handler = getattr(super(), method, None)
        if handler is None:  # what http.server answers for a method it has no handler for
            self.send_error(501, f"Unsupported method ({self.command!r})")
        else:
            handler()

    def _ai_path(self) -> bool:
        path = urlsplit(self.path).path
        return path == PREFIX or path.startswith(PREFIX + "/")

    def _ai_trusted(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        origin = self.headers.get("Origin")
        return is_loopback(host) and (origin is None or origin in ALLOWED_ORIGINS)

    def _ai_answer(self, method: str) -> tuple[int, dict[str, Any]]:
        try:
            if not self._ai_trusted():  # DNS rebinding, or another site's page
                raise AiError("permission_denied", "Forbidden host or origin.")
            path = urlsplit(self.path).path
            if (method, path) == ("GET", STATUS):
                return 200, (
                    self.ai.status()
                    if self.ai
                    else _not_enabled_status(self.ai_configuration_error)
                )
            if (method, path) != ("POST", ATTACK_PATHS):
                raise AiError("not_found", "Unknown operation.")
            if self.ai is None:
                self._ai_drain()
                raise AiError("not_enabled", "AI proposals are not enabled in this engine.")
            return 200, self.ai.attack_paths(self._ai_body())
        except AiError as exc:
            return self._ai_error(exc)
        except Exception:  # never a traceback or a path in the answer
            return 500, INTERNAL_ERROR

    def _ai_error(self, exc: AiError) -> tuple[int, dict[str, Any]]:
        body: dict[str, Any] = {"code": exc.code, "message": exc.message}
        if exc.problems:
            body["problems"] = exc.problems[:20]
        if exc.reason:  # one kind of the code, such as a full context (context_full)
            body["reason"] = exc.reason
        if exc.code == "ai_unavailable" and self.ai is not None:
            reason = exc.problems[0] if exc.problems else None
            body["setup"] = self.ai.llm.setup_steps(reason)
        return ERROR_STATUS.get(exc.code, 503), {"error": body}

    # The desktop host's project operations (engine/ai_projects.py, DL-0086)

    def _ai_generate(self) -> tuple[int, bytes]:
        """A draft for a project's current version: its answer is the JSON to send, and
        every error is one the app's ai-contract.ts reads. The draft's time counts from
        here, before the body is read (kriishnaa-18's review of #309)."""
        projects = self.ai_projects
        started = projects.monotonic() if projects is not None else None
        try:
            request = self._ai_host_request(SMALL_BODY)
            return 200, self.ai_projects.generate(request, started=started)
        except AiError as exc:
            status, payload = self._ai_error(exc)
        except Exception:  # never a traceback or a path in the answer
            status, payload = 500, INTERNAL_ERROR
        return status, json.dumps(payload).encode("utf-8")

    def _ai_persist(self, path: str) -> tuple[int, dict[str, Any]]:
        """Save or lookup. A save's error answer always means nothing was saved."""
        try:
            try:
                request = self._ai_host_request(SAVE_BODY if path == PROJECT_SAVE else SMALL_BODY)
            except AiError as exc:  # the same codes, in the review routes' envelope
                raise ReviewError(exc.code, exc.message) from exc
            if path == PROJECT_SAVE:
                return 200, self.ai_projects.save(request)
            return 200, self.ai_projects.lookup(request)
        except ReviewError as exc:
            return SAVE_STATUS.get(exc.code, 503), exc.to_dict()
        except Exception:  # never a traceback or a path in the answer
            return 500, SAVE_INTERNAL_ERROR

    def _ai_host_request(self, limit: int) -> dict[str, Any]:
        """The request, from the desktop host only: a loopback Host, no Origin (a webview
        sends one with every POST), and the host's secret. Raises AiError."""
        if not self._ai_trusted() or self.headers.get("Origin") is not None:
            raise AiError("permission_denied", "Only the desktop host can ask for this.")
        if self.ai_projects is None:
            self._ai_drain(SMALL_BODY)  # a modest body only: no one may send more here
            raise AiError(
                "not_enabled", "AI proposals for projects are not enabled in this engine."
            )
        if not self._ai_authorized():
            self._ai_drain(SMALL_BODY)  # a modest body only, before the secret is shown
            raise AiError("permission_denied", "The host's session token is required.")
        return self._ai_body(limit, strict=True)

    def _ai_authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        if self.ai_host_token is None or not header.startswith("Bearer ") or not header.isascii():
            return False
        return compare_digest(header[len("Bearer ") :], self.ai_host_token)

    def _ai_length(self) -> int | None:
        lengths = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get("Transfer-Encoding") is not None
            or len(lengths) != 1
            or len(lengths[0]) > 9
            or not lengths[0].isascii()
            or not lengths[0].isdigit()
        ):
            return None
        return int(lengths[0])

    def _ai_drain(self, limit: int = MAX_BODY) -> None:
        """Read and drop a body the route refuses, so the client can read the refusal."""
        length = self._ai_length()
        if length is None or length > limit:
            return
        try:
            self._ai_read(length)
        except AiError:
            pass

    def _ai_body(self, limit: int = MAX_BODY, *, strict: bool = False) -> dict[str, Any]:
        """The request's JSON object. `strict`, for the host's operations, refuses a field
        given twice and NaN or Infinity, as the review and workspace routes do."""
        length = self._ai_length()
        if length is None or not 0 < length <= limit:
            raise AiError("validation_error", f"Send one JSON body of at most {limit} bytes.")
        if self.headers.get_content_type() != "application/json":
            self._ai_drain(limit)
            raise AiError("validation_error", "Content-Type must be application/json.")
        hooks: dict[str, Any] = (
            {"object_pairs_hook": _ai_unique_object, "parse_constant": _ai_no_constant}
            if strict
            else {}
        )
        try:
            request = json.loads(self._ai_read(length), **hooks)
        except (ValueError, RecursionError) as exc:  # UnicodeDecodeError is a ValueError
            raise AiError("validation_error", _ai_expected(strict)) from exc
        if not isinstance(request, dict):
            raise AiError("validation_error", _ai_expected(strict))
        return request

    def _ai_read(self, length: int) -> bytes:
        """The whole body within BODY_SECONDS: one deadline for all of it."""
        deadline = time.monotonic() + BODY_SECONDS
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
                    raise AiError("validation_error", "Incomplete request body.")
                chunks.append(chunk)
                remaining -= len(chunk)
        except OSError as exc:  # the deadline, or the client went away
            raise AiError("validation_error", "Incomplete request body.") from exc
        finally:
            self.connection.settimeout(
                BODY_SECONDS
            )  # for sending the answer; the draft itself uses no socket
        return b"".join(chunks)

    def _ai_preflight(self) -> None:
        path = urlsplit(self.path).path
        methods = {STATUS: "GET", ATTACK_PATHS: "POST"}.get(path)
        origin = self.headers.get("Origin")
        if methods is None or origin not in ALLOWED_ORIGINS or not self._ai_trusted():
            self._ai_reply(403, {"error": {"code": "permission_denied", "message": "Forbidden."}})
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", methods)
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _ai_reply(self, status: int, payload: Mapping[str, Any]) -> None:
        try:
            body = json.dumps(payload, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError):
            status, body = 500, json.dumps(INTERNAL_ERROR).encode("utf-8")
        self._ai_send(status, body)

    def _ai_send(self, status: int, body: bytes) -> None:
        """Send `body`, JSON already encoded. The host's project routes never send CORS
        headers: no page may read even their refusals."""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS and urlsplit(self.path).path not in PROJECT_PATHS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):  # the app went away mid-draft
            self.close_connection = True


def _ai_unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _ai_no_constant(_value: str) -> Any:
    raise ValueError("nonfinite value")


def _ai_expected(strict: bool) -> str:
    return "Expected a JSON object with unique fields." if strict else "Expected a JSON object."


def install_ai_routes(
    httpd: ThreadingHTTPServer,
    ai: AiService | None = None,
    *,
    workspace: ProjectWorkspace | None = None,
    host_token: str | None = None,
    configuration_error: str | None = None,
) -> None:
    """Answer /ai/* on this server: drafting with `ai`, or, with none, as not enabled.

    With `ai`, a project `workspace` and the host's secret, the host's project operations
    are on too (DL-0086), and the host's proof keeps an `X-Tmodel-Ai: 1` connection open
    for one of them (engine/api/server.py). The server gets its own handler class, so
    enabling one server never enables another.
    """
    projects = None if ai is None or workspace is None else ProjectAi(ai, workspace)
    token = None if projects is None else check_host_token(host_token)
    base = httpd.RequestHandlerClass
    httpd.RequestHandlerClass = type(
        "AiEngineHandler",
        (AiRoutes, base),
        {
            "ai": ai,
            "ai_configuration_error": configuration_error,
            "ai_projects": projects,
            "ai_host_token": token,
            "ai_operations": projects is not None,
        },
    )
