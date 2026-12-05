"""A local LLM through Ollama, for the AI proposals (#302, DL-0082).

The engine talks only to an Ollama server on this machine: the URL must name a loopback
host, so a model's prompt (a product's components, CVEs and CWEs) never leaves it. Two
calls are used, both over Ollama's HTTP API:

- `status()`: is Ollama running, and is the model installed and on this machine
  (`GET /api/version`, `GET /api/tags`)? It never raises; it says what is missing.
- `chat_json(prompt, schema)`: one chat turn whose answer must fit `schema`, a JSON
  Schema that Ollama's `format` enforces while the model writes (`POST /api/chat`). The
  temperature is 0 and the seed fixed, so a draft can be repeated.

Ollama can also run "cloud" models on ollama.com through the same local server, so a
loopback URL alone would not keep a prompt here (kriishnaa-18's review of #303). A model
is used only when it is local: its name has no `cloud` tag (`gemma4:cloud`,
`gpt-oss:120b-cloud`), its entry in `/api/tags` names no `remote_host` or
`remote_model` (the fields Ollama documents for a remote model), and it is at least
1 MiB, as weights are (a cloud model's local entry holds none; this also catches one
copied under a local name). `chat_json` checks again before it sends a prompt.

The model is unloaded after each answer (`keep_alive: 0`): a 9B model holds about 7 GB
while it is loaded, which the user's other apps need back. `TMODEL_OLLAMA_URL`,
`TMODEL_AI_MODEL` and `TMODEL_AI_KEEP_ALIVE` change the defaults.

Each request goes over `http.client`, which follows no redirect and uses no proxy, so a
request for this machine cannot be sent on to another (kriishnaa-18's re-review of
#303): a redirect is refused. A request has one deadline for all of it, connecting,
the wait and every byte of the answer, and an answer cut off, too large, unfinished
or with fields of the wrong kind is refused, not trusted. The model's digest must be
a SHA-256 in Ollama's list, the same just before the prompt and just after the
answer, so the one recorded is the model that answered.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import os
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3.5:9b"
DEFAULT_SEED = 7
DEFAULT_CONTEXT = 8192  # tokens: the prompt (about 4,000) and the answer, with room
DEFAULT_ANSWER = 4096  # tokens the answer may use
STATUS_TIMEOUT_S = 3.0
MIN_LOCAL_BYTES = 1024 * 1024  # a model's weights; a cloud model's local entry has none
MAX_ANSWER_BYTES = 16 * 1024 * 1024  # far above any answer of 4,096 tokens: not Ollama's
# How Ollama says a prompt does not fit, as its own error text does ("the prompt is longer
# than the context length currently available to the model; ..."): never "context
# canceled" or "context deadline exceeded", which are Go's and mean something else.
CONTEXT_REFUSED = (
    "context length",
    "context limit",
    "context window",
    "exceeds the context",
    "exceeds the available context",  # llama-server's "request (N tokens) exceeds the ..."
    "context size too large",  # "requested context size too large for model"
)
DIGEST = re.compile(r"(?:sha256:)?([0-9a-f]{64})")  # how Ollama's list gives a model's
SETUP_STEPS = (
    "Install Ollama from https://ollama.com/download and open it.",
    "In Terminal, run: ollama pull {model}",
)
LOCAL_STEPS = (
    "{model} runs on Ollama's servers, not on this Mac, so the engine does not use it.",
    f"In Terminal, run: ollama pull {DEFAULT_MODEL}",
    f"Then start the engine with TMODEL_AI_MODEL={DEFAULT_MODEL} (or leave it unset).",
)
UNVERIFIED_STEPS = (
    "Ollama's list gives {model} no SHA-256 digest, so a draft could not record which model "
    "wrote it.",
    "In Terminal, run: ollama pull {model}",
)
CHANGED_STEPS = ("{model} changed while the draft ran (it was pulled or replaced). Draft again.",)


READY_MESSAGES = {
    "ollama_not_running": "Ollama is not running at {url}.",
    "model_missing": "Ollama has no model {model!r}.",
    "model_not_local": "{model!r} runs on Ollama's servers, not on this machine.",
    "model_unverified": "Ollama gives {model!r} no SHA-256 digest.",
}


class LlmError(Exception):
    """The local LLM could not answer. `code` is one of ollama_not_running,
    model_missing, model_not_local, model_unverified, model_changed,
    generation_timeout, context_full or bad_answer."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _loopback_url(url: str) -> str:
    message = (
        "the Ollama URL must be http:// on this machine, without credentials or extra URL parts"
    )
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
        port = parts.port  # out of range or not a number: ValueError, as for a bad host
    except ValueError:
        raise ValueError(message) from None
    if (
        parts.scheme != "http"
        or not loopback
        or port == 0
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or parts.username is not None
    ):
        raise ValueError(message)
    return url.rstrip("/")


def is_cloud_name(model: str) -> bool:
    """Whether a model's name says it runs on ollama.com: a `cloud` tag, as in
    `gemma4:cloud`, or a tag ending in `-cloud`, as in `gpt-oss:120b-cloud`."""
    tag = model.rsplit(":", 1)[1].strip().lower() if ":" in model else ""
    return tag == "cloud" or tag.endswith("-cloud")


def _digest(entry: dict[str, Any]) -> str | None:
    """A model's SHA-256 from its `/api/tags` entry, or None when it gives none."""
    value = entry.get("digest")
    found = DIGEST.fullmatch(value) if isinstance(value, str) else None
    return found.group(1) if found else None


def _whole(value: Any) -> int | None:
    """A count from Ollama's answer, or None when it is not a whole number."""
    return value if type(value) is int and value >= 0 else None


def _is_remote(entry: dict[str, Any]) -> bool:
    """Whether a model's `/api/tags` entry is not on this machine."""
    size = entry.get("size")
    has_weights = type(size) is int and size >= MIN_LOCAL_BYTES
    return bool(entry.get("remote_host") or entry.get("remote_model")) or not has_weights


@dataclass
class Ollama:
    """An Ollama server on this machine and the model to ask."""

    url: str = field(default_factory=lambda: os.environ.get("TMODEL_OLLAMA_URL", DEFAULT_URL))
    model: str = field(default_factory=lambda: os.environ.get("TMODEL_AI_MODEL", DEFAULT_MODEL))
    timeout: float = 300.0  # seconds for one answer
    keep_alive: str = field(default_factory=lambda: os.environ.get("TMODEL_AI_KEEP_ALIVE", "0"))

    def __post_init__(self) -> None:
        self.url = _loopback_url(self.url)
        if is_cloud_name(self.model):
            raise ValueError("the configured model runs on Ollama's servers; choose a local model")

    def _call(
        self,
        path: str,
        body: dict[str, Any] | None,
        timeout: float,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        """One request, answered whole within `timeout` seconds or by `deadline` (a
        `time.monotonic()` value), whichever comes first. Raises LlmError."""
        end = time.monotonic() + timeout
        end = min(end, deadline) if deadline is not None else end
        limit = timeout if deadline is None else max(0.0, min(timeout, deadline - time.monotonic()))
        late = LlmError("generation_timeout", f"Ollama did not answer within {limit:g} s.")

        def left() -> float:
            remaining = end - time.monotonic()
            if remaining <= 0:
                raise late
            return remaining

        parts = urlsplit(self.url)
        data = None if body is None else json.dumps(body).encode("utf-8")
        connection = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=left())
        # At the deadline the socket is shut down, so no wait outlasts it, however the
        # server dribbles the status line, headers, 100 Continue lines or chunk sizes,
        # each of which http.client reads with many waits (the review of these fixes).
        expired = threading.Event()
        timer: threading.Timer | None = None
        response: http.client.HTTPResponse | None = None
        chunks: list[bytes] = []
        try:
            connection.connect()
            sock = connection.sock  # the response reads from it, even once handed over

            def expire() -> None:
                expired.set()
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)

            timer = threading.Timer(left(), expire)
            timer.daemon = True
            timer.start()
            connection.request(
                "GET" if body is None else "POST",
                path,
                body=data,
                headers={"Content-Type": "application/json"},
            )
            sock.settimeout(left())
            response = connection.getresponse()
            size = 0
            while not response.isclosed():  # it closes once the whole answer is read
                sock.settimeout(left())
                chunk = response.read1(65536)  # one read at a time
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_ANSWER_BYTES:
                    raise LlmError("bad_answer", "Ollama's answer was too large.")
                chunks.append(chunk)
            left()  # the whole answer came in time
            if response.length:  # bytes its Content-Length promised that never came
                raise http.client.IncompleteRead(b"".join(chunks), response.length)
        except LlmError:
            raise
        except Exception as exc:
            if expired.is_set() or isinstance(exc, TimeoutError):
                raise late from exc
            raise self._failed(exc) from exc
        finally:
            if timer is not None:
                timer.cancel()
            if response is not None:
                response.close()  # the socket too, when the connection handed it over
            connection.close()
        raw = b"".join(chunks)
        if 300 <= response.status < 400:
            raise LlmError(
                "ollama_not_running",
                f"The server at {self.url} answered with a redirect, which the engine does not "
                "follow, so that it talks only to this machine.",
            )
        if response.status >= 400:
            detail = raw[:300].decode("utf-8", "replace")
            if response.status == 404 and "not found" in detail:
                raise LlmError("model_missing", f"Ollama has no model {self.model!r}.")
            if any(words in detail.lower() for words in CONTEXT_REFUSED):
                raise LlmError(  # the same prompt again would be refused again
                    "context_full",
                    f"Ollama refused the prompt as longer than the model's context "
                    f"({response.status}: {detail}).",
                )
            raise LlmError("bad_answer", f"Ollama answered {response.status}: {detail}")
        try:
            answer = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise LlmError("bad_answer", "Ollama's answer was not JSON.") from exc
        if not isinstance(answer, dict):
            raise LlmError("bad_answer", "Ollama's answer was not a JSON object.")
        return answer

    def _failed(self, exc: Exception) -> LlmError:
        """What a failed request means, other than running out of time."""
        if isinstance(exc, http.client.IncompleteRead):
            return LlmError("bad_answer", "Ollama's answer was cut off.")
        if isinstance(exc, ConnectionError | OSError):  # refused, reset, closed early
            return LlmError("ollama_not_running", f"Ollama is not running at {self.url}.")
        if isinstance(exc, http.client.HTTPException):  # not HTTP: not Ollama
            return LlmError("bad_answer", f"The server at {self.url} did not answer HTTP.")
        return LlmError("bad_answer", f"Ollama's answer could not be read ({type(exc).__name__}).")

    def setup_steps(self, reason: str | None = None) -> list[str]:
        steps = {
            "model_not_local": LOCAL_STEPS,
            "model_unverified": UNVERIFIED_STEPS,
            "model_changed": CHANGED_STEPS,
        }.get(reason or "", SETUP_STEPS)
        return [step.format(model=self.model) for step in steps]

    def status(self, deadline: float | None = None) -> dict[str, Any]:
        """Whether a draft can run now, and if not, why. Never raises."""
        model: dict[str, Any] = {"name": self.model, "installed": False}
        out: dict[str, Any] = {
            "ready": False,
            "reason": "ollama_not_running",
            "ollama": {"url": self.url, "running": False, "version": None},
            "model": model,
        }
        try:
            version = self._call("/api/version", None, STATUS_TIMEOUT_S, deadline)
            tags = self._call("/api/tags", None, STATUS_TIMEOUT_S, deadline)
        except LlmError:
            return out
        named = version.get("version")
        out["ollama"].update(running=True, version=named if isinstance(named, str) else None)
        entries = tags.get("models")
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and entry.get("name") in (
                self.model,
                f"{self.model}:latest",
            ):
                model.update(
                    installed=True,
                    local=not _is_remote(entry),
                    digest=_digest(entry) or "",
                    size_bytes=_whole(entry.get("size")),
                )
                break
        if not model["installed"]:
            out["reason"] = "model_missing"
        elif not model["local"]:
            out["reason"] = "model_not_local"
        elif not model["digest"]:
            out["reason"] = "model_unverified"
        else:
            out["ready"], out["reason"] = True, None
        return out

    def require_local(self, deadline: float | None = None) -> str:
        """The model's digest. Raises LlmError unless it is installed, on this machine and
        has a digest, now."""
        status = self.status(deadline)
        if not status["ready"]:
            if deadline is not None and time.monotonic() >= deadline:
                raise LlmError("generation_timeout", "The draft ran out of time.")
            code = status["reason"]
            raise LlmError(code, READY_MESSAGES[code].format(model=self.model, url=self.url))
        return str(status["model"]["digest"])

    def _same_model(self, digest: str, now: str) -> None:
        if now != digest:
            raise LlmError(
                "model_changed",
                f"{self.model!r} changed while the draft ran (digest {digest[:12]}, now "
                f"{now[:12]}).",
            )

    def chat_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        seed: int = DEFAULT_SEED,
        context: int = DEFAULT_CONTEXT,
        answer_tokens: int = DEFAULT_ANSWER,
        digest: str | None = None,
        deadline: float | None = None,
    ) -> tuple[Any, dict[str, Any]]:
        """The model's answer to `prompt`, parsed, and what the run took.

        `digest`, when given, is the model's that the caller records: the model must
        still have it right before the prompt goes and right after the answer comes, so
        the answer is that model's. `deadline` (a `time.monotonic()` value) bounds the
        whole exchange, the two checks included.
        """
        body = {
            "model": self.model,
            "stream": False,
            "think": False,
            "format": schema,
            "keep_alive": self.keep_alive,
            # Both default to true in Ollama: a prompt longer than the context would be cut,
            # and a full context shifted, dropping the start of the prompt, without a word
            # (kriishnaa-18's third re-review). Off, Ollama refuses instead (context_full).
            "truncate": False,
            "shift": False,
            "options": {
                "temperature": 0,
                "seed": seed,
                "num_ctx": context,
                "num_predict": answer_tokens,
            },
            "messages": [{"role": "user", "content": prompt}],
        }
        before = self.require_local(deadline)  # right before the product's data goes out
        if digest is not None:
            self._same_model(digest, before)
        started = time.monotonic()
        reply = self._call("/api/chat", body, self.timeout, deadline)
        stats = {
            "seconds": round(time.monotonic() - started, 1),
            "prompt_tokens": _whole(reply.get("prompt_eval_count")),
            "answer_tokens": _whole(reply.get("eval_count")),
            "done_reason": reply.get("done_reason")
            if isinstance(reply.get("done_reason"), str)
            else None,
        }
        if reply.get("model") not in (self.model, f"{self.model}:latest"):
            raise LlmError("bad_answer", "Ollama's answer came from another model.")
        # Ollama's own counts, not a guess: the context filled (the prompt and what was
        # written reach it), or the answer stopped at its limit with less room than it was
        # given. Before the length check, so a prompt that would not fit again is not
        # retried; a whole answer that left room is kept (the review of these fixes).
        used, wrote = stats["prompt_tokens"], stats["answer_tokens"]
        stopped = reply.get("done_reason") == "length"
        if used is not None and (
            used + (wrote or 0) >= context or (stopped and used + answer_tokens > context)
        ):
            raise LlmError(
                "context_full",
                f"The prompt took {used:,} of the model's {context:,} tokens, leaving less than "
                f"the {answer_tokens:,} its answer may need, so part of it may have been cut.",
            )
        if reply.get("done") is not True:
            raise LlmError("bad_answer", "Ollama's answer was not finished.")
        if stopped:
            raise LlmError("bad_answer", "The answer ran past its length limit.")
        self._same_model(before, self.require_local(deadline))  # the one that answered
        message = reply.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise LlmError("bad_answer", "Ollama's answer had no message.")
        try:
            return json.loads(content), stats
        except (ValueError, RecursionError) as exc:  # not JSON, or nested past Python's limit
            raise LlmError("bad_answer", "The model's answer was not JSON.") from exc
