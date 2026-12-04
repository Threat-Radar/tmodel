"""AI drafts for a project's version, saved for the desktop host (#302, DL-0086).

The app's AI panel (#305, DL-0084) drafts attack paths for the project version it
shows, then saves the draft as the project's next version. The desktop host asks for
both, over its verified connection and with the host's secret (engine/api/ai_routes.py):

    generate  {"model_id", "revision", "max_paths"?}  a draft for that exact version, which
              must be the project's current one. The engine reads the version itself:
              the app sends no model.
    save      {"model_id", "expected_revision", "operation_id", "model_text"}  save a draft
              this engine made for that version as the project's next version, if no
              other version was saved since. One operation id saves at most one version.
    lookup    {"model_id", "revision", "operation_id"}  what became of a save whose answer
              was lost: saved, and as which version; not saved; or not known yet.

A save takes only text this engine drafted. `generate` keeps each draft's SHA-256 with
its project and version, and `save` refuses any other text, so these operations cannot
replace a model with one the app or the host wrote; nor a draft made from a version
whose content has changed since under the same label, which the workspace checks under
the project's lock, the version file's bytes included. The saved version's record in
project.json keeps the operation id, the draft's SHA-256 and who drafted it (`ai_draft`,
engine/model_workspace.py): lookup reads that, so its answer stays the same after later
versions are saved and after the engine restarts. A draft made before the engine
restarted cannot be saved: generate it again.

"Not saved" is final. A lookup that finds no version for an operation lists its id as
not saved in project.json, under the project's lock that every engine's saves take (an
flock; without fcntl, on Windows, one engine's), so from then on no engine saves it,
after a restart too, even a save still on its way.
While a save or a lookup of an operation runs in this engine, another request for it is
"unknown". An error answer means the request wrote nothing. Before a save is refused,
project.json is read again: a version another engine saved meanwhile for its operation,
from the same draft and version, is the answer instead (from another draft or version,
the operation id is refused). A refusal another engine's save of the operation may have
caused is "unknown" where project.json cannot rule that save out: the project's lock
busy with another save, or a newer version when project.json cannot be read again. The
save and lookup answers use the names the app's ai-persistence.ts reads (`projectId`,
`operationId`), so the host can pass them on unchanged.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import yaml

from engine.ai_paths import DEFAULT_PATHS, DRAFT_SECONDS, AiError
from engine.model_workspace import (
    MAX_DOCUMENT_BYTES,
    OPERATION_ID,
    ProjectBusy,
    ProjectWorkspace,
)
from engine.review_service import _version_summary  # the summary the review saves write
from engine.review_workspace import ReviewError
from engine.risk import MATRIX_ID, assess_document

MAX_ID = 256  # model ids and revisions, as the workspace takes them
# The most text a save takes: a project version is at most this, so a larger draft could
# never be saved, and generate refuses to make one.
MAX_DRAFT_BYTES = MAX_DOCUMENT_BYTES
# The most a generate answer's body is, as sent. The host reads at most 32 MiB, its
# headers (at most 4 KiB) included, so the body has 32 MiB less 4 KiB. A draft whose
# answer would be larger is refused (generation_failed), so it is never cut off.
MAX_ANSWER_BYTES = 32 * 1024 * 1024 - 4096
# The app waits five minutes for a draft (#305's GENERATION_TIMEOUT_MS), counted from
# before the host opens its socket, so the whole generate operation stops ten seconds
# sooner, from the request's arrival to its answer built: the app gets the engine's own
# answer, and the engine is free again when it does.
PROJECT_DRAFT_SECONDS = DRAFT_SECONDS - 10
MAX_ISSUED = 256  # the drafts remembered for saving, newest kept
DESCRIPTION_LIMIT = 500  # a version's description (engine/model_workspace.py)


class Drafter(Protocol):
    """What drafts: engine/api/ai_routes.py's AiService."""

    def draft_answer(self, text: str, paths: Any, *, seconds: float) -> dict[str, Any]: ...


@dataclass(frozen=True)
class _Issued:
    """A draft this engine gave out: who drafted it, how many paths it proposes, and the
    SHA-256 of the version it was drafted from."""

    generated_by: dict[str, Any]
    paths: int
    source_sha256: str


class ProjectAi:
    """The host's three operations over one project workspace."""

    def __init__(
        self,
        ai: Drafter,
        workspace: ProjectWorkspace,
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ai = ai
        self.workspace = workspace
        self.monotonic = monotonic  # what a draft's deadline is measured with; tests fix it
        # The two records below. It is never held while a file is read or written.
        self._guard = threading.Lock()
        self._issued: OrderedDict[tuple[str, str, str], _Issued] = OrderedDict()
        self._running: set[tuple[str, str]] = set()  # a save or lookup of it runs here

    # generate

    def generate(self, request: Mapping[str, Any], *, started: float | None = None) -> bytes:
        """The draft's answer, as JSON to send: the answer of POST /ai/attack-paths
        (AI_PROPOSALS.md) plus `source`, the project and version it was drafted for.
        Raises AiError, with the codes the app's ai-contract.ts reads.

        The whole operation has PROJECT_DRAFT_SECONDS from `started`, when the request
        arrived (by `monotonic`; default: now): reading the version, every attempt and
        building the answer (kriishnaa-18's review of #309). Past it the answer is
        generation_timeout, and the draft is not given out."""
        deadline = (self.monotonic() if started is None else started) + PROJECT_DRAFT_SECONDS
        unknown = sorted(set(request) - {"model_id", "revision", "max_paths"})
        if unknown:
            raise AiError("validation_error", f"Unknown field {unknown[0]!r}.")
        model_id, revision = request.get("model_id"), request.get("revision")
        for name, value in (("model_id", model_id), ("revision", revision)):
            if not _is_id(value):
                raise AiError("validation_error", f"{name}: give the id the project lists.")
        paths = request.get("max_paths", DEFAULT_PATHS)
        if isinstance(paths, bool) or not isinstance(paths, int):
            raise AiError("validation_error", "max_paths: give a whole number.")
        if not self.workspace.is_open(model_id):
            raise AiError(
                "permission_denied", "This project is not open in this engine. Open it again."
            )
        try:
            text = self.workspace.current_version_text(model_id, revision)
        except ReviewError as exc:
            raise AiError("validation_error", _not_draftable(exc)) from exc
        # The text is the version file's bytes, checked against project.json's SHA-256.
        source_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
        left = deadline - self.monotonic()
        if left <= 0:
            raise AiError("generation_timeout", _late())
        try:
            answer = self.ai.draft_answer(text, paths, seconds=left)
        except AiError as exc:
            if exc.code == "generation_timeout":  # its limit was what was left of 290 s
                raise AiError("generation_timeout", _late()) from exc
            raise
        try:
            data = answer["model_text"].encode("utf-8")
        except UnicodeEncodeError as exc:  # a lone surrogate: it could not be saved
            raise AiError("generation_failed", "The draft's text is not valid Unicode.") from exc
        if len(data) > MAX_DRAFT_BYTES:
            raise AiError(
                "generation_failed",
                f"The draft is larger than a project version may be ({_mib(MAX_DRAFT_BYTES)}), "
                "so it could not be saved.",
            )
        answer["source"] = {"model_id": model_id, "revision": revision}
        try:  # UTF-8, not \u escapes, so the answer stays near the draft's own size
            body = json.dumps(answer, allow_nan=False, ensure_ascii=False).encode("utf-8")
        except UnicodeEncodeError as exc:  # a lone surrogate in a name the model wrote
            raise AiError("generation_failed", "The draft's text is not valid Unicode.") from exc
        if len(body) > MAX_ANSWER_BYTES:
            raise AiError(
                "generation_failed",
                "The draft's answer would be larger than the 32 MiB the desktop host reads.",
            )
        if self.monotonic() > deadline:  # the app is giving up: it is never given out
            raise AiError("generation_timeout", _late())
        issued = _Issued(dict(answer["generated_by"]), len(answer["paths"]), source_sha256)
        key = (model_id, revision, hashlib.sha256(data).hexdigest())
        with self._guard:
            self._issued[key] = issued
            self._issued.move_to_end(key)
            while len(self._issued) > MAX_ISSUED:
                self._issued.popitem(last=False)
        return body

    # save

    def save(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """`{"status": "committed", "confirmation": {...}}`, also for a request repeated
        after its draft was saved, by this engine or another, even one that saved it while
        this request was being checked; or `{"status": "unknown", ...}` while another
        request for this operation runs in this engine, or when the engine cannot tell: a
        failure it could not settle, the project's lock busy with another save, or a newer
        version when project.json cannot be read again. A ReviewError means this request
        wrote nothing. Past the request's own checks, project.json is read again before a
        refusal: a version that holds the operation is the answer, or, from another draft
        or version, refuses the operation id. Only lookup settles an operation as not
        saved."""
        _fields(request, ("model_id", "expected_revision", "operation_id", "model_text"))
        model_id = _id(request["model_id"], "model_id")
        expected = _id(request["expected_revision"], "expected_revision")
        operation = _operation(request["operation_id"])
        data = _draft_bytes(request["model_text"])
        digest = hashlib.sha256(data).hexdigest()
        if not self.workspace.is_open(model_id):
            raise ReviewError("permission_denied", "This session cannot access this model.")
        key = (model_id, operation)
        with self._guard:
            if key in self._running:  # another request for this operation: it decides
                return _unknown(model_id, expected, operation)
            self._running.add(key)
        try:
            # The version it saved, or None; one a lookup answered as not saved is refused.
            saved = self.workspace.saved_ai_draft(model_id, operation)
            if saved is None:
                saved = self._save(model_id, expected, operation, data, digest)
            else:  # saved before: the same answer, and never a second version
                _same(saved, expected, digest)
        except ReviewError as refusal:
            # Nothing was written: before any write, or the write was undone. But another
            # engine may have saved this very operation since the check above, and then its
            # version is the answer, as for a request repeated after its save. A refusal
            # (the 409 for the version it made, the 403 of an engine that did not draft the
            # text) would not be: the app takes it as final and never looks the operation
            # up (kriishnaa-18's re-review of #309).
            saved, read = self._saved_since(model_id, operation)
            if saved is not None:
                _same(saved, expected, digest)
            elif isinstance(refusal, ProjectBusy) or (
                refusal.code == "revision_conflict" and not read
            ):
                # Refused for another save, which may be this operation's in another engine
                # and project.json does not rule out: one that holds the project's lock (not
                # in project.json until it ends), or the newer version's, which project.json
                # could not be read again to tell. Lookup waits for the lock and settles it
                # (the review of the fix).
                return _unknown(model_id, expected, operation)
            else:
                raise
        except Exception:
            # Unexpected, perhaps after the commit point: project.json decides.
            try:
                saved = self.workspace.saved_ai_draft(model_id, operation)
            except Exception:
                return _unknown(model_id, expected, operation)
            if saved is None:
                raise ReviewError(
                    "save_failure", "The draft could not be saved. Save it again."
                ) from None
            _same(saved, expected, digest)
        finally:
            with self._guard:
                self._running.discard(key)
        return _committed(model_id, saved["source_revision"], operation, saved["version"])

    def _saved_since(self, model_id: str, operation: str) -> tuple[dict[str, str] | None, bool]:
        """The version that holds `operation` now, read from project.json again for a
        request about to be refused, and whether project.json was read: (None, True) when
        no version holds it, or a lookup answered it as not saved (validation_error on
        operation_id, final); (None, False) when project.json could not be read."""
        try:
            return self.workspace.saved_ai_draft(model_id, operation), True
        except ReviewError as exc:
            return None, (exc.code, exc.field) == ("validation_error", "operation_id")
        except Exception:
            return None, False

    def _save(
        self, model_id: str, expected: str, operation: str, data: bytes, digest: str
    ) -> dict[str, str]:
        """Save an issued draft as the next version. Raises ReviewError, having written
        nothing, when it may not."""
        current = self.workspace.list_versions(model_id)["current_revision"]
        if current != expected:
            # Before asking whether this engine drafted it, so a draft for an older version
            # is a conflict even when the engine no longer remembers it, as after it was
            # saved or after a restart (kriishnaa-18's review of #309): reload, then draft.
            raise ReviewError(
                "revision_conflict",
                "A newer version was saved. Reload before retrying.",
                current_revision=current,
            )
        with self._guard:
            issued = self._issued.get((model_id, expected, digest))
        if issued is None:
            raise ReviewError(
                "permission_denied",
                "This engine did not draft this text for this project version, or no longer "
                "remembers the draft. Generate a new draft.",
            )
        document = _document(data)
        try:
            summary = _version_summary(assess_document(document, matrix=MATRIX_ID))
        except ValueError as exc:  # GraphError is a ValueError
            raise ReviewError("validation_error", _clip(str(exc)), field="model") from exc
        # The workspace checks again, under the project's lock, that `expected` is current
        # and still the content the draft was made from: project.json's digest for it and
        # its file's bytes (a folder put back from a copy is revision_conflict).
        version = self.workspace.save_version(
            model_id,
            expected,
            document,
            description=_description(issued),
            summary=summary,
            ai_draft={
                "operation_id": operation,
                "sha256": digest,
                "generated_by": issued.generated_by,
            },
            source_sha256=issued.source_sha256,
        )
        with self._guard:  # one issued draft, one version
            self._issued.pop((model_id, expected, digest), None)
        return {"version": version, "source_revision": expected, "sha256": digest}

    # lookup

    def lookup(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """`committed` with the version this operation saved, even after later saves;
        `not_committed`, which is final: project.json lists the operation id as not
        saved, so no engine saves it from then on; or `unknown` while a save or another
        lookup of it runs in this engine. Raises ReviewError, having recorded nothing,
        when the engine cannot read the project or record the answer."""
        _fields(request, ("model_id", "revision", "operation_id"))
        model_id = _id(request["model_id"], "model_id")
        revision = _id(request["revision"], "revision")
        operation = _operation(request["operation_id"])
        if not self.workspace.is_open(model_id):
            raise ReviewError("permission_denied", "This session cannot access this model.")
        key = (model_id, operation)
        # Marked as running here while the workspace decides, so a save of it that
        # arrives meanwhile in this engine is unknown and does nothing. The workspace
        # decides under the project's lock, which every engine's saves take: a save that
        # ended first is in project.json, and one that ends later refuses the id.
        with self._guard:
            if key in self._running:
                return _unknown(model_id, revision, operation)
            self._running.add(key)
        try:
            saved = self.workspace.settle_ai_draft(model_id, operation)
        finally:
            with self._guard:
                self._running.discard(key)
        if saved is not None:
            return _committed(model_id, saved["source_revision"], operation, saved["version"])
        return {
            "status": "not_committed",
            "source": _source(model_id, revision),
            "operationId": operation,
        }


# Answers: the names the app's ai-persistence.ts reads


def _source(model_id: str, revision: str) -> dict[str, str]:
    return {"projectId": model_id, "revision": revision}


def _committed(model_id: str, source: str, operation: str, version: str) -> dict[str, Any]:
    return {
        "status": "committed",
        "confirmation": {
            "source": _source(model_id, source),
            "operationId": operation,
            "revision": version,
        },
    }


def _unknown(model_id: str, revision: str, operation: str) -> dict[str, Any]:
    return {"status": "unknown", "source": _source(model_id, revision), "operationId": operation}


def _same(saved: Mapping[str, str], expected: str, digest: str) -> None:
    """An earlier save under this operation id must be of this draft, for this version."""
    if saved["source_revision"] != expected or saved["sha256"] != digest:
        raise ReviewError(
            "validation_error",
            "This operation id already saved a different draft.",
            field="operation_id",
        )


def _late() -> str:
    return f"The draft did not finish within {PROJECT_DRAFT_SECONDS:g} s."


# Checks


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value) <= MAX_ID


def _fields(request: Mapping[str, Any], names: tuple[str, ...]) -> None:
    for name in request:
        if name not in names:
            raise ReviewError("validation_error", "Unknown field.", field=str(name)[:64])
    for name in names:
        if name not in request:
            raise ReviewError("validation_error", "This field is required.", field=name)


def _id(value: Any, name: str) -> str:
    if not _is_id(value):
        raise ReviewError(
            "validation_error", f"Expected an id of 1 to {MAX_ID} characters.", field=name
        )
    return value


def _operation(value: Any) -> str:
    if not isinstance(value, str) or not OPERATION_ID.fullmatch(value):
        raise ReviewError(
            "validation_error", "Expected a UUID in lower case.", field="operation_id"
        )
    return value


def _draft_bytes(value: Any) -> bytes:
    if not isinstance(value, str) or not value.strip():
        raise ReviewError(
            "validation_error",
            "Give the draft's model_text as generate gave it.",
            field="model_text",
        )
    try:
        data = value.encode("utf-8")
    except UnicodeEncodeError as exc:  # a lone surrogate, which JSON can carry
        raise ReviewError(
            "validation_error", "The text is not valid Unicode.", field="model_text"
        ) from exc
    if len(data) > MAX_DRAFT_BYTES:
        raise ReviewError(
            "validation_error",
            f"The text is larger than {_mib(MAX_DRAFT_BYTES)}.",
            field="model_text",
        )
    return data


def _document(data: bytes) -> dict[str, Any]:
    """The draft as a document, read the way the workspace reads a model."""
    try:
        document = yaml.safe_load(data.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError, RecursionError) as exc:
        # Unreachable for a draft this engine made: it read the text back before giving it.
        raise ReviewError("validation_error", "The draft is not YAML.", field="model") from exc
    if not isinstance(document, dict):
        raise ReviewError(
            "validation_error", "The draft is not a mapping of collections.", field="model"
        )
    return document


def _not_draftable(exc: ReviewError) -> str:
    """Why the workspace would not give a version to draft for, without a path."""
    if exc.code == "revision_conflict":
        return f"Only the project's current version, {exc.current_revision}, can be drafted for."
    if exc.code == "permission_denied":
        return "This model is read-only: only a project's current version can be drafted for."
    if exc.code == "not_found":
        return (
            "This project has no such version, or its file is missing or was changed outside "
            "the app."
        )
    return exc.message  # workspace_failure: the workspace's own transport-safe message


def _description(issued: _Issued) -> str:
    """The new version's description in the project's history: it says it is unreviewed."""
    count = issued.paths
    paths = f"{count} proposed attack path" + ("" if count == 1 else "s")
    model = issued.generated_by.get("model")
    by = f" by {model}" if isinstance(model, str) and model else ""
    return _clip(f"AI draft: {paths}{by}, not yet reviewed", DESCRIPTION_LIMIT)


def _clip(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _mib(size: int) -> str:
    return f"{size // (1024 * 1024)} MiB"
