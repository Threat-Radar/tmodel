"""`tmodel accept`: the sponsor decides one pending proposal (DL-0046).

This is the only code that changes a model on a proposal's behalf, and a human runs
it. It is a CLI command, never an API route: the desktop app and the local API stay
read-only. It refuses to run on `main`, so the decision lands as a pull request.

- `--verdict accepted` applies the proposal to the model file: its additions, edits
  and removals, and its Assertions with `assertion_status: accepted`, each with a
  Review by the deciding sponsor. The rest of the file, comments included, is kept:
  only the touched blocks are rewritten, with each list's items at the indent the file
  gives them: `  - ` as the example models and `tmodel import-sbom` write them, or `- `
  as PyYAML writes by default, as a project's saved versions do (kriishnaa-18's
  re-review of #293).
- `--verdict rejected` or `changes_requested` leaves the model alone, but for the
  sponsor's Party when `--declare-sponsor` adds it.

Either way, a rewritten model must read back as the model the decision makes, and hold
together, before anything is written. Then the proposal leaves the proposals file and
goes to the model's decision log, spec/vectors/proposals/<model stem>.decided.yaml, with
who decided, when and why. If any of those files cannot be written, all of them are left
as they were; in the rare case one cannot even be put back, the error names it and the
copy that holds its earlier text. No decision starts while a file that one which did not
finish left is beside them, and the refusal says what to do with it.
"""

from __future__ import annotations

import copy
import errno
import os
import re
import secrets
import subprocess
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from engine import propose as P

VERDICTS = ("accepted", "rejected", "changes_requested")
SPONSOR_ROLE = "role:sponsor"
DECIDED_SCHEMA = "tmodel.decisions/v0"
PROTECTED_BRANCHES = ("main", "master")


class AcceptError(ValueError):
    """The decision was refused, and nothing was written; or, rarely, a file could not
    even be put back, which the message names with the copy of its earlier text."""


decided_path = P.decided_path  # the model's decision log


def current_branch(where: Path) -> str | None:
    """The git branch checked out at `where`, or None outside a git work tree."""
    try:
        out = subprocess.run(
            ["git", "-C", str(where), "symbolic-ref", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _is_sponsor(party: Mapping[str, Any]) -> bool:
    return party.get("party_kind") == "person" and SPONSOR_ROLE in (
        party.get("classifications") or []
    )


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ---- Text edits that keep the rest of the YAML file as it is ----

_TOP = re.compile(r"^[^\s#-]")
# A list item's first line, with its indent: "  - " in the example models and imports,
# "- " (at the key's own indent) where PyYAML's default layout wrote the file, as
# `model_workspace` saves a project's versions.
_ITEM = re.compile(r"^( *)-(?:\s|$)")
INDENT = "  "  # for a list's items, when the file has no list of items to copy the indent of


def _lines(text: str) -> list[str]:
    """`text` split at its newlines alone. `str.splitlines` also splits at U+2028, U+2029 and
    U+0085, which PyYAML writes as they are inside a quoted value (the review of #293's
    fixes): splitting there broke the value apart."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _dump_item(item: Mapping[str, Any], indent: str = INDENT) -> list[str]:
    text = yaml.safe_dump([dict(item)], sort_keys=False, allow_unicode=True, width=88)
    return [indent + line if line else line for line in _lines(text)]


def _indent(lines: list[str], head: int, end: int) -> str | None:
    """The indent of the items of the list `key:` heads at `head`, from its first item;
    None when its first line is not an item (an empty or inline list, or no list)."""
    for line in lines[head + 1 : end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        found = _ITEM.match(line)
        return found[1] if found else None
    return None


def _style(lines: list[str]) -> str:
    """The indent the file's lists use, from its first block list; INDENT if it has none."""
    for line in lines:
        if _TOP.match(line) and re.match(r"^[^:]+:\s*(#.*)?$", line):
            found = _block(lines, line.split(":", 1)[0])
            indent = _indent(lines, *found) if found else None
            if indent is not None:
                return indent
    return INDENT


def _block(lines: list[str], key: str) -> tuple[int, int] | None:
    """(header line, end) of a top-level `key:` block; end is exclusive.

    A comment at column 0 belongs to the block when the block goes on after it.
    """
    for i, line in enumerate(lines):
        if not re.match(rf"^{re.escape(key)}:(\s|$)", line):
            continue
        end = i + 1
        while end < len(lines):
            current = lines[end]
            if current.strip() and not current.startswith("#") and _TOP.match(current):
                break
            if current.startswith("#") or not current.strip():
                ahead = end
                while ahead < len(lines) and (
                    not lines[ahead].strip() or lines[ahead].startswith("#")
                ):
                    ahead += 1
                if ahead == len(lines) or _TOP.match(lines[ahead]):
                    break
                end = ahead
                continue
            end += 1
        return i, end
    return None


def _item(lines: list[str], key: str, object_id: str) -> tuple[int, int, str]:
    """(first line, end, indent) of the item `object_id` in the list `key:` heads."""
    found = _block(lines, key)
    if found is None:
        raise AcceptError(f"{key}: not in the model file")
    head, end = found
    indent = _indent(lines, head, end)
    if indent is None:
        raise AcceptError(f"{object_id}: {key} is not a list of items in the model file")
    start = f"{indent}- "
    # A comment needs a space before its `#`: `party:a#b` is another id than `party:a`.
    pattern = re.compile(rf"^{indent}-\s+id:\s*['\"]?{re.escape(object_id)}['\"]?(\s+#.*)?\s*$")
    for i in range(head + 1, end):
        if pattern.match(lines[i]):
            j = i + 1
            while j < end and not lines[j].startswith(start):
                j += 1
            while j > i + 1 and (not lines[j - 1].strip() or re.match(r"^\s{0,2}#", lines[j - 1])):
                j -= 1
            return i, j, indent
    raise AcceptError(f"{object_id}: cannot find its `{start}id:` line under {key}")


def _append(lines: list[str], key: str, items: list[Mapping[str, Any]]) -> list[str]:
    found = _block(lines, key)
    if found is None:
        body = [line for item in items for line in _dump_item(item, _style(lines))]
        while lines and not lines[-1].strip():
            lines = lines[:-1]
        return [*lines, "", f"{key}:", *body]
    head, end = found
    indent = _indent(lines, head, end)
    empty = re.match(rf"^{re.escape(key)}:\s*\[\]\s*(#.*)?$", lines[head])
    if empty:  # `key: []`, with or without a comment, becomes a list of items
        header = f"{key}:" + (f" {empty[1]}" if empty[1] else "")
        lines = [*lines[:head], header, *lines[head + 1 :]]
    if indent is None:  # no items yet: the file's own layout
        indent = _style(lines)
    body = [line for item in items for line in _dump_item(item, indent)]
    return [*lines[:end], *body, *lines[end:]]


def _bare(doc: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if v not in (None, [])}


def _first_line(exc: Exception) -> str:
    return str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__


class _UniqueKeys(yaml.SafeLoader):
    """A SafeLoader that refuses a mapping with the same key twice. PyYAML keeps the last
    one, so a second `views:` added after a `"views": []` the edits did not recognize
    read back as right (the review of #293's fixes); YAML 1.2 forbids it."""


def _unique_mapping(loader: _UniqueKeys, node: yaml.MappingNode, deep: bool = False) -> Any:
    seen: set[Any] = set()
    for key_node, _value in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue  # `<<` merges may repeat a key, as YAML allows
        key = loader.construct_object(key_node, deep=deep)
        try:
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"found the key {key!r} twice", key_node.start_mark
                )
            seen.add(key)
        except TypeError:
            continue  # an unhashable key, which construct_mapping refuses itself
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def _reads_back(new_text: str, expected: Mapping[str, Any], name: str) -> None:
    """Refuse a rewritten model text that is not valid YAML, that has a key twice, or that
    reads back as anything but `expected`: the caller then writes nothing."""
    try:
        got = yaml.load(new_text, Loader=_UniqueKeys)  # a SafeLoader
    except (yaml.YAMLError, ValueError) as exc:
        raise AcceptError(
            f"the decision would leave {name} as invalid YAML ({_first_line(exc)}); nothing "
            "was written, so apply it by hand"
        ) from exc
    if not isinstance(got, dict) or _bare(got) != _bare(expected):
        raise AcceptError(
            f"could not apply the decision to {name}'s text; nothing was written, so apply it "
            "by hand"
        )


def apply_text(text: str, record: Mapping[str, Any], extra: Mapping[str, list]) -> str:
    """The model text with `record` applied (accepted) and `extra` objects appended."""
    lines = _lines(text)
    doc = yaml.safe_load(text) or {}
    for e in record.get("edits") or []:
        i = P._find(doc, e["collection"], e["id"])
        if i is None:
            raise AcceptError(f"edit {e['id']}: no longer in {e['collection']}")
        obj = dict(doc[e["collection"]][i])
        obj.update(copy.deepcopy(e.get("set") or {}))
        for key in e.get("unset") or []:
            obj.pop(key, None)
        a, b, indent = _item(lines, e["collection"], e["id"])
        lines = [*lines[:a], *_dump_item(obj, indent), *lines[b:]]
    for r in record.get("removals") or []:
        a, b, indent = _item(lines, r["collection"], r["id"])
        lines = [*lines[:a], *lines[b:]]
        head, end = _block(lines, r["collection"]) or (0, 0)
        if not any(line.startswith(f"{indent}- ") for line in lines[head + 1 : end]):
            lines = [*lines[:head], *lines[end:]]  # the last one: drop the empty key
    additions: dict[str, list] = {}
    for coll, items in (record.get("objects") or {}).items():
        additions.setdefault(coll, []).extend(items)
    for coll, items in extra.items():
        additions.setdefault(coll, []).extend(items)
    for coll, items in additions.items():
        if items:
            lines = _append(lines, coll, items)
    return "\n".join(lines) + "\n"


def decide(
    model: Path,
    proposal_id: str,
    *,
    verdict: str,
    reviewer: str,
    justification: str,
    xwalk: Mapping[str, Any],
    today: date | None = None,
    declare_sponsor: str | None = None,
    check_branch: bool = True,
) -> dict[str, Any]:
    """Record the sponsor's decision on one pending proposal. Raises AcceptError, or
    ProposalError when the model with the proposal accepted would fail its checks."""
    if verdict not in VERDICTS:
        raise AcceptError(f"verdict must be one of {', '.join(VERDICTS)}")
    if not justification.strip():
        raise AcceptError("a decision needs a justification")
    if check_branch:
        branch = current_branch(model.parent)
        if branch in PROTECTED_BRANCHES:
            raise AcceptError(
                f"on branch {branch}: decide in a branch and open a pull request (PROC-0002)"
            )
    # From the first read to the last write, one proposal or decision at a time on the
    # folder (kriishnaa-18's review of d883408: two at once could both report success).
    with P.model_lock(model, AcceptError):
        return _decide(
            model,
            proposal_id,
            verdict=verdict,
            reviewer=reviewer,
            justification=justification,
            xwalk=xwalk,
            today=today,
            declare_sponsor=declare_sponsor,
        )


def _decide(
    model: Path,
    proposal_id: str,
    *,
    verdict: str,
    reviewer: str,
    justification: str,
    xwalk: Mapping[str, Any],
    today: date | None,
    declare_sponsor: str | None,
) -> dict[str, Any]:
    try:  # whichever files this decision writes (the review of #293's fixes)
        left = P.unfinished_decision(model)
        advice = P.what_to_do(model, *left) if left else None
    except OSError as exc:
        raise AcceptError(
            f"could not look beside {model.name}'s files for a decision that did not finish "
            f"({exc.strerror or exc}); nothing was changed"
        ) from exc
    if advice:
        raise AcceptError(f"{advice}, then decide again; nothing was changed")
    text = model.read_text(encoding="utf-8")
    try:
        doc = yaml.safe_load(text) or {}
    except (yaml.YAMLError, ValueError) as exc:  # ValueError: an impossible date, say
        raise AcceptError(f"{model.name} is not valid YAML: {_first_line(exc)}") from exc
    if not isinstance(doc, dict):
        raise AcceptError(f"{model.name}: not a model (its top level is not a mapping)")
    pending = P.load_proposals(model)
    record = next((p for p in pending if p.get("id") == proposal_id), None)
    if record is None:
        raise AcceptError(f"{proposal_id}: not a pending proposal for {model.name}")
    if verdict == "accepted":
        # The rules `tmodel propose` checked, again: an older engine may have written the
        # record, or a person changed it by hand (the review of kriishnaa-18's fixes).
        try:
            P.check_record(record, doc, model)
        except P.ProposalError as exc:
            detail = str(exc).removeprefix("proposal refused:").strip()
            raise AcceptError(
                f"{proposal_id} breaks a rule `tmodel propose` checks, so it cannot be "
                f"accepted:\n  {detail}\nReject it instead; nothing was changed"
            ) from exc

    parties = {p["id"]: p for p in doc.get("parties") or [] if isinstance(p, dict)}
    new_parties = []
    if reviewer not in parties and declare_sponsor:
        if not re.fullmatch(r"[A-Za-z0-9-]+", declare_sponsor):
            raise AcceptError("--declare-sponsor takes a GitHub handle")
        new_parties.append(
            {
                "id": reviewer,
                "name": f"@{declare_sponsor}",
                "description": "Project sponsor, added when deciding a proposal (DL-0046).",
                "party_kind": "person",
                "classifications": [SPONSOR_ROLE],
            }
        )
        parties[reviewer] = new_parties[0]
    who = parties.get(reviewer)
    if who is None:
        raise AcceptError(
            f"{reviewer}: not a Party in {model.name}; add the sponsor with --declare-sponsor"
        )
    if not _is_sponsor(who):
        raise AcceptError(
            f"{reviewer}: only the sponsor decides (a person Party with {SPONSOR_ROLE})"
        )

    on = (today or date.today()).isoformat()
    extra: dict[str, list] = {"parties": new_parties} if new_parties else {}
    reviews = []
    if verdict == "accepted":
        assertions = []
        for a in record.get("assertions") or []:
            assertions.append(dict(a, assertion_status="accepted"))
            reviews.append(
                {
                    "id": f"review:{_slug(a['id'].split(':', 1)[-1])}-{on}",
                    "name": f"Review: {a.get('name') or a['id']}",
                    "reviews": a["id"],
                    "reviewer": reviewer,
                    "review_status": "accepted",
                    "justification": justification,
                }
            )
        accepted = dict(record, assertions=[])
        extra = {**extra}
        if assertions:
            extra["assertions"] = assertions
        if reviews:
            extra["reviews"] = reviews
        new_text = apply_text(text, accepted, extra)
        expected = P.apply_record(copy.deepcopy(dict(doc)), accepted)
    else:
        new_text = apply_text(text, {}, extra) if extra else text
        expected = copy.deepcopy(dict(doc))
    for coll, items in extra.items():
        expected[coll] = list(expected.get(coll) or []) + copy.deepcopy(items)
    if new_text != text:
        # Either verdict: the text written must read back as the model the decision makes,
        # and that model must hold together, before the model, the proposals or the
        # decision log is written (kriishnaa-18's re-review of #293).
        _reads_back(new_text, expected, model.name)
        try:
            P.validate(expected, P.model_kind(model), xwalk)
            # And the app's checks: the schema of the model's family container, so the
            # app can still start a project from it (kriishnaa-18's review of d883408).
            # A rejection adds at most the sponsor's Party: the model is what fails.
            P.check_schema(
                expected, model, state=" as it would then be" if verdict == "accepted" else ""
            )
        except P.ProposalError as exc:
            if verdict == "accepted":
                try:  # is it the proposal, or the model as it is?
                    P.validate(doc, P.model_kind(model), xwalk)
                    P.check_schema(doc, model, state="")
                except P.ProposalError as before:
                    detail = str(before).split("would not hold together: ", 1)[-1]
                    detail = detail.removeprefix("proposal refused: ")
                    raise AcceptError(
                        f"{model.name} does not hold together as it is ({detail}), so no "
                        "proposal can be accepted into it; nothing was written. Fix the model "
                        "first."
                    ) from before
                raise
            # Only the sponsor's Party was added: the model itself is what fails.
            detail = str(exc).split("would not hold together: ", 1)[-1]
            detail = detail.removeprefix("proposal refused: ")
            raise AcceptError(
                f"{model.name} does not hold together ({detail}), so the sponsor's Party "
                "cannot be added to it; nothing was written. Fix the model first."
            ) from exc

    log_path = decided_path(model)
    log = P.read_yaml(log_path) if log_path.is_file() else None
    if log is None:  # no decision log yet, or an empty one
        log = {"schema": DECIDED_SCHEMA, "target": model.name, "decisions": []}
    if not isinstance(log, dict) or not isinstance(log.get("decisions") or [], list):
        raise AcceptError(f"{log_path.name}: not a {DECIDED_SCHEMA} file")
    entry = {
        "proposal": proposal_id,
        "verdict": verdict,
        "decided_by": reviewer,
        "decided_on": on,
        "justification": justification,
        "proposed_by": record.get("proposed_by"),
        "generated_by": record.get("generated_by"),
        "rationale": record.get("rationale"),
        "reviews": [r["id"] for r in reviews],
    }
    if verdict != "accepted":
        entry["proposal_record"] = record
    log["decisions"] = [*(log.get("decisions") or []), entry]

    remaining = [p for p in pending if p.get("id") != proposal_id]
    _write_all(
        [
            *([(model, new_text)] if new_text != text else []),
            (P.proposals_path(model), P.proposals_text(model, remaining)),
            (log_path, yaml.safe_dump(log, sort_keys=False, allow_unicode=True)),
        ]
    )
    return {"model_changed": new_text != text, **entry}


def _write_all(files: list[tuple[Path, str | None]]) -> None:
    """Write each (path, text), or remove the file where the text is None, so that a file
    that cannot be written leaves all of them as they were (kriishnaa-18's reviews of
    #293's fixes: the model was updated and the proposal dropped, and then the decision
    log failed, first while being written, then while taking its place).

    A target that is a link or a folder is refused first. Then, before any target
    changes, each text goes to a new file beside its target and each target there is kept
    under a second name beside it (`P.new_file_beside`, `_keep`). Then the texts take
    their targets' places, and if one cannot, or the command is interrupted, the targets
    already changed are put back as they were."""
    for path, _text in files:
        if path.is_symlink() or path.is_dir():
            kind = "a link" if path.is_symlink() else "a folder"
            raise AcceptError(f"{path.name} is {kind}, where a file goes; nothing was changed")
    staged: list[tuple[Path, Path | None, Path | None]] = []  # target, new text, old text
    made: list[Path] = []  # the working files made here
    doing = "write the files"
    try:
        for path, text in files:
            old = new = None
            if path.exists():
                doing = f"copy {path.name} aside"
                old = _keep(path, made)
            if text is not None:
                doing = f"write {path.name}"
                path.parent.mkdir(parents=True, exist_ok=True)
                new = P.new_file_beside(path, text, "accept-new")
                made.append(new)
            staged.append((path, new, old))
    except BaseException as exc:  # an interruption too, such as Ctrl-C
        _discard(made)
        if isinstance(exc, OSError):
            raise AcceptError(
                f"could not {doing} ({exc.strerror or exc}); nothing was changed"
            ) from exc
        raise
    try:
        for path, new, old in staged:
            if new is not None:
                doing = f"write {path.name}"
                os.replace(new, path)
            elif old is not None:
                doing = f"remove {path.name}"
                path.unlink()
    except BaseException as exc:
        # What changed is read from the folder, so an interruption just after a change
        # cannot hide it: a new file is gone once it has taken its place.
        changed = [
            (path, old)
            for path, new, old in staged
            if (new is not None and not os.path.lexists(new))
            or (new is None and old is not None and not os.path.lexists(path))
        ]
        stuck = _put_back(changed)
        _discard(made, keep={o for _p, o in stuck})
        what = (
            f"could not {doing} ({exc.strerror or exc})"
            if isinstance(exc, OSError)
            else f"interrupted while trying to {doing}"
        )
        if stuck:
            left = "; ".join(
                f"{p.name}, whose earlier text is in {o.name}"
                if o is not None
                else f"{p.name}, which was not there before"
                for p, o in stuck
            )
            raise AcceptError(f"{what}, and could not put back {left}") from exc
        if isinstance(exc, OSError):
            raise AcceptError(f"{what}; nothing was changed") from exc
        raise
    _discard(made)


def _keep(path: Path, made: list[Path]) -> Path:
    """A second name beside `path` for the file there now, `.<name>.accept-old-<random>`, so
    a failed decision can put it back as it was: a hard link, or on a volume without them
    a copy with its mode. The copy is written whole to the disk as
    `.<name>.accept-copy-<random>` and only then renamed, so a decision killed part way
    never leaves a cut-short copy under the name that says to put it back (the review of
    #293's fixes). Each is recorded in `made` before it exists."""
    copy = None
    for _ in range(16):
        old = path.with_name(f".{path.name}.accept-old-{secrets.token_hex(6)}")
        if copy is None:
            try:
                os.link(path, old)
            except FileExistsError:
                continue
            except OSError:  # a volume without hard links
                copy = P.new_file_beside(path, path.read_bytes(), "accept-copy")
                made.append(copy)
            else:
                made.append(old)
                return old
        if os.path.lexists(old):
            continue
        made.append(old)
        os.rename(copy, old)
        return old
    raise FileExistsError(errno.EEXIST, "no free name for a copy", str(path.parent))


def _put_back(changed: list[tuple[Path, Path | None]]) -> list[tuple[Path, Path | None]]:
    """Return each changed target to its earlier text, or remove it where there was none,
    the last changed first. Returns the targets that could not be returned."""
    stuck = []
    for path, old in reversed(changed):
        try:
            if old is not None:
                os.replace(old, path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            stuck.append((path, old))
    return stuck


def _discard(made: list[Path], keep: set[Path | None] | None = None) -> None:
    """Remove the working files made here, but those in `keep`. One that cannot be removed
    stays: by then the decision is done, or undone."""
    for working in made:
        if working not in (keep or set()):
            try:
                working.unlink(missing_ok=True)
            except OSError:
                pass
