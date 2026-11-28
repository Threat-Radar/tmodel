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
"""

from __future__ import annotations

import ipaddress
import json
import os
import time
import urllib.error
import urllib.request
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
SETUP_STEPS = (
    "Install Ollama from https://ollama.com/download and open it.",
    "In Terminal, run: ollama pull {model}",
)
LOCAL_STEPS = (
    "{model} runs on Ollama's servers, not on this Mac, so the engine does not use it.",
    f"In Terminal, run: ollama pull {DEFAULT_MODEL}",
    f"Then start the engine with TMODEL_AI_MODEL={DEFAULT_MODEL} (or leave it unset).",
)


READY_MESSAGES = {
    "ollama_not_running": "Ollama is not running at {url}.",
    "model_missing": "Ollama has no model {model!r}.",
    "model_not_local": "{model!r} runs on Ollama's servers, not on this machine.",
}


# Never through a proxy: urllib would send even a loopback request, the prompt with the
# product's components and CVEs, to one set in http_proxy or the system settings (the
# second Claude Code review of #303). engine/client.py does the same for the engine.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LlmError(Exception):
    """The local LLM could not answer. `code` is one of ollama_not_running,
    model_missing, model_not_local, generation_timeout or bad_answer."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _loopback_url(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if parts.scheme != "http" or not loopback or parts.path not in ("", "/") or parts.query:
        raise ValueError(f"the Ollama URL must be http:// on this machine, not {url!r}")
    return url.rstrip("/")


def is_cloud_name(model: str) -> bool:
    """Whether a model's name says it runs on ollama.com: a `cloud` tag, as in
    `gemma4:cloud`, or a tag ending in `-cloud`, as in `gpt-oss:120b-cloud`."""
    tag = model.rsplit(":", 1)[1].strip().lower() if ":" in model else ""
    return tag == "cloud" or tag.endswith("-cloud")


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
        if is_cloud_name(self.model):  # before any prompt: `serve --enable-ai` fails fast
            raise ValueError(
                f"{self.model!r} runs on Ollama's servers, not this machine; the AI "
                "proposals use only local models"
            )

    def _call(self, path: str, body: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.url + path,
            data=data,
            method="GET" if body is None else "POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with _OPENER.open(request, timeout=timeout) as response:
                answer = json.loads(response.read())
        except TimeoutError as exc:
            raise LlmError(
                "generation_timeout", f"Ollama did not answer within {timeout:g} s."
            ) from exc
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode("utf-8", "replace")
            if exc.code == 404 and "not found" in detail:
                raise LlmError("model_missing", f"Ollama has no model {self.model!r}.") from exc
            raise LlmError("bad_answer", f"Ollama answered {exc.code}: {detail}") from exc
        except (urllib.error.URLError, ConnectionError, OSError) as exc:
            if isinstance(getattr(exc, "reason", None), TimeoutError):
                raise LlmError(
                    "generation_timeout", f"Ollama did not answer within {timeout:g} s."
                ) from exc
            raise LlmError("ollama_not_running", f"Ollama is not running at {self.url}.") from exc
        except ValueError as exc:
            raise LlmError("bad_answer", "Ollama's answer was not JSON.") from exc
        if not isinstance(answer, dict):
            raise LlmError("bad_answer", "Ollama's answer was not a JSON object.")
        return answer

    def setup_steps(self, reason: str | None = None) -> list[str]:
        steps = LOCAL_STEPS if reason == "model_not_local" else SETUP_STEPS
        return [step.format(model=self.model) for step in steps]

    def status(self) -> dict[str, Any]:
        """Whether a draft can run now, and if not, why. Never raises."""
        model: dict[str, Any] = {"name": self.model, "installed": False}
        out: dict[str, Any] = {
            "ready": False,
            "reason": "ollama_not_running",
            "ollama": {"url": self.url, "running": False, "version": None},
            "model": model,
        }
        try:
            version = self._call("/api/version", None, STATUS_TIMEOUT_S)
            tags = self._call("/api/tags", None, STATUS_TIMEOUT_S)
        except LlmError:
            return out
        out["ollama"].update(running=True, version=version.get("version"))
        for entry in tags.get("models") or []:
            if isinstance(entry, dict) and entry.get("name") in (
                self.model,
                f"{self.model}:latest",
            ):
                model.update(
                    installed=True,
                    local=not _is_remote(entry),
                    digest=str(entry.get("digest") or ""),
                    size_bytes=entry.get("size"),
                )
                break
        if not model["installed"]:
            out["reason"] = "model_missing"
        elif not model["local"]:
            out["reason"] = "model_not_local"
        else:
            out["ready"], out["reason"] = True, None
        return out

    def require_local(self) -> None:
        """Raise LlmError unless the model is installed and on this machine, now."""
        status = self.status()
        if not status["ready"]:
            code = status["reason"]
            raise LlmError(code, READY_MESSAGES[code].format(model=self.model, url=self.url))

    def chat_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        seed: int = DEFAULT_SEED,
        context: int = DEFAULT_CONTEXT,
        answer_tokens: int = DEFAULT_ANSWER,
    ) -> tuple[Any, dict[str, Any]]:
        """The model's answer to `prompt`, parsed, and what the run took."""
        body = {
            "model": self.model,
            "stream": False,
            "think": False,
            "format": schema,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": 0,
                "seed": seed,
                "num_ctx": context,
                "num_predict": answer_tokens,
            },
            "messages": [{"role": "user", "content": prompt}],
        }
        self.require_local()  # right before the product's data goes into a prompt
        started = time.monotonic()
        reply = self._call("/api/chat", body, self.timeout)
        stats = {
            "seconds": round(time.monotonic() - started, 1),
            "prompt_tokens": reply.get("prompt_eval_count"),
            "answer_tokens": reply.get("eval_count"),
            "done_reason": reply.get("done_reason"),
        }
        if reply.get("done_reason") == "length":
            raise LlmError("bad_answer", "The answer ran past its length limit.")
        message = reply.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise LlmError("bad_answer", "Ollama's answer had no message.")
        try:
            return json.loads(content), stats
        except ValueError as exc:
            raise LlmError("bad_answer", "The model's answer was not JSON.") from exc
