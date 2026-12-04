"""`tmodel propose`: an agent's change to a model becomes a proposal only (DL-0044, DL-0046).

An AI agent (Claude Code, Grok Bot, any script) or a person hands the engine a *patch*.
A patch can add objects, edit or remove existing ones, and make Assertions. It can
target any example model in spec/vectors: a threat or attack-path model (`mvp-*`,
`tv-*`, `pv-*`), an imported starter model (`im-*`, #281), an SDL model (`sdl-*`), or
the model's saved KG views (the `views` collection the Graph tab loads).

The engine checks the patch and appends it to a proposals file beside the model. It
never edits the model, never writes a Review and never sets anything to accepted. The
sponsor decides each proposal with `tmodel accept` (engine/engine/accept.py) in a
branch, and the decision merges as a pull request (PROC-0002).

Patch format (YAML or JSON). `tmodel.patch/v0` (DL-0044) has only `add` and
`assertions`. `tmodel.patch/v1` adds `edit` and `remove`:

    schema: tmodel.patch/v1
    target: mvp-01-software-doc-service.yaml
    proposed_by: party:drafting-agent         # a Party in the model or in `add.parties`
    generated_by: "claude-code 2.x, run 1234" # tool and run, as on an Assertion
    rationale: Why this change.
    add:                                      # new objects, by collection
      mitigations: [...]
      views: [{id: view:x, name: ..., projection: graph, focus_query: "a -> b"}]
    edit:                                     # field changes to existing objects
      - {collection: components, id: component:x, set: {name: ...}, unset: [description]}
    remove:                                   # objects to take out
      - {collection: mitigations, id: mitigation:y}
    assertions:                               # claims and selections; always `proposed`
      - {id: assertion:x, predicate: mitigates, subject: ..., object: ...}

The proposals file is spec/vectors/proposals/<model stem>.proposals.yaml. GET /proposals
and GET /sdl list its entries, so the app shows them with the review-status UI.
"""

from __future__ import annotations

import copy
import errno
import hashlib
import json
import os
import secrets
import stat
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

try:
    import fcntl
except ImportError:  # Windows: there, run one `tmodel propose` or `tmodel accept` at a time
    fcntl = None

from engine import sdl
from engine.graph import AttackGraph, GraphError
from engine.model_graph import COLLECTION_DOMAIN_TYPES, RELATIONSHIP_SLOTS, project_model_graph
from engine.paths import enumerate_paths

PATCH_SCHEMA = "tmodel.patch/v1"
PATCH_SCHEMAS = ("tmodel.patch/v0", PATCH_SCHEMA)
PROPOSALS_SCHEMA = "tmodel.proposals/v0"
# im-: a model `tmodel import-sbom` made (#281); its links are reviewed like any proposal.
MODEL_PREFIXES = ("mvp-", "tv-", "pv-", "im-", "sdl-")
SDL_PREFIX = "sdl-"
# Collections a patch may add to, edit or remove from. Reviews are never among them:
# only the sponsor writes a Review (`tmodel accept`). Assertions are made with
# `assertions`, and may be edited or removed as a proposal.
ADDABLE_SDL = (
    "sdl_practices",
    "evidence_items",
    "requirement_sources",
    "requirements",
    "milestones",
    "gates",
    "parties",
    "views",
)
ADDABLE_THREAT = (
    # Reading additional object types in the graph adapter must not expand
    # the collections a threat-model proposal is allowed to change.
    *(
        c
        for c in COLLECTION_DOMAIN_TYPES
        if c
        not in ("reviews", "assertions", "sdl_practices", "evidence_items", "requirement_sources")
    ),
    # Accepted via ADR-0011 (DL-0024); not yet in the graph adapter's map.
    "assets",
    "trust_boundaries",
    "data_flows",
)
# The older name, kept for callers of the v0 hook.
ADDABLE = ADDABLE_SDL
# Keys that record a decision; a proposal may not carry or set them.
DECISION_KEYS = frozenset(
    {"review_status", "reviews", "reviewer", "approved_by", "decided_by", "approval_status"}
)
PATCH_KEYS = frozenset(
    {
        "schema",
        "target",
        "proposed_by",
        "generated_by",
        "rationale",
        "add",
        "edit",
        "remove",
        "assertions",
    }
)


NOT_CHANGEABLE = "is not a collection a proposal may change"
# What an Assertion claims: an edit may not change it, so a Review of the claim never
# comes to stand for another one (kriishnaa-18's review of d883408).
RELATIONSHIP = ("subject", "predicate", "object")
# What says which thing an object is, as the schema describes each slot: its id in an
# outside catalog (`catalog_ref`: a CVE, CWE or CAPEC), the same vulnerability's other ids
# (`alias_ids`), a product's or component's instance identity (`identifiers`, ADR-0002) and
# `version`, and the library record a requirement comes from (`source_ref`, ADR-0012, with
# `version` pinning its edition). An object a judged Assertion names keeps them.
IDENTITY_SLOTS = ("catalog_ref", "alias_ids", "identifiers", "version", "source_ref")
LOCK_TIMEOUT_S = 10.0  # how long a proposal or decision waits for another on the folder
# DEC-001b slots a core model (mvp-) may not set: CI refuses them there (schema.yml runs
# design-log/0021-mvp-core-attack-path-vectors/check-edges.py on spec/vectors/mvp-*).
CORE_PREFIX = "mvp-"
GOVERNED_SLOTS = frozenset({"conformance_status"})


class ProposalError(ValueError):
    """The patch is not a valid proposal; nothing was written."""


def model_kind(model: Path | str) -> str:
    """`sdl` for an SDL model, `threat` for a threat or attack-path model."""
    return "sdl" if Path(model).name.startswith(SDL_PREFIX) else "threat"


def addable(kind: str) -> tuple[str, ...]:
    return ADDABLE_SDL if kind == "sdl" else ADDABLE_THREAT


def proposals_path(model: Path) -> Path:
    return model.parent / "proposals" / f"{model.stem}.proposals.yaml"


def decided_path(model: Path) -> Path:
    """The model's decision log, which `tmodel accept` writes."""
    return model.parent / "proposals" / f"{model.stem}.decided.yaml"


def unfinished_decision(model: Path) -> tuple[Path, Path] | None:
    """The first working file that a `tmodel accept` which did not finish left beside the
    model, its proposals file or its decision log (`.<name>.accept-*`), with the file it
    is beside; or None. The next decision and the next proposal stop while one is there,
    whichever files they write: a copy may hold the only earlier text of the file beside
    it, and a link there must not be written through (the reviews of #293's fixes).
    Raises OSError when a folder cannot be read."""
    for path in (model, proposals_path(model), decided_path(model)):
        prefix = f".{path.name}.accept-"
        try:
            left = sorted(name for name in os.listdir(path.parent) if name.startswith(prefix))
        except FileNotFoundError:
            continue
        if left:
            return path, path.with_name(left[0])
    return None


def what_to_do(model: Path, path: Path, left: Path) -> str:
    """What the working file `left`, beside `path`, holds, and what the sponsor does with
    it. Done as it says, one at a time, these return the three files to where that
    decision left them: all as before it, or, if the decision log records it, all as
    decided. A copy of the earlier text is named `.accept-old-` only once it is whole,
    so one with that name can always be put back."""
    where = f"{left.name} is beside {path.name}"
    if left.is_symlink() or not left.is_file():
        return f"{where}, where a decision keeps its working files, but is not one: move it away"
    by = "left by a decision that did not finish"
    if left.name.startswith(f".{path.name}.accept-new-"):
        return f"{where}, {by}: text that never took {path.name}'s place. Delete it"
    if left.name.startswith(f".{path.name}.accept-copy-"):
        made = "made before any file changed"
        return f"{where}, {by}: an unfinished copy of {path.name}, {made}. Delete it"
    if not left.name.startswith(f".{path.name}.accept-old"):
        return f"{where}, {by}. Move it away or delete it"
    if path.is_file() and not path.is_symlink() and left.read_bytes() == path.read_bytes():
        return f"{where}, {by}: a copy of {path.name} with the same text. Delete it"
    log = decided_path(model).name
    return (
        f"{where}, {by}: {path.name}'s text from before that decision. If {log} records "
        f"the decision, delete the copy; if not, rename the copy to {path.name}, replacing "
        "that file"
    )


@contextmanager
def model_lock(model: Path, error: type[ValueError] = ProposalError) -> Iterator[None]:
    """One `tmodel propose`, `tmodel accept` or `tmodel import-sbom --force` at a time on
    the models in `model`'s folder: an exclusive flock on the folder, which a proposal
    or a decision holds from its first read of a model, its proposals or its decision log
    to its last write, and a forced import from its last look at the files it replaces
    (it noted them before it built the new model) to its write.
    Two at once could both report success while one's change and its decision were lost
    (kriishnaa-18's review of d883408). Waits up to LOCK_TIMEOUT_S for the other to end,
    then raises `error`. Without fcntl (Windows) it locks nothing: there, run one at a
    time."""
    if fcntl is None:
        yield
        return
    folder = model.parent
    try:
        descriptor = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError as exc:
        raise error(
            f"could not open {folder.name}/ to wait for other proposals and decisions "
            f"({exc.strerror or exc}); nothing was changed"
        ) from exc
    try:
        deadline = time.monotonic() + LOCK_TIMEOUT_S
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise error(
                        f"another `tmodel propose`, `tmodel accept` or `tmodel import-sbom` "
                        f"on {folder.name}/ did not end within {LOCK_TIMEOUT_S:g} seconds; "
                        "try again when it has; nothing was changed"
                    ) from None
                time.sleep(0.01)
            except OSError as exc:
                raise error(
                    f"could not lock {folder.name}/ ({exc.strerror or exc}); nothing was changed"
                ) from exc
        yield
    finally:
        os.close(descriptor)


def check_schema(doc: Mapping[str, Any], model: Path, state: str = " as it would then be") -> None:
    """The checks the desktop app makes of a model before it starts a project from it
    (engine/model_workspace.py, as packaged: no LinkML): the schema of the container of
    the model's family (ExampleModelProposed for an im- model, as CI checks it), the
    graph and the risk calculation. A proposal or a decision that would leave a model
    the app refuses is refused before anything is written (kriishnaa-18's review of
    d883408). So is a core model (mvp-) with a slot CI refuses there (GOVERNED_SLOTS).
    `state` says which model the message is about. Raises ProposalError."""
    # Imported here: model_workspace imports core, which imports this module.
    from engine.model_workspace import ProjectWorkspace
    from engine.review_workspace import ReviewError

    try:
        ProjectWorkspace(schema_check=False).validate_example(model.name, doc)
    except ReviewError as exc:
        where = f" (at {exc.field})" if exc.field else ""
        raise ProposalError(
            f"proposal refused: the app would refuse {model.name}{state}{where}: {exc.message}"
        ) from exc
    if not model.name.startswith(CORE_PREFIX):
        return
    for items in doc.values():
        for item in items if isinstance(items, list) else []:
            for slot in sorted(GOVERNED_SLOTS & set(item if isinstance(item, dict) else ())):
                raise ProposalError(
                    f"proposal refused: CI would refuse {model.name}{state}: "
                    f"{item.get('id')} sets {slot}, a DEC-001b slot that a core model "
                    "(mvp-) may not set (design-log/0021-mvp-core-attack-path-vectors/"
                    "check-edges.py)"
                )


def read_yaml(path: Path) -> Any:
    """A YAML file's document. Raises ProposalError, not a traceback, for text that is not
    YAML, such as merge-conflict markers left in it (the review of #293's fixes), or for a
    value PyYAML cannot build, such as an impossible date."""
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, ValueError) as exc:
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        raise ProposalError(f"{path.name} is not valid YAML: {first}") from exc


def load_proposals(model: Path) -> list[dict[str, Any]]:
    path = proposals_path(model)
    if not path.is_file():
        return []
    doc = read_yaml(path) or {}
    if (
        not isinstance(doc, dict)
        or doc.get("schema") != PROPOSALS_SCHEMA
        or not isinstance(doc.get("proposals"), list)
    ):
        raise ProposalError(f"{path.name}: not a {PROPOSALS_SCHEMA} file")
    return doc["proposals"]


def proposals_text(model: Path, proposals: list[Mapping[str, Any]]) -> str | None:
    """The proposals file's text for `proposals`; None when there are none, and no file."""
    if not proposals:
        return None
    out = {
        "schema": PROPOSALS_SCHEMA,
        "target": model.name,
        "note": "Pending proposals (DL-0044, DL-0046). Nothing here is accepted; "
        "the sponsor decides each one with `tmodel accept` in a PR (PROC-0002).",
        "proposals": list(proposals),
    }
    return yaml.safe_dump(out, sort_keys=False, allow_unicode=True)


def write_proposals(model: Path, proposals: list[Mapping[str, Any]]) -> None:
    """Write the model's proposals file, or remove it when there are none. The text goes to
    a new file beside it, which then takes its place, so a write that stops part way, as on
    a full disk, leaves the pending proposals as they were (the review of #293's fixes:
    the file was emptied, then written in place)."""
    path = proposals_path(model)
    text = proposals_text(model, proposals)
    if path.is_symlink():
        raise ProposalError(f"{path.name} is a link, where a file goes; nothing was written")
    try:
        if text is None:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        new = new_file_beside(path, text, "propose-new")
        try:
            os.replace(new, path)
        except OSError:
            new.unlink(missing_ok=True)
            raise
    except OSError as exc:
        doing = "remove" if text is None else "write"
        raise ProposalError(
            f"could not {doing} {path.name} ({exc.strerror or exc}); the pending proposals "
            "are as they were"
        ) from exc


def new_file_beside(path: Path, text: str | bytes, kind: str) -> Path:
    """A new file beside `path` holding `text`, to take its place: `.<name>.<kind>-<random>`,
    made only where no file or link has that name (O_EXCL), so nothing left there is
    written through. It has the mode of the regular file at `path`, given while it is
    still empty, so a private model's new text is never open to others, or for a new file
    0o666 less the umask, as `tmodel import-sbom` makes its files. If writing it fails,
    it is removed and the error comes out."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        info = None
    mode = info.st_mode & 0o777 if info is not None and stat.S_ISREG(info.st_mode) else None
    for _ in range(16):
        new = path.with_name(f".{path.name}.{kind}-{secrets.token_hex(6)}")
        try:
            descriptor = os.open(
                new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666 if mode is None else 0o600
            )
        except FileExistsError:
            continue
        try:
            with (
                os.fdopen(descriptor, "wb")
                if isinstance(text, bytes)
                else os.fdopen(descriptor, "w", encoding="utf-8")
            ) as handle:
                if mode is not None:
                    os.chmod(new, mode)
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            try:
                new.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return new
    raise FileExistsError(errno.EEXIST, "no free name for a new file", str(path.parent))


def _find(doc: Mapping[str, Any], collection: str, object_id: str) -> int | None:
    for i, o in enumerate(doc.get(collection) or []):
        if isinstance(o, dict) and o.get("id") == object_id:
            return i
    return None


def apply_record(
    out: dict[str, Any], record: Mapping[str, Any], *, assertion_status: str | None = None
) -> dict[str, Any]:
    """Fold one proposal into `out` (in place): adds, then edits, removals, assertions."""
    for coll, items in (record.get("objects") or {}).items():
        out[coll] = list(out.get(coll) or []) + copy.deepcopy(list(items))
    for e in record.get("edits") or []:
        i = _find(out, e["collection"], e["id"])
        if i is None:
            raise ProposalError(f"edit {e['id']}: not in {e['collection']}")
        obj = dict(out[e["collection"]][i])
        obj.update(copy.deepcopy(e.get("set") or {}))
        for key in e.get("unset") or []:
            obj.pop(key, None)
        out[e["collection"]] = list(out[e["collection"]])
        out[e["collection"]][i] = obj
    for r in record.get("removals") or []:
        i = _find(out, r["collection"], r["id"])
        if i is None:
            raise ProposalError(f"remove {r['id']}: not in {r['collection']}")
        out[r["collection"]] = [o for j, o in enumerate(out[r["collection"]]) if j != i]
    added = copy.deepcopy(list(record.get("assertions") or []))
    if assertion_status:
        for a in added:
            a["assertion_status"] = assertion_status
    if added:
        out["assertions"] = list(out.get("assertions") or []) + added
    return out


def merged(doc: Mapping[str, Any], proposals: list[Mapping[str, Any]]) -> dict[str, Any]:
    """The model with every pending proposal folded in (still all `proposed`)."""
    out = copy.deepcopy(dict(doc))
    for p in proposals:
        apply_record(out, p)
    return out


def _fail(problems: list[str]) -> None:
    if problems:
        raise ProposalError("proposal refused:\n  " + "\n  ".join(problems))


def _check_ref(item: Any, what: str, problems: list[str]) -> bool:
    if not isinstance(item, dict) or not all(
        isinstance(item.get(k), str) and item[k] for k in ("collection", "id")
    ):
        problems.append(f"each {what} needs a collection and an id")
        return False
    if item["collection"] == "reviews":
        problems.append(f"{what} {item['id']}: reviews are written only by the sponsor")
        return False
    return True


def check_patch(patch: Any, kind: str = "sdl") -> None:
    """Shape and decision rules that need no model."""
    if not isinstance(patch, dict):
        raise ProposalError("a patch is a mapping")
    problems = []
    if patch.get("schema") not in PATCH_SCHEMAS:
        problems.append(f"schema must be one of {', '.join(map(repr, PATCH_SCHEMAS))}")
    for key in sorted(set(patch) - PATCH_KEYS):
        problems.append(f"unknown key {key!r} (reviews and decisions cannot be proposed)")
    if patch.get("schema") == "tmodel.patch/v0":
        for key in ("edit", "remove"):
            if key in patch:
                problems.append(f"{key} needs schema {PATCH_SCHEMA!r}")
    for key in ("target", "proposed_by", "generated_by", "rationale"):
        if not isinstance(patch.get(key), str) or not patch[key].strip():
            problems.append(f"{key} is required")
    allowed = addable(kind)
    add = patch.get("add") or {}
    if not isinstance(add, dict):
        problems.append("add must map collection names to lists")
        add = {}
    for coll, items in add.items():
        if coll not in allowed:
            problems.append(
                f"add.{coll}: not a collection a proposal may add to ({', '.join(allowed)})"
            )
            continue
        if not isinstance(items, list) or not all(
            isinstance(i, dict) and isinstance(i.get("id"), str) and i["id"] for i in items
        ):
            problems.append(f"add.{coll}: a list of objects, each with an id")
            continue
        for item in items:
            for key in sorted(DECISION_KEYS & item.keys()):
                problems.append(f"{item['id']}: {key!r} records a decision; only a human sets it")
    for party in _listed(add.get("parties")):
        if party.get("party_kind") not in ("software_agent", "person"):
            problems.append(f"{party.get('id')}: a proposing party is a software_agent or person")
    for view in _listed(add.get("views")):
        _check_view(view, problems)
    edits = patch.get("edit") or []
    removes = patch.get("remove") or []
    if not isinstance(edits, list) or not isinstance(removes, list):
        problems.append("edit and remove must be lists")
        edits, removes = [], []
    changeable = (*allowed, "assertions")
    for e in edits:
        if not _check_ref(e, "edit", problems):
            continue
        if e["collection"] not in changeable:
            problems.append(f"edit {e['id']}: {e['collection']} {NOT_CHANGEABLE}")
        sets, unset = e.get("set") or {}, e.get("unset") or []
        if (
            not isinstance(sets, dict)
            or not isinstance(unset, list)
            or not all(isinstance(k, str) for k in unset)
            or not (sets or unset)
        ):
            problems.append(f"edit {e['id']}: give `set` (a mapping) and/or `unset` (a list)")
            continue
        if both := sorted(set(sets) & set(unset)):  # which one would win?
            problems.append(
                f"edit {e['id']}: a slot cannot be both set and unset (here: {', '.join(both)})"
            )
        if "id" in sets or "id" in unset:
            problems.append(f"edit {e['id']}: an id cannot change; remove and add instead")
        for key in sorted((DECISION_KEYS | {"assertion_status"}) & (set(sets) | set(unset))):
            problems.append(f"edit {e['id']}: {key!r} records a decision; only a human sets it")
        claim = [k for k in RELATIONSHIP if k in sets or k in unset]
        if e["collection"] == "assertions" and claim:
            problems.append(
                f"edit {e['id']}: an assertion's subject, predicate and object cannot change "
                f"(here: {', '.join(claim)}), or a review of it would come to stand for another "
                "claim; propose a new assertion instead, which the sponsor reviews afresh"
            )
    for r in removes:
        if _check_ref(r, "remove", problems) and r["collection"] not in changeable:
            problems.append(f"remove {r['id']}: {r['collection']} {NOT_CHANGEABLE}")
    assertions = patch.get("assertions") or []
    if not isinstance(assertions, list):
        problems.append("assertions must be a list")
        assertions = []
    if not add and not assertions and not edits and not removes:
        problems.append("the patch proposes nothing")
    for a in assertions:
        if not isinstance(a, dict) or not all(
            isinstance(a.get(k), str) and a[k] for k in ("id", "predicate", "subject", "object")
        ):
            problems.append("each assertion needs id, predicate, subject and object")
            continue
        status = a.get("assertion_status", "proposed")
        if status != "proposed":
            problems.append(
                f"{a['id']}: assertion_status {status!r}; a proposal is always 'proposed'"
            )
        for key in sorted(DECISION_KEYS & a.keys()):
            problems.append(f"{a['id']}: {key!r} records a decision; only a human sets it")
    _fail(problems)


def judged(doc: Mapping[str, Any]) -> dict[str, str]:
    """Each Assertion a Review judges, with the first Review that does."""
    out: dict[str, str] = {}
    for review in doc.get("reviews") or []:
        if isinstance(review, dict) and isinstance(review.get("reviews"), str):
            out.setdefault(review["reviews"], str(review.get("id")))
    return out


_ABSENT = object()  # a slot an object does not have


def _listed(items: Any) -> list[dict[str, Any]]:
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _members(value: Any) -> frozenset[str]:
    """The ids a slot lists (a single one is a list of one), whose order says nothing."""
    if value is _ABSENT or value is None:
        return frozenset()
    return frozenset(map(str, value if isinstance(value, list) else [value]))


def _canon(value: Any) -> str:
    """The same text for the same value, whatever its keys are: json.dumps sorts only keys
    of one type and takes no date as a key, so a list holding such a mapping ended in a
    traceback (the third review agent's finding on these rules). A mapping's or a set's
    order says nothing."""
    if isinstance(value, dict):
        return "{" + ",".join(sorted(f"{_canon(k)}:{_canon(v)}" for k, v in value.items())) + "}"
    if isinstance(value, (set, frozenset)):
        return "set{" + ",".join(sorted(map(_canon, value))) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(map(_canon, value)) + "]"
    return f"{type(value).__name__}:{value!r}"


def _same(before: Any, after: Any) -> bool:
    """The same value; a list in another order is the same list."""
    if isinstance(before, list) and isinstance(after, list):
        return sorted(map(_canon, before)) == sorted(map(_canon, after))
    return before == after


def _by_id(doc: Mapping[str, Any]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Every object in the model, by id, with its collection."""
    return {
        o["id"]: (coll, o)
        for coll, items in doc.items()
        for o in _listed(items)
        if isinstance(o.get("id"), str)
    }


def _parties(doc: Mapping[str, Any]) -> set[str]:
    return {p["id"] for p in _listed(doc.get("parties")) if isinstance(p.get("id"), str)}


def _named(doc: Mapping[str, Any], reviews: Mapping[str, str]) -> dict[str, tuple[str, str]]:
    """Each object a judged Assertion names, as its subject or object, with the first such
    Assertion and the Review that judged it."""
    out: dict[str, tuple[str, str]] = {}
    for a in _listed(doc.get("assertions")):
        if isinstance(a.get("id"), str) and a["id"] in reviews:
            for end in (a.get("subject"), a.get("object")):
                if isinstance(end, str):
                    out.setdefault(end, (a["id"], reviews[a["id"]]))
    return out


_Route = tuple[str | None, frozenset[str], frozenset[tuple[str, str]]]
_Verdict = tuple[bool, str | None]  # reviewed, and the review status, as a route shows them
_Listed = dict[str, dict[_Route, tuple[tuple[str, ...], _Verdict]] | str]


def _routes(doc: Mapping[str, Any]) -> _Listed | None:
    """For each threat, the routes the app lists for it, found as the app finds them
    (engine/paths.py), each with its steps in order and the verdict it shows; or why they
    cannot be listed. A route is its path, its steps and the `precedes` among them (so the
    same steps put together another way are another route); a gate counts through the
    steps it puts together. None when the model has no attack graph."""
    try:
        graph = AttackGraph.from_dict(doc)
    except (GraphError, KeyError, TypeError, ValueError, AttributeError):
        return None
    out: _Listed = {}
    for threat in graph.threats():
        try:
            found = enumerate_paths(graph, threat)
        except GraphError as exc:
            out[threat] = str(exc)
            continue
        routes = {}
        for route in found:
            inside = set(route.steps)
            key = (
                route.authored_path,
                frozenset(route.steps),
                frozenset(
                    (s, t) for s in route.steps for t in graph.steps[s].precedes if t in inside
                ),
            )
            routes[key] = (route.steps, (route.review.reviewed, route.review.review_status))
        out[threat] = routes
    return out


def _shows(verdict: _Verdict) -> bool:
    """Whether a route shows a Review's verdict: reviewed, or a review status."""
    return verdict[0] or verdict[1] is not None


def _verdict(verdict: _Verdict) -> str:
    return f"{'reviewed' if verdict[0] else 'not reviewed'}: {verdict[1] or 'no review status'}"


def _check_routes(
    doc: Mapping[str, Any],
    after: Mapping[str, Any],
    reviews: Mapping[str, str],
    problems: list[str],
) -> None:
    """No route comes to show a Review's verdict it did not show before, nor another one;
    see _check_judged."""
    if not doc.get("attack_paths") and not after.get("attack_paths"):
        return
    now = _routes(after)
    if now is None:
        return  # no attack graph: the model checks refuse it
    shown = {
        threat: {key: v for key, v in routes.items() if _shows(v[1])}
        for threat, routes in now.items()
        if isinstance(routes, dict)
    }
    was = _routes(doc)
    if was is None:
        if any(shown.values()):
            problems.append(
                "the model as it is has no attack graph the app can read, so whether this "
                "proposal makes a route show a Review's verdict it was not given cannot be "
                "told; the sponsor fixes the model first (PROC-0002)"
            )
        return
    claims = {
        (a["subject"], a["object"]): a["id"]
        for a in _listed(doc.get("assertions"))
        if a.get("id") in reviews
        and a.get("predicate") == "realizes_threat"
        and isinstance(a.get("subject"), str)
        and isinstance(a.get("object"), str)
    }
    for threat in sorted(set(was) | set(now)):
        before, routes = was.get(threat, {}), now.get(threat, {})
        if isinstance(routes, str):
            continue  # routes the app cannot list: its checks refuse the model (check_schema)
        if isinstance(before, str):
            if shown.get(threat, {}):
                problems.append(
                    f"{threat}: its routes cannot be listed in the model as it is ({before}), so "
                    "whether this proposal makes a route show a Review's verdict it was not "
                    "given cannot be told; the sponsor fixes the model first (PROC-0002)"
                )
            continue
        shapes = {key[:2] for key, (_, verdict) in before.items() if _shows(verdict)}
        for key in sorted(
            shown.get(threat, {}), key=lambda k: (routes[k][0], str(k[0]), sorted(k[2]))
        ):
            path, (listed, verdict) = key[0], routes[key]
            steps = " -> ".join(listed)
            assertion = claims.get((path, threat))
            who = f"{reviews[assertion]} judged {assertion}" if assertion else "a Review judged it"
            if key in before:  # the same route: does it show the same verdict?
                if before[key][1] != verdict:
                    problems.append(
                        f"{path}: {who}, so the verdict its route shows cannot change (here: "
                        f"{_verdict(before[key][1])} would become {_verdict(verdict)}, along "
                        f"{steps}, for {threat}); what a Review decided stays as it decided "
                        "(PROC-0002)"
                    )
                continue
            if key[:2] in shapes:
                what = (
                    "how a route that review stands for fits together cannot change (here: "
                    f"which steps precede which along {steps}, for {threat})"
                )
            else:
                what = (
                    f"that review cannot come to stand for another route (here: {steps}, for "
                    f"{threat})"
                )
            problems.append(
                f"{path}: {who}, so {what}; a changed route is a new attack path, with a new "
                "assertion, which the sponsor reviews afresh (PROC-0002)"
            )


def _check_reviewers(doc: Mapping[str, Any], after: Mapping[str, Any], problems: list[str]) -> None:
    """A Party a Review names as its reviewer stays, as the kind of Party it is: the app
    counts a Review as a person's by its reviewer's `party_kind` (an assertion's and a
    route's verdict in engine/review.py, the release gate's in tara_gate.py), so a
    reviewer made an organization, taken away, or added under an id no Party had, changed
    which verdicts count (the third review agent's finding on these rules)."""
    wrote: dict[str, str] = {}
    for review in _listed(doc.get("reviews")):
        if isinstance(review.get("reviewer"), str):
            wrote.setdefault(review["reviewer"], str(review.get("id")))
    was = {p["id"]: p for p in _listed(doc.get("parties")) if isinstance(p.get("id"), str)}
    now = {p["id"]: p for p in _listed(after.get("parties")) if isinstance(p.get("id"), str)}

    def kind(party: Mapping[str, Any]) -> str:
        return repr(party["party_kind"]) if "party_kind" in party else "none"

    for pid, review in sorted(wrote.items()):
        old, new = was.get(pid), now.get(pid)
        if old is not None and new is None:
            what = "it would be taken away"
        elif old is None and new is not None:
            what = "it would be added, though no party had the id"
        elif old is not None and new is not None and kind(old) != kind(new):
            what = f"its party_kind would change from {kind(old)} to {kind(new)}"
        else:
            continue
        problems.append(
            f"{pid}: {review} names it as the reviewer, so whether it is a party, and of what "
            f"kind, cannot change (here: {what}): the app counts a review as a person's by "
            "it; who reviewed is the sponsor's to record, not a proposal's (PROC-0002)"
        )


def _check_judged(doc: Mapping[str, Any], after: Mapping[str, Any], problems: list[str]) -> None:
    """What a Review judged stays as the Review judged it, in the model a proposal would
    make (`after`, folded in as `tmodel accept` folds it): a changed claim is a new
    Assertion, which the sponsor reviews afresh, and the old one stays as the record
    (PROC-0002). The two models themselves are compared, so no way of writing the change
    (an edit, a removal and an addition, a slot set and unset) gets around it (three review
    agents' findings on the fixes for kriishnaa-18's review of d883408):

    - an Assertion a Review judges stays as it is, in every field; an id a Review judges
      that nothing has gets nothing, or the Review would judge what it never saw;
    - a Party a Review names as its reviewer stays, as the kind of Party it is
      (_check_reviewers);
    - an object a judged Assertion names, as its subject or object, keeps what says which
      thing it is (IDENTITY_SLOTS); taking it away leaves the Assertion naming nothing,
      which the model checks refuse, and an id it names that nothing has gets nothing;
    - an attack path such an Assertion names keeps the steps it lists (in any order) and
      the threat it realizes;
    - no route the app lists comes to show a Review's verdict it did not show before, nor
      another verdict. The app finds a threat's routes backwards from its paths' last steps
      through every step that precedes, listed or not, and shows each with the review of
      the listed path it shares most steps with, the first in the file on a tie
      (engine/paths.py), so a step put before a reviewed path's steps, a gate or a
      `precedes` changed, or another path for the threat taken away could each make a
      review stand for a route it never stood for. A route can still lose the review it
      shows: a new path that shares more of its steps takes it, unreviewed. Routes the app
      cannot list (a cycle in `precedes` on a threat's routes, say) its checks refuse; when
      the model as it is has them, a change that would list them showing a verdict waits
      for the sponsor to fix the model, since there is nothing to compare it with.

    Words (a name, a description) and other links may change: the sponsor sees each such
    change in the proposal they decide."""
    reviews = judged(doc)
    if not reviews:
        return
    was, now = _by_id(doc), _by_id(after)
    for aid, review in reviews.items():
        if aid in was and now.get(aid) != was[aid]:
            problems.append(
                f"{aid}: {review} judged this assertion as it is, so it cannot change; "
                "propose a new assertion instead, which the sponsor reviews afresh, and this "
                "one stays as the record (PROC-0002)"
            )
        elif aid not in was and aid in now:
            problems.append(
                f"{aid}: {review} judges this id, which nothing in the model as it is has, so "
                "nothing can be added under it, or that review would judge what it never saw; "
                "give it another id (PROC-0002)"
            )
    _check_reviewers(doc, after, problems)
    for oid, (assertion, review) in _named(doc, reviews).items():
        if oid not in was:
            if oid in now:
                problems.append(
                    f"{oid}: {review} judged {assertion}, which names this id, though nothing "
                    "in the model as it is has it, so nothing can be added under it, or that "
                    "review would stand for what it never saw; give it another id (PROC-0002)"
                )
            continue
        if oid not in now:
            continue  # an assertion naming nothing: the model checks refuse it
        (coll, old), (_, new) = was[oid], now[oid]
        slots = [s for s in IDENTITY_SLOTS if not _same(old.get(s, _ABSENT), new.get(s, _ABSENT))]
        if slots:
            problems.append(
                f"{oid}: {review} judged {assertion}, which names this object as it is, so "
                f"what says which one it is cannot change (here: {', '.join(slots)}); propose "
                "a new one with a new assertion instead, which the sponsor reviews afresh "
                "(PROC-0002)"
            )
        if coll != "attack_paths":
            continue
        if _members(old.get("steps")) != _members(new.get("steps")):
            problems.append(
                f"{oid}: {review} judged {assertion}, which names this attack path as it is, "
                "so the steps it lists cannot change; propose a new attack path with a new "
                "assertion instead, which the sponsor reviews afresh (PROC-0002)"
            )
        if not _same(old.get("realizes_threat", _ABSENT), new.get("realizes_threat", _ABSENT)):
            problems.append(
                f"{oid}: {review} judged {assertion}, which names this attack path as it is, "
                "so the threat it realizes cannot change; propose a new attack path with a new "
                "assertion instead, which the sponsor reviews afresh (PROC-0002)"
            )
    _check_routes(doc, after, reviews, problems)


def _id_problems(patch: Mapping[str, Any], known: set[str], doc: Mapping[str, Any]) -> list[str]:
    """Ids a patch, shaped as check_patch requires, reuses or gives twice, and changes that
    name nothing in the model or one thing twice."""
    new_ids = [o["id"] for items in (patch.get("add") or {}).values() for o in items]
    new_ids += [a["id"] for a in patch.get("assertions") or []]
    problems = [f"{i}: id already exists" for i in new_ids if i in known]
    problems += [
        f"{i}: id given twice" for i in sorted({i for i in new_ids if new_ids.count(i) > 1})
    ]
    changes = [*(patch.get("edit") or []), *(patch.get("remove") or [])]
    problems += [
        f"{c['id']}: not in the model's {c['collection']}"
        for c in changes
        if _find(doc, c["collection"], c["id"]) is None
    ]
    touched = [c["id"] for c in changes]
    problems += [
        f"{i}: changed twice in one patch"
        for i in sorted({i for i in touched if touched.count(i) > 1})
    ]
    return problems


def check_record(record: Mapping[str, Any], doc: Mapping[str, Any], model: Path) -> None:
    """The rules `tmodel propose` checks a patch against (its shape, its ids, its proposer
    and what a Review judged), checked again on the model as it is now, before the
    sponsor accepts it: an older engine may have written the record, or a person may have
    changed it by hand since (two review agents' findings on the fixes for kriishnaa-18's
    review of d883408). The model checks follow in `tmodel accept` itself. Raises
    ProposalError."""
    add = record.get("objects") or {}
    patch = {
        "schema": PATCH_SCHEMA,
        "target": model.name,
        "proposed_by": record.get("proposed_by"),
        "generated_by": record.get("generated_by"),
        "rationale": record.get("rationale"),
        "add": add,
        "edit": record.get("edits") or [],
        "remove": record.get("removals") or [],
        "assertions": record.get("assertions") or [],
    }
    check_patch(patch, model_kind(model))
    problems = _id_problems(patch, _ids(doc), doc)
    proposer = record["proposed_by"]
    if proposer not in _parties(doc) | {p["id"] for p in add.get("parties") or []}:
        problems.append(f"proposed_by {proposer}: not a Party in the model or the proposal")
    _fail(problems)
    _check_judged(doc, merged(doc, [record]), problems)
    _fail(problems)


def _check_view(view: Mapping[str, Any], problems: list[str]) -> None:
    if view.get("projection", "graph") != "graph":
        problems.append(f"{view.get('id')}: a saved KG view uses projection 'graph'")
    if not isinstance(view.get("focus_query"), str) or not view["focus_query"].strip():
        problems.append(f"{view.get('id')}: a saved KG view needs a focus_query")


def view_members(doc: Mapping[str, Any], focus_query: str) -> list[str]:
    """The object ids a saved View's `focus_query` selects (DL-0046).

    The query is `START_ID -> step -> step ...`, as in the example models. A step is:

    - a collection (`threat_instances`): the objects of that collection nearest (fewest
      links, either direction) to what the view has selected so far;
    - a relationship (`composed_of`, or an Assertion predicate such as `propagates_to`):
      follow it outward from the previous step; `composed_of*` follows it repeatedly.

    Text after `;` is a note for people and is ignored. Raises GraphError.
    """
    query = focus_query.split(";", 1)[0]
    tokens = [t.strip() for t in query.split("->")]
    if not tokens or not tokens[0]:
        raise GraphError("focus_query: expected `START_ID -> step ...`")
    types, links, outward = _link_index(doc)
    if tokens[0] not in types:
        raise GraphError(f"focus_query: {tokens[0]} is not an object in the model")
    relationships = {rel for (_source, rel) in outward}
    members, frontier = [tokens[0]], [tokens[0]]
    for token in tokens[1:]:
        name, repeat = token.rstrip("*"), token.endswith("*")
        if name in types.values() or name in (*ADDABLE_THREAT, *ADDABLE_SDL):
            step = _nearest(members, links, types, name)
        elif name in relationships or name in RELATIONSHIP_SLOTS:
            step, todo = [], list(frontier)
            while todo:
                found = sorted({t for f in todo for t in outward.get((f, name), ())} - set(step))
                step += found
                todo = found if repeat else []
        else:
            raise GraphError(f"focus_query: {token!r} is not a collection or relationship")
        members += [i for i in step if i not in members]
        frontier = step
    return members


def _link_index(
    doc: Mapping[str, Any],
) -> tuple[dict[str, str], dict[str, set[str]], dict[tuple[str, str], set[str]]]:
    """Every object's collection, its links (either direction) and its outward links
    by slot or Assertion predicate. Any field whose values are ids of objects in the
    model is a link, so the same query works on threat and SDL models."""
    types: dict[str, str] = {}
    for coll, items in doc.items():
        if isinstance(items, list) and coll != "views":
            for o in items:
                if isinstance(o, dict) and isinstance(o.get("id"), str):
                    types[o["id"]] = coll
    links: dict[str, set[str]] = {}
    outward: dict[tuple[str, str], set[str]] = {}

    def link(source: str, rel: str, target: str) -> None:
        links.setdefault(source, set()).add(target)
        links.setdefault(target, set()).add(source)
        outward.setdefault((source, rel), set()).add(target)

    for coll, items in doc.items():
        if not isinstance(items, list) or coll in ("views", "assertions"):
            continue
        for o in items:
            if not isinstance(o, dict) or not isinstance(o.get("id"), str):
                continue
            for slot, value in o.items():
                values = value if isinstance(value, list) else [value]
                for v in values:
                    if slot != "id" and isinstance(v, str) and v in types:
                        link(o["id"], slot, v)
    for a in doc.get("assertions") or []:
        if isinstance(a, dict) and a.get("subject") in types and a.get("object") in types:
            link(a["subject"], str(a.get("predicate")), a["object"])
    return types, links, outward


def _nearest(
    start: list[str], links: Mapping[str, set[str]], types: Mapping[str, str], collection: str
) -> list[str]:
    seen, layer = set(start), list(start)
    while layer:
        found = sorted(i for i in layer if types.get(i) == collection and i not in start)
        if found:
            return found
        nxt = sorted({t for f in layer for t in links.get(f, ()) if t not in seen})
        seen.update(nxt)
        layer = nxt
    return []


def validate(doc: Mapping[str, Any], kind: str, xwalk: Mapping[str, Any]) -> None:
    """The model checks a folded-in proposal must pass. Raises ProposalError."""
    try:
        if kind == "sdl":
            sdl.collect(dict(doc), dict(xwalk))
        else:
            AttackGraph.from_dict(doc)
            project_model_graph(doc)
        for view in doc.get("views") or []:
            view_members(doc, view.get("focus_query") or "")
    except (sdl.SdlError, GraphError, KeyError, TypeError) as exc:
        raise ProposalError(f"proposal refused: the model would not hold together: {exc}") from exc


def _ids(doc: Mapping[str, Any]) -> set[str]:
    return {
        o["id"]
        for items in doc.values()
        if isinstance(items, list)
        for o in items
        if isinstance(o, dict) and "id" in o
    }


def propose(
    patch: Mapping[str, Any],
    model: Path,
    xwalk: Mapping[str, Any],
    *,
    now: datetime | None = None,
    write: bool = True,
) -> dict[str, Any]:
    """Check `patch` against `model` and append it to the model's proposals file.

    Raises ProposalError (nothing written) when the patch breaks a rule, reuses an
    id, changes something that is not there or already has a pending change, or
    would leave the model with a dangling reference or a broken review rule.
    Returns the proposal record as written.
    """
    kind = model_kind(model)
    check_patch(patch, kind)
    with model_lock(model):  # from the first read to the write: one at a time
        return _propose(patch, model, xwalk, kind, now=now, write=write)


def _propose(
    patch: Mapping[str, Any],
    model: Path,
    xwalk: Mapping[str, Any],
    kind: str,
    *,
    now: datetime | None,
    write: bool,
) -> dict[str, Any]:
    try:  # first: the model may be left part way through a decision
        left = unfinished_decision(model)
    except OSError as exc:
        raise ProposalError(
            f"could not look beside {model.name}'s files for a decision that did not finish "
            f"({exc.strerror or exc}); nothing was written"
        ) from exc
    if left:  # the sponsor's to resolve: whoever proposes does not touch a model's files
        raise ProposalError(
            f"a `tmodel accept` on {model.name} did not finish and left {left[1].name} beside "
            f"{left[0].name}: the sponsor deals with it first, as `tmodel accept` explains, "
            "then propose again; nothing was written"
        )
    doc = read_yaml(model) or {}
    if not isinstance(doc, dict):
        raise ProposalError(f"{model.name}: not a model (its top level is not a mapping)")
    pending = load_proposals(model)
    current = merged(doc, pending)
    add = {k: list(v) for k, v in (patch.get("add") or {}).items()}
    problems = _id_problems(patch, _ids(current), doc)
    busy = {c["id"] for p in pending for c in [*(p.get("edits") or []), *(p.get("removals") or [])]}
    problems += [
        f"{c['id']}: already has a pending change; decide that one first"
        for c in [*(patch.get("edit") or []), *(patch.get("remove") or [])]
        if c["id"] in busy and _find(doc, c["collection"], c["id"]) is not None
    ]
    proposer = patch["proposed_by"]
    if proposer not in _parties(current) | {p["id"] for p in add.get("parties", [])}:
        problems.append(f"proposed_by {proposer}: not a Party in the model or the patch")
    _fail(problems)

    stamp = (now or datetime.now(UTC)).replace(microsecond=0)
    at = stamp.isoformat().replace("+00:00", "Z")
    assertions = [
        dict(
            a,
            assertion_status="proposed",
            asserted_by=proposer,
            asserted_at=at,
            generated_by=patch["generated_by"],
        )
        for a in patch.get("assertions") or []
    ]
    body: dict[str, Any] = {"objects": add}
    if patch.get("edit"):
        body["edits"] = copy.deepcopy(list(patch["edit"]))
    if patch.get("remove"):
        body["removals"] = [{"collection": r["collection"], "id": r["id"]} for r in patch["remove"]]
    body["assertions"] = assertions
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:10]
    record = {
        "id": f"proposal:{stamp.strftime('%Y%m%dT%H%M%SZ')}-{digest}",
        "status": "proposed",
        "proposed_by": proposer,
        "proposed_at": at,
        "generated_by": patch["generated_by"],
        "rationale": patch["rationale"],
        **body,
    }
    # What a Review judged, in the model this one would make, accepted before or after
    # those pending; `tmodel accept` checks again on the model as it is then.
    candidate = merged(doc, [*pending, record])
    _check_judged(doc, merged(doc, [record]), problems)
    if pending:
        _check_judged(current, candidate, problems)
    _fail(list(dict.fromkeys(problems)))
    # The model with this proposal folded in must still pass the model's checks, and the
    # app's: the schema of its family's container (kriishnaa-18's review of d883408).
    try:
        validate(candidate, kind, xwalk)
        check_schema(candidate, model)
    except ProposalError:
        # This proposal, the model as it is, or those already pending (the reviews of the
        # fixes)?
        blame = [(doc, f"{model.name} as it is fails its checks", "the sponsor fixes it")]
        if pending:
            blame.append(
                (
                    current,
                    f"the proposals already pending for {model.name} break its checks",
                    "the sponsor decides those",
                )
            )
        for base, what, who in blame:
            try:
                validate(base, kind, xwalk)
                check_schema(base, model, state="")
            except ProposalError as before:
                detail = str(before).removeprefix("proposal refused: ")
                raise ProposalError(
                    f"proposal refused: {what} ({detail}); {who} first, then propose again"
                ) from before
        raise
    if write:
        write_proposals(model, [*pending, record])
    return record


def summary(proposals: list[Mapping[str, Any]], doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What GET /sdl and GET /proposals show of the pending proposals."""
    parties = {p["id"]: p for p in doc.get("parties") or []}
    out = []
    for p in proposals:
        by = parties.get(p.get("proposed_by"), {})
        for extra in (p.get("objects") or {}).get("parties", []):
            if extra.get("id") == p.get("proposed_by"):
                by = extra
        out.append(
            {
                "id": p.get("id"),
                "state": "proposed",
                "by": "AI agent" if by.get("party_kind") == "software_agent" else "person",
                "at": p.get("proposed_at"),
                "generated_by": p.get("generated_by"),
                "rationale": p.get("rationale"),
                "objects": [
                    {"collection": c, "id": o.get("id"), "name": o.get("name", "")}
                    for c, items in (p.get("objects") or {}).items()
                    for o in items
                ],
                "changes": [
                    {
                        "action": "edit",
                        "collection": e.get("collection"),
                        "id": e.get("id"),
                        "fields": sorted([*(e.get("set") or {}), *(e.get("unset") or [])]),
                    }
                    for e in p.get("edits") or []
                ]
                + [
                    {
                        "action": "remove",
                        "collection": r.get("collection"),
                        "id": r.get("id"),
                        "fields": [],
                    }
                    for r in p.get("removals") or []
                ],
                "assertions": [
                    {
                        "id": a.get("id"),
                        "predicate": a.get("predicate"),
                        "object": a.get("object"),
                        "name": a.get("name", ""),
                    }
                    for a in p.get("assertions") or []
                ],
            }
        )
    return out


def views(doc: Mapping[str, Any], proposals: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Saved KG views for the Graph tab: the model's own, then the proposed ones.

    A proposed view (added or edited by a pending proposal) is marked `proposed` with
    its proposal id; a view a proposal would remove is marked `proposed_removal`.
    `node_ids` are the objects the view's focus query selects in the model with that
    proposal folded in, so a proposed view can show proposed objects.
    """
    out = []
    removing: dict[str, str] = {}
    for p in proposals:
        for r in p.get("removals") or []:
            if r.get("collection") == "views":
                removing[r["id"]] = p["id"]
    for v in doc.get("views") or []:
        out.append(
            _view_entry(
                doc,
                v,
                "proposed_removal" if v["id"] in removing else "accepted",
                removing.get(v["id"]),
            )
        )
    for p in proposals:
        folded = apply_record(copy.deepcopy(dict(doc)), p)
        edited = {e["id"] for e in p.get("edits") or [] if e.get("collection") == "views"}
        for v in folded.get("views") or []:
            added = v in (p.get("objects") or {}).get("views", [])
            if added or v["id"] in edited:
                out.append(_view_entry(folded, v, "proposed", p["id"]))
    return out


def _view_entry(
    doc: Mapping[str, Any], v: Mapping[str, Any], state: str, proposal: str | None
) -> dict[str, Any]:
    try:
        members, error = view_members(doc, v.get("focus_query") or ""), None
    except GraphError as exc:
        members, error = [], str(exc)
    entry = {
        "id": v.get("id"),
        "name": v.get("name", v.get("id")),
        "description": v.get("description", ""),
        "focus_query": v.get("focus_query", ""),
        "state": state,
        "proposal": proposal,
        "node_ids": members,
    }
    if error:
        entry["error"] = error
    return entry
