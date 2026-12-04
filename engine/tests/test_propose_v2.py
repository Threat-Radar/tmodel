"""Hook v2 (DL-0046): proposals for threat models, SDL models and saved KG views,
the read-only GET /proposals route, and `tmodel accept`, the sponsor's decision."""

import ast
import copy
import errno
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
import threading
import urllib.request
from datetime import date
from pathlib import Path

import pytest
import yaml

from engine import accept as A
from engine import cli, core, import_sbom, model_workspace
from engine import propose as P
from engine.api import server

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / "spec" / "vectors"
THREAT = "mvp-01-software-doc-service.yaml"
SDL = "sdl-01-tmodel-desktop.yaml"
FIXTURES = Path(__file__).parent / "fixtures"
NO_FLOCK = importlib.util.find_spec("fcntl") is None  # Windows
PATCH = yaml.safe_load((FIXTURES / "threat-patch-example.yaml").read_text())
SDL_PATCH = yaml.safe_load((FIXTURES / "sdl-patch-example.yaml").read_text())
XWALK = yaml.safe_load((ROOT / "spec" / "MAP-0001.yaml").read_text())
TODAY = date(2026, 11, 7)


@pytest.fixture
def vectors(tmp_path, monkeypatch):
    """A copy of the approved model directory, so nothing in the repo is written, and of
    the object model its schema containers import, which the app's checks read
    (kriishnaa-18's review of d883408). `model_workspace`, imported above, reads the
    containers from the repo; a test's own engine process reads this copy."""
    d = tmp_path / "spec" / "vectors"
    shutil.copytree(VECTORS, d, ignore=shutil.ignore_patterns("proposals"))
    shutil.copytree(ROOT / "spec" / "schema", tmp_path / "spec" / "schema")
    shutil.copy(ROOT / "spec" / "MAP-0001.yaml", tmp_path / "spec" / "MAP-0001.yaml")
    monkeypatch.setattr(core, "APPROVED_VECTOR_DIRECTORY", d)
    monkeypatch.setattr(core, "CROSSWALK_FILE", tmp_path / "spec" / "MAP-0001.yaml")
    return d


def patch(**changes):
    p = copy.deepcopy(PATCH)
    p.update(changes)
    return p


def decide(vectors, name, pid, **kw):
    args = dict(
        verdict="accepted",
        reviewer="party:nymble",
        justification="Checked against the model.",
        xwalk=XWALK,
        today=TODAY,
        check_branch=False,
    )
    args.update(kw)
    return A.decide(vectors / name, pid, **args)


def test_every_threat_model_collection_can_be_proposed():
    """Drift guard: a new collection in an example model needs a decision here."""
    for path in VECTORS.glob("*-*.yaml"):
        if not path.name.startswith(P.MODEL_PREFIXES):
            continue
        doc = yaml.safe_load(path.read_text())
        allowed = set(P.addable(P.model_kind(path))) | {"reviews", "assertions"}
        if P.model_kind(path) == "sdl":
            continue  # SDL models also hold program context a patch does not touch
        lists = {k for k, v in doc.items() if isinstance(v, list)}
        assert lists <= allowed, (path.name, lists - allowed)


def test_threat_patch_is_proposed_only(vectors):
    before = (vectors / THREAT).read_bytes()
    out = core.propose(PATCH)
    assert (vectors / THREAT).read_bytes() == before
    rec = out["proposal"]
    assert rec["status"] == "proposed" and rec["edits"][0]["id"] == "component:render-worker"
    assert all(a["assertion_status"] == "proposed" for a in rec["assertions"])
    assert out["file"] == "spec/vectors/proposals/mvp-01-software-doc-service.proposals.yaml"


@pytest.mark.parametrize(
    "change, message",
    [
        (
            {"edit": [{"collection": "reviews", "id": "review:vuln-prop", "set": {"x": 1}}]},
            "reviews are written only by the sponsor",
        ),
        (
            {"remove": [{"collection": "reviews", "id": "review:vuln-prop"}]},
            "reviews are written only by the sponsor",
        ),
        (
            {
                "edit": [
                    {
                        "collection": "assertions",
                        "id": "assertion:vuln-propagation",
                        "set": {"assertion_status": "accepted"},
                    }
                ]
            },
            "records a decision",
        ),
        (
            {
                "edit": [
                    {
                        "collection": "components",
                        "id": "component:render-worker",
                        "set": {"id": "component:y"},
                    }
                ]
            },
            "an id cannot change",
        ),
        (
            {"edit": [{"collection": "components", "id": "component:nope", "set": {"name": "y"}}]},
            "not in the model's components",
        ),
        (
            {"remove": [{"collection": "components", "id": "component:libxml-parse"}]},
            "would not hold together",
        ),
        (
            {
                "add": {
                    "parties": PATCH["add"]["parties"],
                    "views": [
                        {
                            "id": "view:bad",
                            "name": "x",
                            "projection": "graph",
                            "focus_query": "product:nope -> attack_steps",
                        }
                    ],
                }
            },
            "would not hold together",
        ),
        (
            {
                "add": {
                    "views": [
                        {"id": "view:bad", "name": "x", "projection": "table", "focus_query": "x"}
                    ]
                }
            },
            "projection 'graph'",
        ),
        ({"add": {"sdl_practices": [{"id": "sdl-practice:x"}]}}, "not a collection"),
    ],
)
def test_refused_threat_patches_write_nothing(vectors, change, message):
    with pytest.raises(ValueError, match=message):
        core.propose(patch(**change))
    assert not (vectors / "proposals").exists()


def test_a_second_change_to_the_same_object_waits(vectors):
    core.propose(PATCH)
    again = patch(
        add={},
        assertions=[],
        proposed_by="party:example-agent",
        edit=[{"collection": "components", "id": "component:render-worker", "set": {"name": "x"}}],
    )
    with pytest.raises(ValueError, match="already has a pending change"):
        core.propose(again)


def test_sdl_edit_and_view_proposals(vectors):
    p = copy.deepcopy(SDL_PATCH)
    p["schema"] = P.PATCH_SCHEMA
    p["edit"] = [
        {
            "collection": "gates",
            "id": _first(vectors / SDL, "gates"),
            "set": {"description": "Proposed wording."},
        }
    ]
    p["add"]["views"] = [
        {
            "id": "view:sdl-practices",
            "name": "Practices",
            "projection": "graph",
            "focus_query": "security-program:tmodel-sdl -> sdl_practices",
        }
    ]
    rec = core.propose(p)["proposal"]
    assert rec["edits"][0]["collection"] == "gates"


def _first(path, coll):
    return yaml.safe_load(path.read_text())[coll][0]["id"]


def test_get_proposals_lists_pending_and_views(vectors):
    core.propose(PATCH)
    listing = core.pending_proposals()
    counts = {m["file"]: m["pending"] for m in listing["models"]}
    assert counts[THREAT] == 1 and counts[SDL] == 0
    out = core.pending_proposals({"file": THREAT})
    assert out["kind"] == "threat"
    (shown,) = out["proposals"]
    assert shown["state"] == "proposed" and shown["by"] == "AI agent"
    assert {
        "action": "edit",
        "collection": "components",
        "id": "component:render-worker",
        "fields": ["description"],
    } in shown["changes"]
    states = {v["id"]: v for v in out["views"]}
    assert states["view:papermill-attack-graph"]["state"] == "accepted"
    proposed = states["view:xxe-focus"]
    assert proposed["state"] == "proposed" and proposed["proposal"] == shown["id"]
    assert proposed["node_ids"][0] == "threat-instance:xxe-file-read"
    assert "attack-step:upload-crafted-doc" in proposed["node_ids"]


def test_proposals_route_is_get_only_and_names_no_path(vectors):
    core.propose(PATCH)
    httpd = server.make_server(port=0)
    import threading

    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_address[1]
        body = urllib.request.urlopen(
            f"http://127.0.0.1:{port}/proposals?file={THREAT}", timeout=5
        ).read()
        assert str(vectors) not in body.decode()
        assert json.loads(body)["views"]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/proposals", data=b"{}")
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=5)
        assert err.value.code in (404, 405, 501)
    finally:
        httpd.shutdown()
    assert not any("accept" in route for route in server.ROUTES)


def test_view_members_follow_the_example_queries():
    doc = yaml.safe_load((VECTORS / "mvp-03-hierarchical-system.yaml").read_text())
    members = P.view_members(doc, doc["views"][0]["focus_query"])
    assert "component:brake-ecu" in members and any(m.startswith("attack-path:") for m in members)
    doc18 = yaml.safe_load((VECTORS / "mvp-18-shared-vuln-vex-override.yaml").read_text())
    assert len(P.view_members(doc18, doc18["views"][0]["focus_query"])) > 1
    with pytest.raises(ValueError, match="not a collection or relationship"):
        P.view_members(doc, "product:connected-vehicle-system -> nonsense")


# ---- tmodel accept: the sponsor's decision ----


def test_an_imported_model_is_proposed_to_and_accepted_like_the_others(vectors):
    # #281: an imported starter model (im-*) is a proposal target, so a person reviews its
    # links as for a pv- model, and the Graph tab's saved views load for it.
    imported = "im-01-example.yaml"
    shutil.copy(vectors / THREAT, vectors / imported)
    pid = core.propose(patch(target=imported))["proposal"]["id"]
    listed = {m["file"]: (m["kind"], m["pending"]) for m in core.pending_proposals()["models"]}
    assert listed[imported] == ("threat", 1)
    (shown,) = core.pending_proposals({"file": imported})["proposals"]
    assert shown["id"] == pid
    out = decide(vectors, imported, pid, declare_sponsor="nymble")
    assert out["model_changed"] and out["verdict"] == "accepted"
    assert core.model_graph(imported)["nodes"]


# kriishnaa-18's re-review of 417b155: an imported model's lists in PyYAML's own layout


def _indentless(vectors, name="im-02-indentless.yaml"):
    """mvp-01 in PyYAML's default layout, each list's items at their key's indent (`- id:`
    at the start of the line), as a project's saved versions are written: valid YAML an
    im- model can hold, though `tmodel import-sbom` itself indents its lists."""
    doc = yaml.safe_load((vectors / THREAT).read_text())
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    assert "parties:\n- id: " in text and "\n  - id: " not in text
    (vectors / name).write_text(text, encoding="utf-8")
    return name


def _untouched(vectors, name, pid, before):
    """Nothing written: the model as it was, the proposal still pending, no decision log."""
    assert (vectors / name).read_bytes() == before
    assert [p["id"] for p in P.load_proposals(vectors / name)] == [pid]
    assert not A.decided_path(vectors / name).exists()


def test_accepting_on_an_imported_models_lists_keeps_it_valid(vectors):
    imported = _indentless(vectors)
    pid = core.propose(patch(target=imported))["proposal"]["id"]
    out = decide(vectors, imported, pid, declare_sponsor="nymble")
    assert out["model_changed"] and out["verdict"] == "accepted"
    text = (vectors / imported).read_text()
    doc = yaml.safe_load(text)
    assert "\n  - id: " not in text  # the file's own layout, kept
    ids = {o["id"] for c in doc.values() if isinstance(c, list) for o in c}
    assert {"mitigation:reject-doctype-uploads", "view:xxe-focus", "party:nymble"} <= ids
    worker = next(c for c in doc["components"] if c["id"] == "component:render-worker")
    assert "agent clarification" in worker["description"]
    (a,) = [x for x in doc["assertions"] if x["id"] == "assertion:doctype-reject-mitigates-xxe"]
    assert a["assertion_status"] == "accepted"
    assert core.model_graph(imported)["nodes"]


def test_rejecting_on_an_imported_models_lists_keeps_it_valid(vectors):
    # 417b155 wrote invalid YAML here, said it had succeeded and dropped the proposal.
    imported = _indentless(vectors)
    pid = core.propose(patch(target=imported))["proposal"]["id"]
    before = yaml.safe_load((vectors / imported).read_text())
    out = decide(
        vectors,
        imported,
        pid,
        verdict="rejected",
        justification="Not now.",
        declare_sponsor="nymble",
    )
    assert out["model_changed"] and out["verdict"] == "rejected"
    after = yaml.safe_load((vectors / imported).read_text())
    assert [p["id"] for p in after["parties"]] == [p["id"] for p in before["parties"]] + [
        "party:nymble"
    ]
    assert {k: v for k, v in after.items() if k != "parties"} == {
        k: v for k, v in before.items() if k != "parties"
    }
    assert not P.load_proposals(vectors / imported)
    assert core.model_graph(imported)["nodes"]


def test_a_removal_on_an_imported_models_lists_keeps_it_valid(vectors):
    imported = _indentless(vectors)
    p = patch(
        target=imported,
        add={"parties": PATCH["add"]["parties"]},
        edit=[],
        assertions=[],
        remove=[{"collection": "views", "id": "view:papermill-attack-graph"}],
    )
    pid = core.propose(p)["proposal"]["id"]
    decide(vectors, imported, pid, declare_sponsor="nymble")
    doc = yaml.safe_load((vectors / imported).read_text())
    assert "view:papermill-attack-graph" not in {v["id"] for v in doc.get("views") or []}
    assert "party:example-agent" in {p["id"] for p in doc["parties"]}


@pytest.mark.parametrize("verdict", ["accepted", "rejected"])
def test_a_rewrite_that_would_not_read_back_writes_nothing(vectors, verdict):
    # A layout the text edits cannot extend (the parties as an inline list): refused, with
    # nothing written, under either verdict.
    doc = yaml.safe_load((vectors / THREAT).read_text())
    parties = doc.pop("parties")
    name = "im-03-inline-parties.yaml"
    text = f"parties: {json.dumps(parties)}\n" + yaml.safe_dump(doc, sort_keys=False)
    (vectors / name).write_text(text, encoding="utf-8")
    pid = core.propose(patch(target=name))["proposal"]["id"]
    before = (vectors / name).read_bytes()
    with pytest.raises(A.AcceptError, match="nothing was written"):
        decide(
            vectors, name, pid, verdict=verdict, justification="Checked.", declare_sponsor="nymble"
        )
    _untouched(vectors, name, pid, before)


def test_a_model_that_is_not_valid_yaml_is_refused_cleanly(vectors):
    imported = _indentless(vectors)
    pid = core.propose(patch(target=imported))["proposal"]["id"]
    (vectors / imported).write_text("parties: [\n", encoding="utf-8")
    before = (vectors / imported).read_bytes()
    with pytest.raises(A.AcceptError, match="is not valid YAML"):
        decide(vectors, imported, pid, declare_sponsor="nymble")
    _untouched(vectors, imported, pid, before)


# The review of these fixes: the rest of `tmodel accept` and `tmodel propose`

CONFLICTED = "<<<<<<< ours\nschema: x\n=======\nschema: y\n>>>>>>> theirs\n"


def test_a_proposals_file_left_with_merge_markers_is_refused_cleanly(vectors):
    pid = core.propose(PATCH)["proposal"]["id"]
    P.proposals_path(vectors / THREAT).write_text(CONFLICTED, encoding="utf-8")
    before = (vectors / THREAT).read_bytes()
    with pytest.raises(P.ProposalError, match="is not valid YAML"):
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
    with pytest.raises(P.ProposalError, match="is not valid YAML"):
        core.propose(patch(add={"parties": PATCH["add"]["parties"]}, edit=[], assertions=[]))
    assert (vectors / THREAT).read_bytes() == before


@pytest.mark.parametrize("log", [CONFLICTED, ""], ids=["merge-markers", "empty"])
def test_a_decision_log_that_is_broken_or_empty(vectors, log):
    # Merge markers: refused, with nothing written. Empty: a new log, with this decision.
    pid = core.propose(PATCH)["proposal"]["id"]
    path = A.decided_path(vectors / THREAT)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(log, encoding="utf-8")
    before = (vectors / THREAT).read_bytes()
    if log:
        with pytest.raises(P.ProposalError, match="is not valid YAML"):
            decide(vectors, THREAT, pid, declare_sponsor="nymble")
        _untouched_but_log(vectors, THREAT, pid, before)
    else:
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
        assert [d["proposal"] for d in yaml.safe_load(path.read_text())["decisions"]] == [pid]


def _untouched_but_log(vectors, name, pid, before):
    assert (vectors / name).read_bytes() == before
    assert [p["id"] for p in P.load_proposals(vectors / name)] == [pid]


@pytest.mark.parametrize("bad", ["parties: [\n", "when: 2026-02-30\n"], ids=["yaml", "date"])
def test_a_model_that_cannot_be_read_is_refused_by_propose_too(vectors, bad):
    (vectors / "im-04-broken.yaml").write_text(bad, encoding="utf-8")
    with pytest.raises(P.ProposalError, match="im-04-broken.yaml is not valid YAML"):
        core.propose(patch(target="im-04-broken.yaml"))


def test_an_impossible_date_in_the_model_is_refused_with_its_name(vectors):
    imported = _indentless(vectors)
    pid = core.propose(patch(target=imported))["proposal"]["id"]
    (vectors / imported).write_text("parties: []\nwhen: 2026-02-30\n", encoding="utf-8")
    with pytest.raises(A.AcceptError, match=f"{imported} is not valid YAML"):
        decide(vectors, imported, pid, declare_sponsor="nymble")


def test_a_second_key_the_edits_would_add_is_refused(vectors):
    # A quoted `"views": []` is not found by the edits, which added a second views: that
    # PyYAML read as the only one, so it passed the read-back check.
    doc = yaml.safe_load((vectors / THREAT).read_text())
    doc.pop("views", None)
    name = "im-05-quoted-key.yaml"
    text = yaml.safe_dump(doc, sort_keys=False) + '"views": []\n'
    (vectors / name).write_text(text, encoding="utf-8")
    pid = core.propose(patch(target=name))["proposal"]["id"]
    before = (vectors / name).read_bytes()
    with pytest.raises(A.AcceptError, match=r"found the key 'views' twice\); nothing was written"):
        decide(vectors, name, pid, declare_sponsor="nymble")
    _untouched(vectors, name, pid, before)


def test_a_line_separator_inside_a_value_is_kept(vectors):
    # U+2028, as a project save writes it inside a quoted value: splitting the text there
    # broke the value apart, and 417b155 wrote "owns a" for "owns a".
    doc = yaml.safe_load((vectors / THREAT).read_text())
    doc["components"][0]["description"] = "owns a"
    name = "im-06-separator.yaml"
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    assert " " in text
    (vectors / name).write_text(text, encoding="utf-8")
    pid = core.propose(patch(target=name))["proposal"]["id"]
    decide(vectors, name, pid, verdict="rejected", justification="No.", declare_sponsor="nymble")
    after = yaml.safe_load((vectors / name).read_text())
    assert after["components"][0]["description"] == "owns a"
    assert "party:nymble" in {p["id"] for p in after["parties"]}


def test_an_id_that_only_starts_with_the_one_edited_is_not_taken_for_it(vectors):
    # `component:render-worker#2` came first, and the edit's line search took it for
    # `component:render-worker`, so the decision was refused.
    doc = yaml.safe_load((vectors / THREAT).read_text())
    twin = dict(next(c for c in doc["components"] if c["id"] == "component:render-worker"))
    doc["components"].insert(0, {**twin, "id": "component:render-worker#2"})
    name = "im-07-twin-ids.yaml"
    (vectors / name).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    pid = core.propose(patch(target=name))["proposal"]["id"]
    decide(vectors, name, pid, declare_sponsor="nymble")
    after = {c["id"]: c for c in yaml.safe_load((vectors / name).read_text())["components"]}
    assert "agent clarification" in after["component:render-worker"]["description"]
    assert after["component:render-worker#2"] == twin | {"id": "component:render-worker#2"}


def test_items_written_with_a_wider_indent_are_edited_too(vectors):
    # PyYAML with indent=4 writes `-   id:`, which the edits refused.
    doc = yaml.safe_load((vectors / THREAT).read_text())
    name = "im-08-wide.yaml"
    text = yaml.safe_dump(doc, sort_keys=False, indent=4)
    assert "\n-   id: " in text
    (vectors / name).write_text(text, encoding="utf-8")
    pid = core.propose(patch(target=name))["proposal"]["id"]
    decide(vectors, name, pid, declare_sponsor="nymble")
    worker = next(
        c
        for c in yaml.safe_load((vectors / name).read_text())["components"]
        if c["id"] == "component:render-worker"
    )
    assert "agent clarification" in worker["description"]


def test_an_empty_list_takes_the_files_own_layout(vectors):
    # `views:` with no items, in a file whose lists sit at their key's indent: the new items
    # are written as the file's other lists are, not as `  - `.
    doc = yaml.safe_load((vectors / THREAT).read_text())
    doc.pop("views")
    imported = "im-09-empty-views.yaml"
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True) + "views:\n"
    (vectors / imported).write_text(text, encoding="utf-8")
    pid = core.propose(
        patch(target=imported, edit=[], assertions=[], add={**PATCH["add"], "mitigations": []})
    )["proposal"]["id"]
    decide(vectors, imported, pid, declare_sponsor="nymble")
    after = (vectors / imported).read_text()
    assert "\nviews:\n- id: view:xxe-focus" in after and "\n  - id: " not in after


@pytest.mark.parametrize("damage", ["graph", "schema"])
def test_rejecting_on_a_model_that_does_not_hold_together_blames_the_model(vectors, damage):
    imported = _indentless(vectors)
    pid = core.propose(patch(target=imported))["proposal"]["id"]
    doc = yaml.safe_load((vectors / imported).read_text())
    if damage == "graph":
        doc["attack_paths"][0]["steps"] = ["attack-step:not-there"]
    else:  # a field no container has, so the app refuses it (kriishnaa-18's review of d883408)
        doc["components"][0]["colour"] = "red"
    (vectors / imported).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    before = (vectors / imported).read_bytes()
    with pytest.raises(A.AcceptError, match=f"{imported} does not hold together") as exc:
        decide(
            vectors,
            imported,
            pid,
            verdict="rejected",
            justification="No.",
            declare_sponsor="nymble",
        )
    assert "proposal refused" not in str(exc.value)
    assert "as it would then be" not in str(exc.value)  # it is so already
    _untouched(vectors, imported, pid, before)


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root ignores modes")
def test_a_file_that_cannot_be_written_leaves_everything_as_it_was(vectors):
    # The decision log's folder read-only: 417b155 updated the model and dropped the
    # proposal, then failed on the log.
    pid = core.propose(PATCH)["proposal"]["id"]
    folder = A.decided_path(vectors / THREAT).parent
    folder.mkdir(parents=True, exist_ok=True)
    before = (vectors / THREAT).read_bytes()
    proposals = P.proposals_path(vectors / THREAT).read_bytes()
    folder.chmod(0o500)
    try:
        with pytest.raises(A.AcceptError, match="nothing was changed"):
            decide(vectors, THREAT, pid, declare_sponsor="nymble")
    finally:
        folder.chmod(0o755)
    assert (vectors / THREAT).read_bytes() == before
    assert P.proposals_path(vectors / THREAT).read_bytes() == proposals
    assert not A.decided_path(vectors / THREAT).exists()
    assert not list(folder.glob(".*accept-tmp"))


OTHER = patch(
    add={
        "mitigations": [
            {
                "id": "mitigation:log-parser-errors",
                "name": "Log XML parser errors",
                "description": "Keep the parser's errors for review.",
                "mitigation_status": "planned",
            }
        ]
    },
    edit=[],
    assertions=[],
    proposed_by="party:sec-reviewer",  # a Party the model has, so either can go first
    rationale="A separate change: log the parser's errors.",
)


def _extra(n):
    """A small patch of its own: one more planned mitigation."""
    item = {
        "id": f"mitigation:extra-{n}",
        "name": f"Extra mitigation {n}",
        "description": "A separate change.",
        "mitigation_status": "planned",
    }
    return patch(
        add={"mitigations": [item]},
        edit=[],
        assertions=[],
        proposed_by="party:sec-reviewer",
        rationale=f"Extra change {n}.",
    )


class _Interrupted(BaseException):
    """Stands in for Ctrl-C (KeyboardInterrupt), which would stop pytest itself if a
    regression let it out; the code under test treats both alike."""


def _working_files(vectors):
    """The temporary files and copies `tmodel accept` makes beside the files it writes."""
    return sorted(p.name for d in (vectors, vectors / "proposals") for p in d.glob(".*.accept-*"))


def _files(model):
    """The three files a decision writes, as bytes, or None for one that is not there."""
    paths = (model, P.proposals_path(model), A.decided_path(model))
    return {p.name: p.read_bytes() if p.is_file() else None for p in paths}


def _refusing(*refused):
    """os.replace, but refusing to move a file onto a target: (part of the moved file's
    name, target) pairs; an empty part refuses any file."""
    real = os.replace

    def replace(src, dst, *args, **kwargs):
        for part, target in refused:
            if Path(dst) == target and part in Path(src).name:
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(dst))
        return real(src, dst, *args, **kwargs)

    return replace


@pytest.mark.parametrize("verdict", ["accepted", "rejected"])
@pytest.mark.parametrize("before", ["one proposal", "two proposals", "a decision logged"])
def test_a_decision_log_that_cannot_take_its_place_puts_everything_back(
    vectors, monkeypatch, verdict, before
):
    # kriishnaa-18's review of 4d2a3b7: the model and the proposals were in place when the
    # decision log could not take its place, so the model stayed changed and the proposal
    # gone, though the command said it had failed.
    model = vectors / THREAT
    if before == "a decision logged":  # the log is rewritten, the model only when accepted
        decide(vectors, THREAT, core.propose(OTHER)["proposal"]["id"], declare_sponsor="nymble")
    pid = core.propose(PATCH)["proposal"]["id"]
    if before == "two proposals":  # the proposals file is rewritten, not removed
        core.propose(OTHER)
    was = _files(model)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", _refusing(("", A.decided_path(model))))
        with pytest.raises(A.AcceptError, match=r"\.decided\.yaml \(Permission denied\); nothing"):
            decide(vectors, THREAT, pid, verdict=verdict, declare_sponsor="nymble")
    assert _files(model) == was
    assert _working_files(vectors) == []
    # Nothing is left in the way: the same decision then goes through.
    out = decide(vectors, THREAT, pid, verdict=verdict, declare_sponsor="nymble")
    assert out["verdict"] == verdict
    assert pid not in [p["id"] for p in P.load_proposals(model)]
    assert _working_files(vectors) == []


@pytest.mark.parametrize("pending", [1, 2])
def test_a_proposals_file_that_cannot_change_puts_everything_back(vectors, monkeypatch, pending):
    # The file between the two: with one proposal pending it is removed, with two rewritten.
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    if pending == 2:
        core.propose(OTHER)
    target = P.proposals_path(model)
    was = _files(model)
    real_unlink = Path.unlink

    def unlink(self, *args, **kwargs):
        if self == target:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(self))
        return real_unlink(self, *args, **kwargs)

    doing = "remove" if pending == 1 else "write"
    with monkeypatch.context() as m:
        m.setattr(os, "replace", _refusing(("", target)))
        m.setattr(Path, "unlink", unlink)
        with pytest.raises(A.AcceptError, match=re.escape(f"could not {doing} {target.name} (")):
            decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert _files(model) == was
    assert _working_files(vectors) == []


@pytest.mark.parametrize("verdict", ["accepted", "rejected"])
def test_a_folder_where_the_decision_log_goes_is_refused_before_anything_changes(
    vectors, monkeypatch, verdict
):
    # The same failure without a stand-in: on 4d2a3b7 the model and the proposals were
    # written, and then the log could not replace the folder.
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    log = A.decided_path(model)
    log.mkdir()
    was = _files(model)
    moved = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda *a, **k: moved.append(a) or real(*a, **k))
    message = f"{log.name} is a folder, where a file goes; nothing was changed"
    with pytest.raises(A.AcceptError, match=re.escape(message)):
        decide(vectors, THREAT, pid, verdict=verdict, declare_sponsor="nymble")
    assert moved == []  # refused before any file took a target's place
    assert _files(model) == was
    assert log.is_dir() and not any(log.iterdir())
    assert _working_files(vectors) == []


@pytest.mark.parametrize("which", ["proposals file", "decision log"])
def test_a_link_where_a_file_goes_is_refused_and_left_alone(vectors, tmp_path, which):
    # A link there was replaced by a file (the review of #293's fixes); 4d2a3b7 removed
    # a linked proposals file's link and wrote a new one.
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    if which == "decision log":
        decide(vectors, THREAT, core.propose(OTHER)["proposal"]["id"], declare_sponsor="nymble")
    target = P.proposals_path(model) if which == "proposals file" else A.decided_path(model)
    elsewhere = tmp_path / "elsewhere.yaml"
    elsewhere.write_bytes(target.read_bytes())
    target.unlink()
    target.symlink_to(elsewhere)
    was, held = _files(model), elsewhere.read_bytes()
    message = f"{target.name} is a link, where a file goes; nothing was changed"
    with pytest.raises(A.AcceptError, match=re.escape(message)):
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert target.is_symlink() and elsewhere.read_bytes() == held
    assert _files(model) == was
    assert _working_files(vectors) == []


def test_a_link_left_at_a_working_files_name_is_not_written_through(vectors, tmp_path):
    # 4d2a3b7 wrote to `.<model>.accept-tmp` through whatever was there, as a link a branch
    # can carry, and then moved that link into the model's place.
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    victim = tmp_path / "victim.txt"
    victim.write_text("not the model\n")
    planted = vectors / f".{THREAT}.accept-tmp"
    planted.symlink_to(victim)
    was = _files(model)
    message = (
        f"{planted.name} is beside {THREAT}, where a decision keeps its working files, but is "
        "not one: move it away, then decide again; nothing was changed"
    )
    with pytest.raises(A.AcceptError, match=re.escape(message)):
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert victim.read_text() == "not the model\n" and planted.is_symlink()
    assert not model.is_symlink() and _files(model) == was


@pytest.mark.parametrize("stopped_by", ["an error", "an interruption"])
def test_a_file_that_cannot_be_put_back_is_named_and_its_copy_kept(
    vectors, monkeypatch, stopped_by
):
    model = vectors / THREAT
    log = A.decided_path(model)
    pid = core.propose(PATCH)["proposal"]["id"]
    other = core.propose(OTHER)["proposal"]["id"]
    was = _files(model)
    real = os.replace

    def replace(src, dst, *args, **kwargs):
        if Path(dst) == log and stopped_by == "an interruption":
            raise _Interrupted
        if Path(dst) == log or (Path(dst) == model and ".accept-old-" in Path(src).name):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(dst))
        return real(src, dst, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(os, "replace", replace)
        with pytest.raises(A.AcceptError) as exc:
            decide(vectors, THREAT, pid, declare_sponsor="nymble")
    (kept,) = _working_files(vectors)
    assert re.fullmatch(rf"\.{re.escape(THREAT)}\.accept-old-[0-9a-f]{{12}}", kept)
    message = str(exc.value)
    start = {
        "an error": f"could not write {log.name} (Permission denied)",
        "an interruption": f"interrupted while trying to write {log.name}",
    }[stopped_by]
    assert message == f"{start}, and could not put back {THREAT}, whose earlier text is in {kept}"
    assert (vectors / kept).read_bytes() == was[THREAT]
    now = _files(model)
    assert now[THREAT] != was[THREAT]  # left as the decision wrote it, and said so
    assert {k: v for k, v in now.items() if k != THREAT} == {
        k: v for k, v in was.items() if k != THREAT
    }
    # The copy holds the only earlier text, so nothing goes ahead while it is there: not
    # a decision on another proposal, not one that leaves the model alone (the review of
    # #293's fixes: rejecting the same proposal went through), and not a new proposal.
    advice = (
        f"{kept} is beside {THREAT}, left by a decision that did not finish: {THREAT}'s text "
        f"from before that decision. If {log.name} records the decision, delete the copy; if "
        f"not, rename the copy to {THREAT}, replacing that file"
    )
    for proposal, verdict in ((other, "accepted"), (pid, "rejected")):
        with pytest.raises(A.AcceptError) as exc:
            decide(vectors, THREAT, proposal, verdict=verdict, declare_sponsor="nymble")
        assert str(exc.value) == f"{advice}, then decide again; nothing was changed"
    with pytest.raises(P.ProposalError) as exc:
        core.propose(_extra(1))
    assert str(exc.value) == (  # whoever proposes leaves the model's files to the sponsor
        f"a `tmodel accept` on {THREAT} did not finish and left {kept} beside {THREAT}: the "
        "sponsor deals with it first, as `tmodel accept` explains, then propose again; "
        "nothing was written"
    )
    assert _files(model) == now and _working_files(vectors) == [kept]
    # Done as it says (the log does not record the decision), everything is as it was,
    # and the same decision then goes through.
    os.replace(vectors / kept, model)
    assert _files(model) == was and _working_files(vectors) == []
    assert decide(vectors, THREAT, pid, declare_sponsor="nymble")["verdict"] == "accepted"
    assert _working_files(vectors) == []


@pytest.mark.parametrize(
    "held",
    ["text that never took its place", "an unfinished copy", "the same text", "earlier text"],
)
def test_each_file_a_decision_left_is_named_with_what_to_do(vectors, held):
    model = vectors / THREAT
    log = A.decided_path(model)
    decide(vectors, THREAT, core.propose(OTHER)["proposal"]["id"], declare_sponsor="nymble")
    pid = core.propose(PATCH)["proposal"]["id"]
    props = P.proposals_path(model)
    if held == "text that never took its place":
        left = props.with_name(f".{props.name}.accept-new-0123456789ab")
        left.write_text("proposals: []\n")
        what = f"text that never took {props.name}'s place. Delete it"
        beside = props
    elif held == "an unfinished copy":
        left = vectors / f".{THREAT}.accept-copy-0123456789ab"
        left.write_bytes(model.read_bytes()[:100])
        what = f"an unfinished copy of {THREAT}, made before any file changed. Delete it"
        beside = model
    elif held == "the same text":
        left = vectors / f".{THREAT}.accept-old-0123456789ab"
        os.link(model, left)
        what = f"a copy of {THREAT} with the same text. Delete it"
        beside = model
    else:
        left = log.with_name(f".{log.name}.accept-old-0123456789ab")
        left.write_bytes(log.read_bytes().split(b"\n- proposal:")[0] + b"\n")
        what = (
            f"{log.name}'s text from before that decision. If {log.name} records the "
            f"decision, delete the copy; if not, rename the copy to {log.name}, replacing "
            "that file"
        )
        beside = log
    advice = f"{left.name} is beside {beside.name}, left by a decision that did not finish: {what}"
    was = _files(model)
    with pytest.raises(A.AcceptError) as exc:
        decide(vectors, THREAT, pid, verdict="rejected", declare_sponsor="nymble")
    assert str(exc.value) == f"{advice}, then decide again; nothing was changed"
    with pytest.raises(P.ProposalError) as exc:
        core.propose(_extra(1))
    assert str(exc.value) == (
        f"a `tmodel accept` on {THREAT} did not finish and left {left.name} beside "
        f"{beside.name}: the sponsor deals with it first, as `tmodel accept` explains, then "
        "propose again; nothing was written"
    )
    assert _files(model) == was and left.exists()


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="a file its owner cannot read"
)
def test_a_left_copy_that_cannot_be_read_is_a_plain_refusal(vectors):
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    left = vectors / f".{THREAT}.accept-old-0123456789ab"
    left.write_bytes(model.read_bytes())
    left.chmod(0)
    try:
        message = (
            f"could not look beside {THREAT}'s files for a decision that did not finish "
            "(Permission denied); nothing was changed"
        )
        with pytest.raises(A.AcceptError, match=re.escape(message)):
            decide(vectors, THREAT, pid, declare_sponsor="nymble")
    finally:
        left.chmod(0o600)


@pytest.mark.parametrize(
    "when", ["while the new files are written", "before the log moves", "just after a move"]
)
def test_an_interrupted_decision_puts_everything_back(vectors, monkeypatch, when):
    # The review of #293's fixes: only an OSError put the files back, so Ctrl-C left the
    # working files, or the files out of step.
    model = vectors / THREAT
    log = A.decided_path(model)
    pid = core.propose(PATCH)["proposal"]["id"]
    core.propose(OTHER)
    was = _files(model)
    real_new, real_replace = P.new_file_beside, os.replace

    def new_file_beside(path, text, kind):
        if path == log:
            raise _Interrupted
        return real_new(path, text, kind)

    def replace(src, dst, *args, **kwargs):
        moving = "accept-new" in Path(src).name  # the decision's move, not a put-back
        if moving and when == "before the log moves" and Path(dst) == log:
            raise _Interrupted
        real_replace(src, dst, *args, **kwargs)
        if moving and when == "just after a move" and Path(dst) == P.proposals_path(model):
            raise _Interrupted  # after the file took its place, before it is noted

    with monkeypatch.context() as m:
        if when == "while the new files are written":
            m.setattr(P, "new_file_beside", new_file_beside)
        else:
            m.setattr(os, "replace", replace)
        with pytest.raises(_Interrupted):
            decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert _files(model) == was
    assert _working_files(vectors) == []
    assert decide(vectors, THREAT, pid, declare_sponsor="nymble")["verdict"] == "accepted"


def test_a_new_files_text_is_never_more_open_than_the_file_it_replaces(vectors, monkeypatch):
    # The review of #293's fixes: the new file took its mode only after its text was
    # written, so a private model's new text was readable by all for a moment.
    model = vectors / THREAT
    decide(vectors, THREAT, core.propose(OTHER)["proposal"]["id"], declare_sponsor="nymble")
    pid = core.propose(PATCH)["proposal"]["id"]
    core.propose(_extra(1))  # so the proposals file is rewritten, not removed
    for path in (model, P.proposals_path(model), A.decided_path(model)):
        path.chmod(0o600)
    modes = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: modes.append(os.fstat(fd).st_mode) or real(fd))
    umask = os.umask(0o022)
    try:
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
        core.propose(_extra(2))
    finally:
        os.umask(umask)
    assert len(modes) == 4  # the model, the proposals file and the log, then the proposals
    assert {stat.S_IMODE(mode) for mode in modes} == {0o600}


@pytest.mark.skipif(sys.platform == "win32", reason="os._exit stands in for a POSIX kill")
@pytest.mark.parametrize("links", ["hard links", "no hard links"])
def test_a_decision_killed_as_its_copies_are_made_is_undone_as_the_refusals_say(
    vectors, tmp_path, links
):
    # The third check of #293's fixes: without hard links, a decision killed just after it
    # made the model's copy left that copy empty, under the name whose advice is to put it
    # back, so following the advice emptied the model.
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    was = _files(model)
    script = tmp_path / "killed.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import errno, os, sys
            from datetime import date
            from pathlib import Path
            sys.path.insert(0, {str(ROOT / "engine")!r})
            import yaml
            from engine import accept as A, core
            core.APPROVED_VECTOR_DIRECTORY = Path({str(vectors)!r})
            core.CROSSWALK_FILE = Path({str(vectors.parent / "MAP-0001.yaml")!r})
            xwalk = yaml.safe_load(core.CROSSWALK_FILE.read_text())
            if {links == "no hard links"!r}:
                def no_links(*args, **kwargs):
                    raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))
                os.link = no_links
            real_open = os.open
            def killing_open(path, *args, **kwargs):
                descriptor = real_open(path, *args, **kwargs)
                if ".accept-" in os.fspath(path):
                    os._exit(77)  # killed just after the first working file is made
                return descriptor
            os.open = killing_open
            A.decide(
                Path({str(model)!r}), {pid!r}, verdict="accepted", reviewer="party:nymble",
                justification="Checked.", xwalk=xwalk, today=date(2026, 11, 7),
                check_branch=False, declare_sponsor="nymble",
            )
            """
        ),
        encoding="utf-8",
    )
    run = subprocess.run([sys.executable, "-B", str(script)], capture_output=True, timeout=120)
    assert run.returncode == 77, run.stderr
    assert _working_files(vectors)  # it was killed part way
    for _ in range(10):  # each refusal's advice, one at a time
        left = P.unfinished_decision(model)
        if left is None:
            break
        advice = P.what_to_do(model, *left)
        assert advice.endswith("Delete it"), advice  # nothing changed yet: never put back
        left[1].unlink()
    assert _files(model) == was and _working_files(vectors) == []
    assert decide(vectors, THREAT, pid, declare_sponsor="nymble")["verdict"] == "accepted"


def _no_hard_links(*args, **kwargs):
    raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))


def test_without_hard_links_a_copy_puts_a_file_back_with_its_mode(vectors, monkeypatch):
    # On a volume without hard links, each file is kept as a copy instead.
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    model.chmod(0o640)  # not the copy's own 0o600 while it is written
    was = _files(model)
    monkeypatch.setattr(os, "link", _no_hard_links)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", _refusing(("", A.decided_path(model))))
        with pytest.raises(A.AcceptError, match="; nothing was changed$"):
            decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert _files(model) == was
    assert stat.S_IMODE(model.stat().st_mode) == 0o640
    assert _working_files(vectors) == []
    decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert stat.S_IMODE(model.stat().st_mode) == 0o640
    assert _working_files(vectors) == []


def test_without_hard_links_a_copy_that_fails_part_way_is_removed(vectors, monkeypatch):
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    was = _files(model)
    real = os.fsync
    calls = []

    def fsync(fd):  # the disk fills while the model's copy is written
        calls.append(fd)
        if len(calls) == 1:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real(fd)

    monkeypatch.setattr(os, "link", _no_hard_links)
    monkeypatch.setattr(os, "fsync", fsync)
    message = f"could not copy {THREAT} aside (No space left on device); nothing was changed"
    with pytest.raises(A.AcceptError, match=re.escape(message)):
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert _files(model) == was
    assert _working_files(vectors) == []


def test_propose_refuses_a_linked_proposals_file_and_leaves_it_alone(vectors, tmp_path):
    core.propose(PATCH)
    path = P.proposals_path(vectors / THREAT)
    elsewhere = tmp_path / "elsewhere.yaml"
    elsewhere.write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to(elsewhere)
    held = elsewhere.read_bytes()
    message = f"{path.name} is a link, where a file goes; nothing was written"
    with pytest.raises(P.ProposalError, match=re.escape(message)):
        core.propose(OTHER)
    assert path.is_symlink() and elsewhere.read_bytes() == held


def test_propose_removes_its_new_file_when_it_cannot_take_its_place(vectors, monkeypatch):
    core.propose(PATCH)
    path = P.proposals_path(vectors / THREAT)
    before = path.read_bytes()
    monkeypatch.setattr(os, "replace", _refusing(("", path)))
    message = (
        f"could not write {path.name} (Permission denied); the pending proposals are as they were"
    )
    with pytest.raises(P.ProposalError, match=re.escape(message)):
        core.propose(OTHER)
    assert path.read_bytes() == before
    assert not list(path.parent.glob(".*propose-new-*"))


def test_a_decision_keeps_each_files_mode(vectors):
    # 4d2a3b7's new files took the umask's mode: a private model became readable to all.
    model = vectors / THREAT
    pid = core.propose(PATCH)["proposal"]["id"]
    core.propose(OTHER)  # so the proposals file is rewritten, not removed
    model.chmod(0o600)
    P.proposals_path(model).chmod(0o640)
    decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert stat.S_IMODE(model.stat().st_mode) == 0o600
    assert stat.S_IMODE(P.proposals_path(model).stat().st_mode) == 0o640
    umask = os.umask(0)
    os.umask(umask)
    assert stat.S_IMODE(A.decided_path(model).stat().st_mode) == 0o666 & ~umask  # a new file


def test_propose_keeps_the_proposals_files_mode(vectors):
    core.propose(PATCH)
    path = P.proposals_path(vectors / THREAT)
    path.chmod(0o640)
    core.propose(OTHER)
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert len(P.load_proposals(vectors / THREAT)) == 2


@pytest.mark.skipif(sys.platform == "win32", reason="a file size limit is POSIX")
def test_a_proposals_file_that_cannot_be_written_whole_stays_as_it_was(vectors, tmp_path):
    # The review of #293's fixes: `tmodel propose` emptied the proposals file and then
    # wrote it in place, so a write that stopped part way (a file size limit here, as a
    # full disk stops one) left the pending proposals cut short and unreadable.
    pid = core.propose(PATCH)["proposal"]["id"]
    path = P.proposals_path(vectors / THREAT)
    before = path.read_bytes()
    other = tmp_path / "other.json"
    other.write_text(json.dumps(OTHER), encoding="utf-8")
    script = tmp_path / "capped.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import json, resource, signal, sys
            from pathlib import Path
            sys.path.insert(0, {str(ROOT / "engine")!r})
            from engine import core
            core.APPROVED_VECTOR_DIRECTORY = Path({str(vectors)!r})
            core.CROSSWALK_FILE = Path({str(vectors.parent / "MAP-0001.yaml")!r})
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, ({len(before)}, resource.RLIM_INFINITY))
            try:
                core.propose(json.loads(Path({str(other)!r}).read_text()))
            except ValueError as exc:
                print("refused:", exc)
            else:
                print("proposed")
            """
        ),
        encoding="utf-8",
    )
    run = subprocess.run(
        [sys.executable, "-B", str(script)], capture_output=True, text=True, timeout=120
    )
    assert run.stdout.startswith(f"refused: could not write {path.name} ("), run.stdout + run.stderr
    assert path.read_bytes() == before
    assert [p["id"] for p in P.load_proposals(vectors / THREAT)] == [pid]
    assert not list(path.parent.glob(".*propose-new-*"))


def test_accept_applies_keeps_comments_and_writes_reviews(vectors):
    pid = core.propose(PATCH)["proposal"]["id"]
    text = (vectors / THREAT).read_text()
    comments = [line for line in text.splitlines() if line.lstrip().startswith("#")]
    out = decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert out["model_changed"] and out["verdict"] == "accepted"
    new = (vectors / THREAT).read_text()
    assert [line for line in new.splitlines() if line.lstrip().startswith("#")] == comments
    doc = yaml.safe_load(new)
    ids = {o["id"] for c in doc.values() if isinstance(c, list) for o in c}
    assert {"mitigation:reject-doctype-uploads", "view:xxe-focus", "party:nymble"} <= ids
    (a,) = [x for x in doc["assertions"] if x["id"] == "assertion:doctype-reject-mitigates-xxe"]
    assert a["assertion_status"] == "accepted"
    (r,) = [x for x in doc["reviews"] if x["reviews"] == a["id"]]
    assert r["reviewer"] == "party:nymble" and r["review_status"] == "accepted"
    worker = next(c for c in doc["components"] if c["id"] == "component:render-worker")
    assert "agent clarification" in worker["description"]
    assert not P.proposals_path(vectors / THREAT).exists()
    log = yaml.safe_load(A.decided_path(vectors / THREAT).read_text())
    assert log["decisions"][0]["decided_by"] == "party:nymble"
    # The accepted model still loads as the app loads it.
    assert core.model_graph(THREAT)["nodes"]


def test_accept_removal(vectors):
    p = patch(
        add={"parties": PATCH["add"]["parties"]},
        edit=[],
        assertions=[],
        remove=[{"collection": "views", "id": "view:papermill-attack-graph"}],
    )
    pid = core.propose(p)["proposal"]["id"]
    assert core.pending_proposals({"file": THREAT})["views"][0]["state"] == "proposed_removal"
    decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert "views" not in yaml.safe_load((vectors / THREAT).read_text()) or not yaml.safe_load(
        (vectors / THREAT).read_text()
    ).get("views")


def test_reject_leaves_the_model_alone(vectors):
    pid = core.propose(PATCH)["proposal"]["id"]
    before = (vectors / THREAT).read_bytes()
    out = decide(
        vectors,
        THREAT,
        pid,
        verdict="rejected",
        justification="Not this release.",
        declare_sponsor="nymble",
    )
    assert not out["model_changed"] or b"party:nymble" in (vectors / THREAT).read_bytes()
    doc = yaml.safe_load((vectors / THREAT).read_text())
    assert "mitigation:reject-doctype-uploads" not in {m["id"] for m in doc["mitigations"]}
    assert before.count(b"\n") <= (vectors / THREAT).read_bytes().count(b"\n")
    assert (
        yaml.safe_load(A.decided_path(vectors / THREAT).read_text())["decisions"][0][
            "proposal_record"
        ]["id"]
        == pid
    )


def test_only_the_sponsor_decides(vectors):
    pid = core.propose(PATCH)["proposal"]["id"]
    with pytest.raises(ValueError, match="only the sponsor decides"):
        decide(vectors, THREAT, pid, reviewer="party:sec-reviewer")
    with pytest.raises(ValueError, match="not a Party"):
        decide(vectors, THREAT, pid, reviewer="party:nymble")
    with pytest.raises(ValueError, match="justification"):
        decide(vectors, THREAT, pid, justification=" ", declare_sponsor="nymble")
    with pytest.raises(ValueError, match="not a pending proposal"):
        decide(vectors, THREAT, "proposal:nope", declare_sponsor="nymble")
    assert P.load_proposals(vectors / THREAT)


def test_sdl_accept_uses_the_sponsor_in_the_model(vectors):
    pid = core.propose(SDL_PATCH)["proposal"]["id"]
    with pytest.raises(ValueError, match="only the sponsor decides"):
        decide(vectors, SDL, pid, reviewer="party:phaskell")
    decide(vectors, SDL, pid)
    view = core.sdl({"file": SDL})
    ids = {it["id"] for ph in view["phases"] for it in ph["items"]}
    assert "sdl-practice:secrets-management" in ids
    assert view["proposals"] == []


def test_accept_refuses_main(vectors, tmp_path):
    pid = core.propose(PATCH)["proposal"]["id"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(vectors)], check=True)
    with pytest.raises(ValueError, match="on branch main"):
        decide(vectors, THREAT, pid, check_branch=True, declare_sponsor="nymble")


def test_cli_proposals_and_accept(vectors, tmp_path, capsys):
    f = tmp_path / "patch.yaml"
    f.write_text(yaml.safe_dump(PATCH))
    assert cli.main(["propose", str(f), "--json"]) == 0
    pid = json.loads(capsys.readouterr().out)["proposal"]["id"]
    assert cli.main(["proposals", THREAT, "--in-process"]) == 0
    assert "view view:xxe-focus  [proposed]" in capsys.readouterr().out
    args = [
        "accept",
        pid,
        "--model",
        THREAT,
        "--reviewer",
        "party:nymble",
        "--justification",
        "ok",
        "--declare-sponsor",
        "nymble",
    ]
    rc = cli.main(args)
    out = capsys.readouterr()
    if A.current_branch(vectors) in A.PROTECTED_BRANCHES:
        assert rc == 1 and "on branch" in out.err
    else:
        assert rc == 0 and "accepted by party:nymble" in out.out


# kriishnaa-18's review of d883408: one proposal or decision at a time on a folder, the
# app's checks before anything is written, what a reviewed assertion claims, and models
# as `tmodel import-sbom` makes them


def _at_once(monkeypatch, first, second):
    """Run `first` and `second` at once, `first` held in the checks it makes after reading
    the files, until `second` has had a second to run. Returns what each returned (or
    raised) and whether `second` was still waiting for `first` then."""
    held, go_on = threading.Event(), threading.Event()
    checks = P.validate

    def held_first(*args, **kwargs):
        if threading.current_thread().name == "first":
            held.set()
            assert go_on.wait(30)
        return checks(*args, **kwargs)

    monkeypatch.setattr(P, "validate", held_first)
    results = {}

    def run(name, call):
        try:
            results[name] = call()
        except Exception as exc:  # the test shows it
            results[name] = exc

    threads = [
        threading.Thread(target=run, args=(name, call), name=name)
        for name, call in (("first", first), ("second", second))
    ]
    threads[0].start()
    assert held.wait(30)
    threads[1].start()
    threads[1].join(1)
    waited = threads[1].is_alive()
    go_on.set()
    for thread in threads:
        thread.join(30)
    return results, waited


@pytest.mark.skipif(NO_FLOCK, reason="no flock: on Windows, run one at a time")
def test_two_proposals_at_once_are_both_kept(vectors, monkeypatch):
    results, waited = _at_once(
        monkeypatch, lambda: core.propose(PATCH), lambda: core.propose(OTHER)
    )
    assert all(isinstance(result, dict) for result in results.values()), results
    made = [results[name]["proposal"]["id"] for name in ("first", "second")]
    assert [p["id"] for p in P.load_proposals(vectors / THREAT)] == made
    assert waited


@pytest.mark.skipif(NO_FLOCK, reason="no flock: on Windows, run one at a time")
def test_two_decisions_at_once_are_both_kept(vectors, monkeypatch):
    # Both reported success, yet the decision made while the other was under way lost its
    # change and its log entry, when the other wrote what it had read before.
    first = core.propose(PATCH)["proposal"]["id"]
    second = core.propose(OTHER)["proposal"]["id"]
    results, waited = _at_once(
        monkeypatch,
        lambda: decide(vectors, THREAT, first, declare_sponsor="nymble"),
        lambda: decide(vectors, THREAT, second, declare_sponsor="nymble"),
    )
    assert all(isinstance(result, dict) for result in results.values()), results
    doc = yaml.safe_load((vectors / THREAT).read_text())
    ids = {o["id"] for c in doc.values() if isinstance(c, list) for o in c}
    assert {"mitigation:reject-doctype-uploads", "mitigation:log-parser-errors"} <= ids
    log = yaml.safe_load(A.decided_path(vectors / THREAT).read_text())
    assert [d["proposal"] for d in log["decisions"]] == [first, second]
    assert P.load_proposals(vectors / THREAT) == []
    assert waited


@pytest.mark.parametrize("command", ["propose", "accept"])
def test_one_that_waits_too_long_for_another_writes_nothing(vectors, monkeypatch, command):
    fcntl = pytest.importorskip("fcntl")
    pid = core.propose(PATCH)["proposal"]["id"]
    before = _files(vectors / THREAT)
    monkeypatch.setattr(P, "LOCK_TIMEOUT_S", 0.2)
    other = os.open(vectors, os.O_RDONLY)  # another `tmodel propose` or `tmodel accept`
    try:
        fcntl.flock(other, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match=r"did not end within 0\.2 seconds; try again"):
            if command == "propose":
                core.propose(OTHER)
            else:
                decide(vectors, THREAT, pid, declare_sponsor="nymble")
    finally:
        os.close(other)
    assert _files(vectors / THREAT) == before


def test_a_proposal_the_app_would_refuse_writes_nothing(vectors):
    # The graph checks pass a field that no container has, and the app then refused the
    # model; now propose makes the app's checks too.
    colour = {"collection": "components", "id": "component:render-worker", "set": {"colour": "red"}}
    with pytest.raises(
        ValueError,
        match=rf"the app would refuse {THREAT} as it would then be "
        r"\(at components\[\d+\]\.colour\)",
    ):
        core.propose(patch(edit=[colour]))
    assert not (vectors / "proposals").exists()


def test_a_decision_the_app_would_refuse_writes_nothing(vectors):
    # A proposal made before propose made the app's checks, or changed by hand since.
    pid = core.propose(PATCH)["proposal"]["id"]
    path = P.proposals_path(vectors / THREAT)
    pending = yaml.safe_load(path.read_text())
    pending["proposals"][0]["edits"][0]["set"] = {"colour": "red"}
    path.write_text(yaml.safe_dump(pending, sort_keys=False), encoding="utf-8")
    before = (vectors / THREAT).read_bytes()
    with pytest.raises(ValueError, match=rf"the app would refuse {THREAT} as it would then be"):
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
    _untouched(vectors, THREAT, pid, before)


@pytest.mark.parametrize(
    "change",
    [
        {"set": {"object": "component:render-worker"}},
        {"set": {"predicate": "instance_of"}},
        {"set": {"subject": "vulnerability:cve-2026-30111"}},
        {"unset": ["object"]},
    ],
    ids=["object", "predicate", "subject", "unset"],
)
def test_what_a_reviewed_assertion_claims_cannot_be_edited(vectors, change):
    # review:vuln-prop accepts assertion:vuln-propagation; an edit to the claim would carry
    # that acceptance to a claim nobody reviewed. A new assertion is reviewed afresh.
    edit = {"collection": "assertions", "id": "assertion:vuln-propagation", **change}
    key = next(iter(change.get("set") or {"object": None}))
    with pytest.raises(
        ValueError,
        match=rf"subject, predicate and object cannot change \(here: {key}\).*"
        "propose a new assertion instead",
    ):
        core.propose(patch(edit=[edit]))
    assert not (vectors / "proposals").exists()


@pytest.mark.parametrize(
    "change",
    [
        {"name": "The CVE does NOT propagate to the service"},
        {"description": "Not what the reviewer read."},
        {"confidence": "low"},
        {"asserted_by": "party:sec-reviewer"},
    ],
    ids=["name", "description", "confidence", "asserted_by"],
)
def test_an_assertion_a_review_judged_never_changes(vectors, change):
    # review:vuln-prop judged assertion:vuln-propagation as it is: with its name, evidence
    # or confidence edited, the Review would vouch for what it never judged. A changed
    # claim is a new Assertion, and the old one stays as the record (PROC-0002).
    edit = {"collection": "assertions", "id": "assertion:vuln-propagation", "set": change}
    with pytest.raises(ValueError, match="review:vuln-prop judged this assertion as it is"):
        core.propose(patch(edit=[edit]))
    assert not (vectors / "proposals").exists()


def test_an_assertion_no_review_judged_can_still_be_edited(vectors):
    doc = yaml.safe_load((vectors / THREAT).read_text())
    doc["assertions"].append(
        {
            "id": "assertion:unjudged",
            "name": "Not reviewed yet",
            "subject": "vulnerability:cve-2026-30111",
            "predicate": "propagates_to",
            "object": "component:render-worker",
            "confidence": "low",
            "assertion_status": "proposed",
        }
    )
    (vectors / THREAT).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    edit = {"collection": "assertions", "id": "assertion:unjudged", "set": {"name": "Clarified"}}
    pid = core.propose(patch(edit=[edit]))["proposal"]["id"]
    decide(vectors, THREAT, pid, declare_sponsor="nymble")
    doc = yaml.safe_load((vectors / THREAT).read_text())
    assert [a["name"] for a in doc["assertions"] if a["id"] == "assertion:unjudged"] == [
        "Clarified"
    ]


XXE_STEPS = [
    "attack-step:upload-crafted-doc",
    "attack-step:parser-resolves-entity",
    "attack-step:coerce-file-uri",
    "attack-step:read-internal-file",
]
XXE = "threat-instance:xxe-file-read"
PHISH = {"id": "attack-step:phish-an-admin", "name": "Phish an admin for an upload account"}
JUDGED_PATH = "attack-path:xxe-file-read: review:xxe-path judged assertion:xxe-path-realizes, so "
ANOTHER_ROUTE = "that review cannot come to stand for another route (here: "
NEW_PATH = "; a changed route is a new attack path, with a new assertion"


def _route(*steps, threat=XXE):
    return f"{' -> '.join(steps)}, for {threat})"


def _step(oid, **sets):
    return {"collection": "attack_steps", "id": oid, "set": sets}


@pytest.mark.parametrize(
    "collection, oid, change, slot",
    [
        (
            "vulnerabilities",
            "vulnerability:cve-2026-30111",
            {"set": {"catalog_ref": "CVE-2026-39999"}},
            "catalog_ref",
        ),
        (
            "vulnerabilities",
            "vulnerability:cve-2026-30111",
            {"set": {"alias_ids": ["GHSA-9999-9999-9999"]}},
            "alias_ids",
        ),
        ("weaknesses", "weakness:cwe-611", {"set": {"catalog_ref": "CWE-918"}}, "catalog_ref"),
        ("attack_patterns", "attack-pattern:capec-221", {"unset": ["catalog_ref"]}, "catalog_ref"),
        (
            "components",
            "component:papermill-api",
            {"set": {"identifiers": ["pkg:oci/papermill/doc-service@sha256:ffffffff"]}},
            "identifiers",
        ),
        ("components", "component:papermill-api", {"set": {"version": "9.9.9"}}, "version"),
    ],
    ids=["cve", "alias", "cwe", "capec-unset", "identifiers", "version"],
)
def test_what_says_which_thing_a_reviewed_claim_names_cannot_change(
    vectors, collection, oid, change, slot
):
    # review:vuln-prop judged that CVE-2026-30111 propagates to papermill-api, and
    # review:cve-cwe and review:cwe-capec link it on to CWE-611 and CAPEC-221. Another CVE
    # in catalog_ref, or another build in identifiers, kept those Reviews for a claim nobody
    # reviewed (the review of the fixes). A new object is reviewed afresh.
    edit = {"collection": collection, "id": oid, **change}
    with pytest.raises(
        ValueError,
        match=rf"{oid}: review:[a-z-]+ judged assertion:[a-z-]+, which names this object "
        rf"as it is, so what says which one it is cannot change \(here: {slot}\)",
    ):
        core.propose(patch(edit=[edit]))
    assert not (vectors / "proposals").exists()


def test_a_slot_cannot_be_set_and_unset_at_once(vectors):
    # The check read the value set, but `tmodel accept` takes a slot away last, so the CVE
    # lost its catalog_ref and kept its Reviews (the review of the fixes).
    edit = {
        "collection": "vulnerabilities",
        "id": "vulnerability:cve-2026-30111",
        "set": {"catalog_ref": "CVE-2026-30111"},
        "unset": ["catalog_ref"],
    }
    with pytest.raises(
        ValueError,
        match=r"edit vulnerability:cve-2026-30111: a slot cannot be both set and unset "
        r"\(here: catalog_ref\)",
    ):
        core.propose(patch(edit=[edit]))
    assert not (vectors / "proposals").exists()


def test_an_object_a_reviewed_claim_names_cannot_be_taken_away(vectors):
    # Taken away, it would leave a judged assertion naming nothing: the model checks refuse.
    remove = [{"collection": "weaknesses", "id": "weakness:cwe-611"}]
    with pytest.raises(
        ValueError, match="assertion:cve-cwe-instance: object references unknown object"
    ):
        core.propose(patch(remove=remove))
    assert not (vectors / "proposals").exists()


def test_a_reviewed_claim_keeps_the_library_record_it_names():
    # source_ref says which library record a requirement comes from, and version pins its
    # edition (ADR-0012): a Review of a claim about one stays with that record.
    doc = {
        "requirement_sources": [
            {
                "id": "requirement-source:iso-21434",
                "source_ref": "library:iso-sae-21434-2021",
                "version": "2021",
            }
        ],
        "requirements": [{"id": "requirement:rq-09-09"}],
        "assertions": [
            {
                "id": "assertion:rq-from-iso",
                "subject": "requirement:rq-09-09",
                "predicate": "derived_from",
                "object": "requirement-source:iso-21434",
            }
        ],
        "reviews": [{"id": "review:rq-from-iso", "reviews": "assertion:rq-from-iso"}],
    }
    edit = {
        "collection": "requirement_sources",
        "id": "requirement-source:iso-21434",
        "set": {"source_ref": "library:iso-sae-21434-2026", "version": "2026", "name": "21434"},
    }
    problems: list[str] = []
    P._check_judged(doc, P.merged(doc, [{"edits": [edit]}]), problems)
    assert problems == [
        "requirement-source:iso-21434: review:rq-from-iso judged assertion:rq-from-iso, "
        "which names this object as it is, so what says which one it is cannot change (here: "
        "version, source_ref); propose a new one with a new assertion instead, which the "
        "sponsor reviews afresh (PROC-0002)"
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"set": {"steps": XXE_STEPS[:2] + XXE_STEPS[3:]}},
        {"set": {"steps": [*XXE_STEPS, "attack-step:dns-rebind-to-metadata"]}},
        {"unset": ["steps"]},
    ],
    ids=["fewer", "more", "unset"],
)
def test_the_steps_a_reviewed_path_lists_cannot_change(vectors, change):
    # review:xxe-path judged that attack-path:xxe-file-read realizes the XXE threat: with
    # other steps, its acceptance stood for a path nobody reviewed.
    edit = {"collection": "attack_paths", "id": "attack-path:xxe-file-read", **change}
    with pytest.raises(
        ValueError,
        match="attack-path:xxe-file-read: review:xxe-path judged "
        "assertion:xxe-path-realizes, which names this attack path as it is, so the steps it "
        "lists cannot change",
    ):
        core.propose(patch(edit=[edit]))
    assert not (vectors / "proposals").exists()


@pytest.mark.parametrize(
    "changes, refusal",
    [
        (
            {"add": {**PATCH["add"], "attack_steps": [{**PHISH, "precedes": [XXE_STEPS[0]]}]}},
            ANOTHER_ROUTE + _route(XXE_STEPS[2], PHISH["id"], *XXE_STEPS[:2], XXE_STEPS[3]),
        ),
        (
            {"edit": [_step(XXE_STEPS[3], gate="or_gate")]},
            ANOTHER_ROUTE + _route(XXE_STEPS[2], XXE_STEPS[3]),
        ),
        (
            {"edit": [_step(XXE_STEPS[0], precedes=[XXE_STEPS[2]])]},
            "how a route that review stands for fits together cannot change (here: which "
            "steps precede which along " + _route(*XXE_STEPS),
        ),
        (
            {"edit": [_step(XXE_STEPS[1], precedes=[XXE_STEPS[3], XXE_STEPS[2]])]},
            "how a route that review stands for fits together cannot change (here: which "
            "steps precede which along " + _route(*XXE_STEPS),
        ),
    ],
    ids=["put-before", "gate", "rewired", "linked"],
)
def test_a_review_never_comes_to_stand_for_another_route(vectors, changes, refusal):
    # The app finds a threat's routes backwards from its paths' last steps, through every
    # step that precedes, and shows each with the review of the listed path it shares most
    # steps with (engine/paths.py): a step put before a reviewed path's first made a route
    # nobody reviewed show as reviewed, or_gate in place of and_gate made one of two steps
    # enough, and the same steps could be put together another way.
    with pytest.raises(ValueError, match=re.escape(JUDGED_PATH + refusal + NEW_PATH)):
        core.propose(patch(**changes))
    assert not (vectors / "proposals").exists()


def test_a_step_put_before_a_step_no_reviewed_path_lists_is_refused(vectors):
    # attack-path:cross-subsystem-chain lists only the fleet API call and the chain into the
    # vehicle, but the routes the app finds for its threat start at the forged JWTs before
    # them, with review:ai-cross-subsystem's verdict: a step put before one of those was let
    # through (the review of the fixes).
    steal = {
        "id": "attack-step:steal-signing-key",
        "name": "Steal the JWT signing key",
        "precedes": ["attack-step:forge-jwt-weak-key"],
    }
    change = {
        "schema": PATCH["schema"],
        "target": "mvp-03-hierarchical-system.yaml",
        "proposed_by": "party:example-agent",
        "generated_by": "test",
        "rationale": "A step before the forged JWT.",
        "add": {"parties": PATCH["add"]["parties"], "attack_steps": [steal]},
    }
    refusal = (
        "attack-path:cross-subsystem-chain: review:ai-cross-subsystem judged "
        "assertion:ai-cross-subsystem, so "
        + ANOTHER_ROUTE
        + _route(
            steal["id"],
            "attack-step:forge-jwt-weak-key",
            "attack-step:call-fleet-api",
            "attack-step:chain-to-in-vehicle",
            threat="threat-instance:cross-subsystem-chain",
        )
    )
    with pytest.raises(ValueError, match=re.escape(refusal + NEW_PATH)):
        core.propose(change)
    assert not (vectors / "proposals").exists()


def test_taking_away_a_step_before_a_reviewed_paths_step_is_refused(vectors):
    # A step outside the path that precedes one of its steps is on every route to it.
    doc = yaml.safe_load((vectors / THREAT).read_text())
    doc["attack_steps"].append(
        {"id": "attack-step:find-the-form", "name": "Find the form", "precedes": [XXE_STEPS[0]]}
    )
    (vectors / THREAT).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    remove = [{"collection": "attack_steps", "id": "attack-step:find-the-form"}]
    refusal = JUDGED_PATH + ANOTHER_ROUTE + _route(*XXE_STEPS)
    with pytest.raises(ValueError, match=re.escape(refusal + NEW_PATH)):
        core.propose(patch(remove=remove))
    assert not (vectors / "proposals").exists()


@pytest.mark.parametrize(
    "change",
    [
        {"remove": [{"collection": "attack_paths", "id": "attack-path:phish-then-xxe"}]},
        {
            "edit": [
                {
                    "collection": "attack_paths",
                    "id": "attack-path:phish-then-xxe",
                    "set": {"realizes_threat": "threat-instance:imds-pivot"},
                }
            ]
        },
    ],
    ids=["taken-away", "another-threat"],
)
def test_a_path_that_took_a_route_from_a_reviewed_one_cannot_give_it_back(vectors, change):
    # A path that lists a step before the reviewed path's steps takes the route that step
    # makes, unreviewed, as the advice says. Taken away, or set on another threat, it gave
    # the route to the reviewed path and its review (the review of the fixes).
    longer = {
        "id": "attack-path:phish-then-xxe",
        "name": "Phish, then XXE",
        "steps": [PHISH["id"], *XXE_STEPS],
        "realizes_threat": XXE,
    }
    add = {
        **PATCH["add"],
        "attack_steps": [{**PHISH, "precedes": [XXE_STEPS[0]]}],
        "attack_paths": [longer],
    }
    pid = core.propose(patch(add=add))["proposal"]["id"]
    decide(vectors, THREAT, pid, declare_sponsor="nymble")
    refusal = (
        JUDGED_PATH
        + ANOTHER_ROUTE
        + _route(XXE_STEPS[2], PHISH["id"], *XXE_STEPS[:2], XXE_STEPS[3])
        + NEW_PATH
    )
    with pytest.raises(ValueError, match=re.escape(refusal)):
        core.propose(patch(add={}, assertions=[], **change))
    assert P.load_proposals(vectors / THREAT) == []


def test_a_proposal_that_builds_on_a_pending_one_is_checked_with_it(vectors):
    # Without the step a pending proposal adds, the model a proposal builds on has no attack
    # graph, so its step before the reviewed path's first would wait for `tmodel accept`
    # to be refused; it is checked with those pending too, and each refusal named once.
    lone = {"id": "attack-step:lone", "name": "A step on its own"}
    core.propose(patch(add={**PATCH["add"], "attack_steps": [lone]}))
    before_lone = {"id": "attack-step:before-lone", "name": "Before it", "precedes": [lone["id"]]}
    phish = {**PHISH, "precedes": [XXE_STEPS[0]]}
    refusal = (
        JUDGED_PATH
        + ANOTHER_ROUTE
        + _route(XXE_STEPS[2], PHISH["id"], *XXE_STEPS[:2], XXE_STEPS[3])
        + NEW_PATH
    )
    for steps in ([before_lone, phish], [phish]):
        with pytest.raises(ValueError, match=re.escape(refusal)) as exc:
            core.propose(patch(add={"attack_steps": steps}, edit=[], assertions=[]))
        assert str(exc.value).count(PHISH["id"]) == 1
    assert len(P.load_proposals(vectors / THREAT)) == 1


def test_routes_the_model_cannot_list_as_it_is_wait_for_the_sponsor(vectors):
    # With a cycle put in by hand, the app cannot list a reviewed threat's routes, so a
    # change that lists them again has nothing to compare with; the app's checks refuse
    # every other change while the cycle stays.
    doc = yaml.safe_load((vectors / THREAT).read_text())
    fetch = next(s for s in doc["attack_steps"] if s["id"].endswith("fetch-instance-credentials"))
    fetch["precedes"] = ["attack-step:point-entity-at-metadata"]
    (vectors / THREAT).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    unset = {"collection": "attack_steps", "id": fetch["id"], "unset": ["precedes"]}
    with pytest.raises(
        ValueError,
        match=re.escape(
            "threat-instance:imds-pivot: its routes cannot be listed in the model as it is "
            "(attack-path:imds-pivot: no final step; its steps form a cycle in precedes), so "
            "whether this proposal makes a route show a Review's verdict it was not given "
            "cannot be told; the sponsor fixes the model first (PROC-0002)"
        ),
    ):
        core.propose(patch(edit=[unset]))
    with pytest.raises(ValueError, match="cycle in precedes"):
        core.propose(PATCH)
    assert not (vectors / "proposals").exists()


def test_a_model_with_no_attack_graph_as_it_is_is_not_compared():
    doc = yaml.safe_load((VECTORS / THREAT).read_text())
    broken = copy.deepcopy(doc)
    broken["attack_steps"].append(copy.deepcopy(broken["attack_steps"][0]))  # an id twice
    problems: list[str] = []
    P._check_judged(broken, doc, problems)
    assert problems == [
        "the model as it is has no attack graph the app can read, so whether this proposal "
        "makes a route show a Review's verdict it was not given cannot be told; the sponsor "
        "fixes the model first (PROC-0002)"
    ]


def test_only_a_party_proposes(vectors):
    # Any id in the model passed as the proposer, a component's say (the review of the
    # fixes); an assertion's asserted_by is a Party.
    with pytest.raises(
        ValueError,
        match="proposed_by component:render-worker: not a Party in the model or the patch",
    ):
        core.propose(patch(proposed_by="component:render-worker"))
    assert not (vectors / "proposals").exists()


@pytest.mark.parametrize(
    "changes, refusal",
    [
        ({"add": {**PATCH["add"], "parties": ["party:example-agent"]}}, "add.parties: a list"),
        ({"add": {**PATCH["add"], "views": ["view:xxe-focus"]}}, "add.views: a list"),
        (
            {"add": {**PATCH["add"], "mitigations": [{"id": ["mitigation:x"], "name": "x"}]}},
            "add.mitigations: a list of objects, each with an id",
        ),
        (
            {
                "edit": [
                    {
                        "collection": "components",
                        "id": "component:render-worker",
                        "unset": [{"description": None}],
                    }
                ]
            },
            "edit component:render-worker: give `set` (a mapping) and/or `unset` (a list)",
        ),
        (
            {
                "edit": [
                    {
                        "collection": "components",
                        "id": "component:render-worker",
                        "unset": [["description"]],
                    }
                ]
            },
            "edit component:render-worker: give `set` (a mapping) and/or `unset` (a list)",
        ),
        (
            {"edit": [{"collection": "components", "id": "component:render-worker", "unset": [5]}]},
            "edit component:render-worker: give `set` (a mapping) and/or `unset` (a list)",
        ),
    ],
    ids=["party", "view", "list-id", "unset-mapping", "unset-list", "unset-number"],
)
def test_a_patch_of_the_wrong_shape_is_refused_without_a_traceback(vectors, changes, refusal):
    # A party or a view that is not a mapping, an id that is a list, or an unset that lists
    # a mapping or a list, ended in a traceback; an unset that lists a number was written
    # (the review of the fixes).
    with pytest.raises(ValueError, match=re.escape(refusal)):
        core.propose(patch(**changes))
    assert not (vectors / "proposals").exists()


def test_what_a_review_did_not_judge_can_still_change(vectors):
    # A step's words, a step after a reviewed path's last one, the order a path lists its
    # steps in (the order is `precedes`), the gate of a step with one step before it, a
    # restated threat and catalog_ref, the identifiers of a named component in another
    # order, and the identifiers of a component no judged assertion names: none of them is
    # what a Review judged.
    doc = yaml.safe_load((vectors / THREAT).read_text())
    api = next(c for c in doc["components"] if c["id"] == "component:papermill-api")
    builds = [*api["identifiers"], "pkg:oci/papermill/doc-service@sha256:4c0ffee0"]
    api["identifiers"] = builds
    (vectors / THREAT).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    after = {"id": "attack-step:send-the-file-out", "name": "Send the file out"}
    edits = [
        {"collection": "attack_steps", "id": XXE_STEPS[3], "set": {"precedes": [after["id"]]}},
        {"collection": "attack_steps", "id": XXE_STEPS[0], "set": {"description": "A DOCX."}},
        _step(XXE_STEPS[1], gate="or_gate"),
        {
            "collection": "attack_paths",
            "id": "attack-path:xxe-file-read",
            "set": {"steps": XXE_STEPS[::-1], "name": "XXE read", "realizes_threat": XXE},
        },
        {
            "collection": "vulnerabilities",
            "id": "vulnerability:cve-2026-30111",
            "set": {"catalog_ref": "CVE-2026-30111", "description": "Restated."},
        },
        {"collection": "components", "id": api["id"], "set": {"identifiers": builds[::-1]}},
        {
            "collection": "components",
            "id": "component:render-worker",
            "set": {"identifiers": ["pkg:github/papermill/doc-service@3.1.1#render"]},
        },
    ]
    changes = {"add": {**PATCH["add"], "attack_steps": [after]}, "edit": edits}
    pid = core.propose(patch(**changes))["proposal"]["id"]
    decide(vectors, THREAT, pid, declare_sponsor="nymble")
    doc = yaml.safe_load((vectors / THREAT).read_text())
    by_id = {o["id"]: o for items in doc.values() if isinstance(items, list) for o in items}
    assert by_id[XXE_STEPS[3]]["precedes"] == [after["id"]]
    assert by_id[XXE_STEPS[0]]["description"] == "A DOCX."
    assert by_id[XXE_STEPS[1]]["gate"] == "or_gate"
    assert by_id["attack-path:xxe-file-read"]["steps"] == XXE_STEPS[::-1]
    assert by_id["vulnerability:cve-2026-30111"]["description"] == "Restated."
    assert by_id[api["id"]]["identifiers"] == builds[::-1]
    assert by_id["component:render-worker"]["identifiers"] == [
        "pkg:github/papermill/doc-service@3.1.1#render"
    ]


def _by_hand(vectors, change, name=THREAT):
    """A change made to the model by hand, as a person may make one."""
    doc = yaml.safe_load((vectors / name).read_text())
    change(doc)
    (vectors / name).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def _second_look(doc, by="party:reporter-01", status="rejected", of="assertion:xxe-path-realizes"):
    doc["reviews"].append(
        {
            "id": "review:second-look",
            "name": "A second look",
            "reviews": of,
            "reviewer": by,
            "review_status": status,
            "justification": "Entity resolution is off in production.",
        }
    )


def _party(pid, **sets):
    return {"collection": "parties", "id": pid, "set": sets}


def _reviewer(pid, review, what):
    return (
        f"{pid}: {review} names it as the reviewer, so whether it is a party, and of what "
        f"kind, cannot change (here: {what}): the app counts a review as a person's by it; "
        "who reviewed is the sponsor's to record, not a proposal's (PROC-0002)"
    )


GHOST = {"id": "party:ghost", "name": "Someone", "party_kind": "person"}


@pytest.mark.parametrize(
    "by_hand, changes, refusal",
    [
        (
            _second_look,
            {"edit": [_party("party:reporter-01", party_kind="organization")]},
            _reviewer(
                "party:reporter-01",
                "review:second-look",
                "its party_kind would change from 'person' to 'organization'",
            ),
        ),
        (
            lambda doc: _second_look(
                doc, by="party:cna-mitre", status="accepted", of="assertion:ai-imds-pivot-realizes"
            ),
            {"edit": [_party("party:cna-mitre", party_kind="person")]},
            _reviewer(
                "party:cna-mitre",
                "review:second-look",
                "its party_kind would change from 'organization' to 'person'",
            ),
        ),
        (
            None,
            {"remove": [{"collection": "parties", "id": "party:sec-reviewer"}]},
            _reviewer("party:sec-reviewer", "review:vuln-prop", "it would be taken away"),
        ),
        (
            lambda doc: _second_look(doc, by=GHOST["id"]),
            {"add": {**PATCH["add"], "parties": [*PATCH["add"]["parties"], GHOST]}},
            _reviewer(
                GHOST["id"], "review:second-look", "it would be added, though no party had the id"
            ),
        ),
    ],
    ids=["demoted", "promoted", "taken-away", "added"],
)
def test_a_reviewer_stays_the_party_it_reviewed_as(vectors, by_hand, changes, refusal):
    # The app counts a review as a person's by its reviewer's party_kind: with a second
    # person's rejection on the XXE path, that person made an organization turned the route
    # from rejected to reviewed and accepted (the third review agent's finding). An
    # organization made a person would count, and a reviewer taken away, or added under
    # the id a review names, changes which reviews count too.
    if by_hand:
        _by_hand(vectors, by_hand)
    with pytest.raises(ValueError, match=re.escape(refusal)):
        core.propose(patch(**changes))
    assert not (vectors / "proposals").exists()


def test_the_verdict_a_route_shows_cannot_change():
    # The rule for reviewers stops the ways found to change a verdict; the routes are
    # compared with their verdicts too, so any other way is refused as well.
    doc = yaml.safe_load((VECTORS / THREAT).read_text())
    _second_look(doc)
    after = copy.deepcopy(doc)
    next(p for p in after["parties"] if p["id"] == "party:reporter-01")["party_kind"] = (
        "organization"
    )
    problems: list[str] = []
    P._check_routes(doc, after, P.judged(doc), problems)
    assert problems == [
        JUDGED_PATH + "the verdict its route shows cannot change (here: not reviewed: rejected "
        "would become reviewed: accepted, along " + _route(*XXE_STEPS)[:-1] + "); what a "
        "Review decided stays as it decided (PROC-0002)"
    ]


def test_a_route_may_lose_the_review_it_shows():
    # The route rule refuses only a verdict a route did not show: a route that loses its
    # verdict, or a threat that loses its routes, is not refused by it (the other rules
    # keep Reviews and what they judged, and a new path that takes a route is the advice).
    for name, change in (
        (
            THREAT,
            lambda d: d.update(reviews=[r for r in d["reviews"] if r["id"] != "review:xxe-path"]),
        ),
        (
            "mvp-03-hierarchical-system.yaml",
            lambda d: d.update(
                attack_paths=[
                    p for p in d["attack_paths"] if p["id"] != "attack-path:cloud-jwt-forgery"
                ]
            ),
        ),
    ):
        doc = yaml.safe_load((VECTORS / name).read_text())
        after = copy.deepcopy(doc)
        change(after)
        problems: list[str] = []
        P._check_routes(doc, after, P.judged(doc), problems)
        assert problems == [], name


def _early_review(doc):
    doc["reviews"].append(
        {
            "id": "review:early",
            "name": "A review before its assertion",
            "reviews": "assertion:not-yet",
            "reviewer": "party:sec-reviewer",
            "review_status": "accepted",
            "justification": "Seen.",
        }
    )


def _early_claim(doc):
    doc["assertions"].append(
        {
            "id": "assertion:early-claim",
            "name": "The CVE is an instance of a weakness not in the model",
            "subject": "vulnerability:cve-2026-30111",
            "predicate": "instance_of",
            "object": "weakness:cwe-999",
            "assertion_status": "accepted",
        }
    )
    doc["reviews"].append(
        {**doc["reviews"][0], "id": "review:early-claim", "reviews": "assertion:early-claim"}
    )


@pytest.mark.parametrize(
    "by_hand, changes, refusal",
    [
        (
            _early_review,
            {"assertions": [{**PATCH["assertions"][0], "id": "assertion:not-yet"}]},
            "assertion:not-yet: review:early judges this id, which nothing in the model as it "
            "is has, so nothing can be added under it, or that review would judge what it "
            "never saw; give it another id (PROC-0002)",
        ),
        (
            _early_claim,
            {
                "add": {
                    **PATCH["add"],
                    "weaknesses": [{"id": "weakness:cwe-999", "name": "A weakness"}],
                }
            },
            "weakness:cwe-999: review:early-claim judged assertion:early-claim, which names "
            "this id, though nothing in the model as it is has it, so nothing can be added "
            "under it, or that review would stand for what it never saw; give it another id "
            "(PROC-0002)",
        ),
    ],
    ids=["assertion", "object"],
)
def test_an_id_a_review_names_gets_nothing_new(vectors, by_hand, changes, refusal):
    # A review, or a judged assertion, that names an id nothing has fails the model checks,
    # so only a hand edit leaves one; a proposal that added something under the id passed
    # them, and the review came to judge what it never saw.
    _by_hand(vectors, by_hand)
    with pytest.raises(ValueError, match=re.escape(refusal)):
        core.propose(patch(**changes))
    assert not (vectors / "proposals").exists()


@pytest.mark.parametrize(
    "path, judged_by, threat",
    [
        (
            "attack-path:imds-pivot",
            "review:ai-triage judged assertion:ai-imds-pivot-realizes",
            XXE,
        ),
        (
            "attack-path:xxe-file-read",
            "review:xxe-path judged assertion:xxe-path-realizes",
            "threat-instance:imds-pivot",
        ),
    ],
    ids=["changes-requested", "accepted"],
)
def test_a_reviewed_path_keeps_the_threat_it_realizes(vectors, path, judged_by, threat):
    # Set on the XXE threat, the IMDS path a reviewer asked changes on was listed for its
    # threat no longer, and its verdict showed on no route (the third review agent's
    # finding). A path's realizes_threat says what the assertion a Review judged claims.
    edit = {"collection": "attack_paths", "id": path, "set": {"realizes_threat": threat}}
    refusal = (
        f"{path}: {judged_by}, which names this attack path as it is, so the threat it "
        "realizes cannot change; propose a new attack path with a new assertion instead"
    )
    with pytest.raises(ValueError, match=re.escape(refusal)):
        core.propose(patch(edit=[edit]))
    assert not (vectors / "proposals").exists()


def test_values_are_the_same_whatever_their_order_or_keys():
    # A list holding a mapping with keys of two types, or a date as a key, ended in a
    # traceback (the third review agent's finding). Order says nothing in a list of
    # identifiers, a mapping or a set; a list inside one keeps its order.
    assert P._same([{"b": 1, "a": [2, 3]}, "x"], ["x", {"a": [2, 3], "b": 1}])
    assert not P._same([{"a": [2, 3]}], [{"a": [3, 2]}])
    assert P._same([{1: "a", "b": "c"}], [{"b": "c", 1: "a"}])
    assert not P._same([{1: "a"}], [{"1": "a"}])
    assert P._same([{date(2026, 1, 1): "a"}], [{date(2026, 1, 1): "a"}])
    assert not P._same([{date(2026, 1, 1): "a"}], [{"2026-01-01": "a"}])
    assert P._same([{"a", "b"}], [{"b", "a"}])
    assert not P._same([1], [True]) and not P._same(["1"], [1])


def _not_in_core(doc):
    doc["mitigations"][0]["conformance_status"] = "conformant"  # by hand: CI refuses it


def test_a_model_that_fails_its_checks_as_it_is_is_named(vectors):
    # A proposal to a model that already failed the app's checks was refused as if the
    # model it would make were at fault (the third review agent's finding), and so was a
    # decision to accept one.
    pid = core.propose(PATCH)["proposal"]["id"]
    _by_hand(vectors, _not_in_core)
    fails = f"the app would refuse {THREAT} (at mitigations[0].conformance_status)"
    with pytest.raises(
        ValueError,
        match=re.escape(f"proposal refused: {THREAT} as it is fails its checks ({fails}")
        + ".*"
        + re.escape("; the sponsor fixes it first, then propose again"),
    ):
        core.propose(_extra(1))
    before = (vectors / THREAT).read_bytes()
    with pytest.raises(
        A.AcceptError,
        match=re.escape(f"{THREAT} does not hold together as it is ({fails}")
        + ".*"
        + re.escape("so no proposal can be accepted into it; nothing was written. Fix the model"),
    ):
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
    _untouched(vectors, THREAT, pid, before)


def _odd_keys(record):
    # by hand: identifiers that hold a mapping with keys of two types
    record["edits"] = [
        {
            "collection": "components",
            "id": "component:papermill-api",
            "set": {"identifiers": [{1: "a", "b": "c"}]},
        }
    ]


def test_a_pending_proposal_with_odd_keys_is_blamed_without_a_traceback(vectors):
    # With such a proposal pending, each later proposal ended in a traceback (the third
    # review agent's finding).
    pid = core.propose(PATCH)["proposal"]["id"]
    path = P.proposals_path(vectors / THREAT)
    pending = yaml.safe_load(path.read_text())
    _odd_keys(pending["proposals"][0])
    path.write_text(yaml.safe_dump(pending, sort_keys=False), encoding="utf-8")
    with pytest.raises(
        ValueError, match=rf"the proposals already pending for {THREAT} break its checks"
    ):
        core.propose(_extra(1))
    assert [p["id"] for p in P.load_proposals(vectors / THREAT)] == [pid]


def _claim(record):
    record["edits"] = [
        {
            "collection": "assertions",
            "id": "assertion:vuln-propagation",
            "set": {"object": "component:render-worker"},
        }
    ]


def _judged(record):
    record["edits"] = [
        {
            "collection": "assertions",
            "id": "assertion:vuln-propagation",
            "set": {"name": "The CVE does NOT propagate to the service"},
        }
    ]


def _forged_review(record):
    record["edits"] = [
        {
            "collection": "assertions",
            "id": "assertion:ai-imds-pivot-realizes",
            "set": {"assertion_status": "accepted"},
        }
    ]
    record["objects"]["reviews"] = [
        {
            "id": "review:forged",
            "name": "Review in another person's name",
            "reviews": "assertion:ai-imds-pivot-realizes",
            "reviewer": "party:sec-reviewer",
            "review_status": "accepted",
            "justification": "Never written by them.",
        }
    ]


def _unknown_proposer(record):
    record["proposed_by"] = "party:nobody"


def _identity(record):
    record["edits"] = [
        {
            "collection": "vulnerabilities",
            "id": "vulnerability:cve-2026-30111",
            "set": {"catalog_ref": "CVE-2026-39999"},
        }
    ]


def _into_path(record):
    record["objects"]["attack_steps"] = [{**PHISH, "precedes": [XXE_STEPS[0]]}]


def _set_and_unset(record):
    record["edits"] = [
        {
            "collection": "vulnerabilities",
            "id": "vulnerability:cve-2026-30111",
            "set": {"catalog_ref": "CVE-2026-30111"},
            "unset": ["catalog_ref"],
        }
    ]


def _readded(record):
    # taken away and added again, as another CVE: accept adds first, then takes away the
    # first of the two
    record["removals"] = [{"collection": "vulnerabilities", "id": "vulnerability:cve-2026-30111"}]
    record["objects"]["vulnerabilities"] = [
        {
            "id": "vulnerability:cve-2026-30111",
            "name": "Another CVE",
            "catalog_ref": "CVE-2026-39999",
        }
    ]


def _component_proposer(record):
    record["proposed_by"] = "component:render-worker"


def _reviewer_kind(record):
    record["edits"] = [_party("party:sec-reviewer", party_kind="organization")]


def _retarget(record):
    record["edits"] = [
        {
            "collection": "attack_paths",
            "id": "attack-path:imds-pivot",
            "set": {"realizes_threat": XXE},
        }
    ]


@pytest.mark.parametrize(
    "hand_edit, problem",
    [
        (_claim, r"subject, predicate and object cannot change \(here: object\)"),
        (_judged, "review:vuln-prop judged this assertion as it is"),
        (
            _forged_review,
            r"add\.reviews: not a collection a proposal may add to(.|\n)*"
            r"'assertion_status' records a decision",
        ),
        (_unknown_proposer, "proposed_by party:nobody: not a Party in the model or the proposal"),
        (_identity, r"what says which one it is cannot change \(here: catalog_ref\)"),
        (_into_path, re.escape(JUDGED_PATH + ANOTHER_ROUTE) + ".*" + PHISH["id"]),
        (_set_and_unset, r"a slot cannot be both set and unset \(here: catalog_ref\)"),
        (_readded, "vulnerability:cve-2026-30111: id already exists"),
        (
            _component_proposer,
            "proposed_by component:render-worker: not a Party in the model or the proposal",
        ),
        (_reviewer_kind, "party:sec-reviewer: review:vuln-prop names it as the reviewer"),
        (_retarget, "attack-path:imds-pivot: .* so the threat it realizes cannot change"),
        (_odd_keys, r"what says which one it is cannot change \(here: identifiers\)"),
    ],
    ids=[
        "claim",
        "judged",
        "forged-review",
        "unknown-proposer",
        "identity",
        "into-path",
        "set-and-unset",
        "readded",
        "component-proposer",
        "reviewer-kind",
        "retarget",
        "odd-keys",
    ],
)
def test_a_proposal_that_breaks_the_rules_is_never_accepted(vectors, hand_edit, problem):
    # The rules were checked only by `tmodel propose`: a record an older engine wrote, or one
    # changed by hand since, was accepted as it was (the review of kriishnaa-18's fixes).
    pid = core.propose(PATCH)["proposal"]["id"]
    path = P.proposals_path(vectors / THREAT)
    pending = yaml.safe_load(path.read_text())
    hand_edit(pending["proposals"][0])  # by hand, or by an older engine
    path.write_text(yaml.safe_dump(pending, sort_keys=False), encoding="utf-8")
    before = (vectors / THREAT).read_bytes()
    with pytest.raises(A.AcceptError, match=r"breaks a rule `tmodel propose` checks") as exc:
        decide(vectors, THREAT, pid, declare_sponsor="nymble")
    assert re.search(problem, str(exc.value)), str(exc.value)
    assert str(exc.value).endswith("Reject it instead; nothing was changed")
    _untouched(vectors, THREAT, pid, before)
    out = decide(
        vectors,
        THREAT,
        pid,
        verdict="rejected",
        justification="Breaks the rules.",
        declare_sponsor="nymble",
    )
    assert out["verdict"] == "rejected" and P.load_proposals(vectors / THREAT) == []


def test_proposals_already_pending_that_break_the_checks_are_blamed(vectors):
    # A proposal that builds on another (its assertion is asserted by the Party the other
    # adds), left pending once the other is rejected: each new proposal was refused as if
    # it were the one at fault (the review of kriishnaa-18's fixes).
    first = core.propose(PATCH)["proposal"]["id"]
    builds_on = patch(
        add={
            "mitigations": [
                {
                    "id": "mitigation:log-parser-errors",
                    "name": "Log XML parser errors",
                    "description": "Keep the parser's errors for review.",
                    "mitigation_status": "planned",
                }
            ]
        },
        edit=[],
        assertions=[
            {
                "id": "assertion:logging-mitigates-xxe",
                "name": "Logging the parser's errors mitigates the XXE threat",
                "subject": "mitigation:log-parser-errors",
                "predicate": "mitigates",
                "object": "threat-instance:xxe-file-read",
                "confidence": "low",
            }
        ],
        rationale="Builds on the first: the Party it adds asserts this.",
    )
    second = core.propose(builds_on)["proposal"]["id"]
    decide(
        vectors, THREAT, first, verdict="rejected", justification="No.", declare_sponsor="nymble"
    )
    pending = P.proposals_path(vectors / THREAT).read_bytes()
    with pytest.raises(
        ValueError,
        match=rf"the proposals already pending for {THREAT} break its checks "
        r"\(.*party:example-agent.*\); the sponsor decides those first",
    ):
        core.propose(_extra(1))
    assert P.proposals_path(vectors / THREAT).read_bytes() == pending
    assert [p["id"] for p in P.load_proposals(vectors / THREAT)] == [second]


CORE = "mvp-02-automotive-ecu.yaml"
GOVERNED = {
    "collection": "requirements",
    "id": "requirement:iso21434-rq-09-09",
    "set": {"conformance_status": "conformant"},
}


def _on_core(edit):
    return patch(target=CORE, add={"parties": PATCH["add"]["parties"]}, edit=[edit], assertions=[])


def test_a_core_model_never_takes_a_slot_ci_refuses_there(vectors):
    # CI's check of mvp- models (DL-0021's check-edges.py) refuses conformance_status, a
    # DEC-001b slot, which neither the graph nor the app's schema refuses.
    refused = rf"CI would refuse {CORE} as it would then be: requirement:iso21434-rq-09-09 sets "
    with pytest.raises(ValueError, match=refused + "conformance_status"):
        core.propose(_on_core(GOVERNED))
    assert not (vectors / "proposals").exists()
    clarify = {**GOVERNED, "set": {"text_origin": "paraphrase"}}
    pid = core.propose(_on_core(clarify))["proposal"]["id"]
    path = P.proposals_path(vectors / CORE)
    pending = yaml.safe_load(path.read_text())
    pending["proposals"][0]["edits"] = [GOVERNED]  # by hand, or by an older engine
    path.write_text(yaml.safe_dump(pending, sort_keys=False), encoding="utf-8")
    before = (vectors / CORE).read_bytes()
    with pytest.raises(ValueError, match=refused + "conformance_status"):
        decide(vectors, CORE, pid, declare_sponsor="nymble")
    _untouched(vectors, CORE, pid, before)


def test_the_slots_a_core_model_may_not_set_are_the_ones_ci_refuses():
    script = ROOT / "design-log" / "0021-mvp-core-attack-path-vectors" / "check-edges.py"
    [governed] = [
        node.value
        for node in ast.parse(script.read_text(encoding="utf-8")).body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "GOVERNED_SLOTS" for t in node.targets)
    ]
    assert ast.literal_eval(governed) == set(P.GOVERNED_SLOTS)


@pytest.mark.skipif(NO_FLOCK, reason="no flock: on Windows, run one at a time")
def test_a_forced_import_waits_for_a_proposal_or_decision_on_its_folder(vectors, monkeypatch):
    # A re-import over a model while the sponsor decided on it: both reported success, and
    # the decision's file replaced the import's (the review of kriishnaa-18's fixes).
    import fcntl

    name = _imported_by_tmodel(vectors)
    before = (vectors / name).read_bytes()
    monkeypatch.setattr(P, "LOCK_TIMEOUT_S", 0.2)
    other = os.open(vectors, os.O_RDONLY)  # a `tmodel accept` deciding on a model there
    try:
        fcntl.flock(other, fcntl.LOCK_EX)
        with pytest.raises(import_sbom.SbomImportError, match=r"did not end within 0\.2 seconds"):
            import_sbom.run(
                FIXTURES / "sbom-import" / "alpine-3.24.2.cdx.json",
                platform="linux/arm64/v8",
                output=vectors / name,
                force=True,
            )
    finally:
        os.close(other)
    assert (vectors / name).read_bytes() == before
    assert sorted(p.name for p in vectors.iterdir() if p.name.startswith(".")) == []


def _imported_by_tmodel(vectors, name="im-03-alpine.yaml"):
    """What `tmodel import-sbom` makes of the alpine SBOM and its scan: no attack paths."""
    sbom = FIXTURES / "sbom-import"
    import_sbom.run(
        sbom / "alpine-3.24.2.cdx.json",
        scan=sbom / "alpine-3.24.2.grype.json",
        platform="linux/arm64/v8",
        output=vectors / name,
    )
    return name


# kriishnaa-18's re-review of #293: a forced import handed the lock, not only timed out


def _forced_import(vectors, name):
    """`tmodel import-sbom --force` of the alpine SBOM over `name`, without the scan, so
    the model it writes is not the one _imported_by_tmodel made."""
    return import_sbom.run(
        FIXTURES / "sbom-import" / "alpine-3.24.2.cdx.json",
        platform="linux/arm64/v8",
        output=vectors / name,
        force=True,
    )


def _importing(monkeypatch, vectors, name):
    """A forced import over `name` in a thread, not started yet; the dict that gets what
    it returned or raised, under "import"; and an event set once it is about to wait for
    the folder's lock."""
    waiting, results = threading.Event(), {}
    lock = import_sbom._models_lock

    def waits(model):
        waiting.set()
        return lock(model)

    monkeypatch.setattr(import_sbom, "_models_lock", waits)

    def run():
        try:
            results["import"] = _forced_import(vectors, name)
        except Exception as exc:  # the test shows it
            results["import"] = exc

    return threading.Thread(target=run, name="import"), results, waiting


@pytest.mark.skipif(NO_FLOCK, reason="no flock: on Windows, run one at a time")
@pytest.mark.parametrize("verdict", ["accepted", "rejected"])
def test_a_forced_import_waiting_for_a_decision_replaces_only_the_model_it_found(
    vectors, monkeypatch, verdict
):
    # kriishnaa-18's re-review of #293: a forced import that waited for `tmodel accept`
    # then wrote over the change just accepted, which the decision log still recorded,
    # and both reported success; only the lock's timeout had a test. Handed the lock, the
    # import now refuses, writing nothing, if the decision changed the model, and writes
    # if the decision left it alone (a rejection).
    name = _imported_by_tmodel(vectors)
    doc = yaml.safe_load((vectors / name).read_text())

    def clarify(index, text):
        component = doc["components"][index]["id"]
        return {"collection": "components", "id": component, "set": {"description": text}}

    first = patch(target=name, add={"parties": PATCH["add"]["parties"]}, assertions=[])
    first = core.propose(dict(first, edit=[clarify(0, "Clarified.")]))["proposal"]["id"]
    decide(vectors, name, first, declare_sponsor="nymble")  # the sponsor is declared now
    second = patch(target=name, assertions=[], edit=[clarify(1, "Clarified again.")])
    del second["add"]
    pid = core.propose(second)["proposal"]["id"]
    deciding, go_on, decisions = threading.Event(), threading.Event(), {}
    real = A._decide

    def held(*args, **kwargs):  # under the folder's lock, before the decision reads
        deciding.set()
        assert go_on.wait(30)
        return real(*args, **kwargs)

    def deciding_on():
        try:
            decisions["decision"] = decide(vectors, name, pid, verdict=verdict)
        except Exception as exc:  # the test shows it
            decisions["decision"] = exc

    monkeypatch.setattr(A, "_decide", held)
    importing, results, waiting = _importing(monkeypatch, vectors, name)
    decision = threading.Thread(target=deciding_on, name="decision")
    decision.start()
    assert deciding.wait(30)
    importing.start()
    assert waiting.wait(30)
    importing.join(0.5)
    waited = importing.is_alive()
    go_on.set()
    decision.join(30)
    importing.join(30)
    assert waited and isinstance(decisions["decision"], dict), decisions
    log = yaml.safe_load(A.decided_path(vectors / name).read_text())
    assert [(d["proposal"], d["verdict"]) for d in log["decisions"]] == [
        (first, "accepted"),
        (pid, verdict),
    ]
    outcome = results["import"]
    if verdict == "accepted":
        assert isinstance(outcome, import_sbom.SbomImportError), outcome
        assert "changed after this import started" in str(outcome)
        model = yaml.safe_load((vectors / name).read_text())
        assert model["components"][1]["description"] == "Clarified again."  # it stands
    else:
        assert isinstance(outcome, import_sbom.ImportResult), outcome
        assert (vectors / name).read_text(encoding="utf-8") == outcome.model_text
    assert sorted(p.name for p in vectors.iterdir() if p.name.startswith(".")) == []


@pytest.mark.skipif(NO_FLOCK, reason="no flock: on Windows, run one at a time")
@pytest.mark.parametrize("change", ["none", "edited", "taken away", "put there"])
def test_a_forced_import_handed_the_lock_writes_only_over_the_model_it_found(
    vectors, monkeypatch, change
):
    # The lock's holder lets go once the import waits for it: the import then writes,
    # unless the model changed meanwhile: an edit of the same size, the model taken away,
    # or a file put where there was none when the import started.
    import fcntl

    name = "im-04-new.yaml" if change == "put there" else _imported_by_tmodel(vectors)
    path = vectors / name
    left = path.read_bytes() if path.exists() else None  # what the holder leaves there
    importing, results, waiting = _importing(monkeypatch, vectors, name)
    holder = os.open(vectors, os.O_RDONLY)  # another `tmodel accept` on the folder
    try:
        fcntl.flock(holder, fcntl.LOCK_EX)
        importing.start()
        assert waiting.wait(30)
        importing.join(0.5)
        assert importing.is_alive()  # waiting for the lock
        if change == "edited":
            edited = left.replace(b"alpine", b"Alpine", 1)
            assert len(edited) == len(left) and edited != left
            path.write_bytes(left := edited)
        elif change == "taken away":
            path.unlink()
            left = None
        elif change == "put there":
            path.write_bytes(left := b"a person's model\n")
    finally:
        os.close(holder)  # lets go: the import takes the lock
    importing.join(30)
    outcome = results["import"]
    if change == "none":
        assert isinstance(outcome, import_sbom.ImportResult), outcome
        assert path.read_text(encoding="utf-8") == outcome.model_text
    else:
        assert isinstance(outcome, import_sbom.SbomImportError), outcome
        assert "changed after this import started" in str(outcome)
        assert (path.read_bytes() if path.exists() else None) == left
    assert sorted(p.name for p in vectors.iterdir() if p.name.startswith(".")) == []


def test_a_forced_import_never_replaces_a_model_edited_while_it_built_the_new_one(
    vectors, monkeypatch
):
    # The model as it was when the import started, not when it took the lock: an edit
    # saved while the new model was being built is kept too.
    name = _imported_by_tmodel(vectors)
    path = vectors / name
    edited = path.read_bytes().replace(b"alpine", b"Alpine", 1)
    build = import_sbom.build

    def edited_meanwhile(*args, **kwargs):
        made = build(*args, **kwargs)
        path.write_bytes(edited)  # saved in an editor while the import ran
        return made

    monkeypatch.setattr(import_sbom, "build", edited_meanwhile)
    with pytest.raises(import_sbom.SbomImportError, match="changed after this import started"):
        _forced_import(vectors, name)
    assert path.read_bytes() == edited
    assert sorted(p.name for p in vectors.iterdir() if p.name.startswith(".")) == []


@pytest.mark.skipif(NO_FLOCK, reason="no flock: on Windows, run one at a time")
@pytest.mark.parametrize("change", ["pointed elsewhere", "its file edited"])
def test_a_forced_import_over_a_link_compares_the_link_as_written(vectors, monkeypatch, change):
    # --force replaces the link itself, never the file it points to, so the link is what
    # must stay as it was found: one pointed at another file (with the same text, even)
    # is refused, and one whose file a decision changed is replaced, the file kept.
    import fcntl

    _imported_by_tmodel(vectors)
    target, copy = vectors / "im-03-alpine.yaml", vectors / "im-01-elsewhere.yaml"
    copy.write_bytes(target.read_bytes())  # the same text under another name
    path = vectors / "im-05-link.yaml"
    path.symlink_to(target.name)
    importing, results, waiting = _importing(monkeypatch, vectors, path.name)
    holder = os.open(vectors, os.O_RDONLY)  # another `tmodel accept` on the folder
    try:
        fcntl.flock(holder, fcntl.LOCK_EX)
        importing.start()
        assert waiting.wait(30)
        importing.join(0.5)
        assert importing.is_alive()  # waiting for the lock
        if change == "pointed elsewhere":
            path.unlink()
            path.symlink_to(copy.name)
        else:
            edited = target.read_bytes().replace(b"alpine", b"Alpine", 1)
            target.write_bytes(edited)
    finally:
        os.close(holder)  # lets go: the import takes the lock
    importing.join(30)
    outcome = results["import"]
    if change == "pointed elsewhere":
        assert isinstance(outcome, import_sbom.SbomImportError), outcome
        assert os.readlink(path) == copy.name
    else:
        assert isinstance(outcome, import_sbom.ImportResult), outcome
        assert not path.is_symlink() and path.read_text(encoding="utf-8") == outcome.model_text
        assert target.read_bytes() == edited  # the decision's file stands
    assert sorted(p.name for p in vectors.iterdir() if p.name.startswith(".")) == []


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="a file its owner cannot read"
)
@pytest.mark.parametrize("change", ["none", "touched"])
def test_a_forced_import_compares_a_model_it_cannot_read_by_size_and_time(
    vectors, monkeypatch, change
):
    # A model the import cannot read is compared by its size and time instead, so --force
    # replaces it, as before, when nothing changes while the import runs, and refuses
    # when its time changes.
    name = _imported_by_tmodel(vectors)
    path = vectors / name
    build = import_sbom.build

    def touched_meanwhile(*args, **kwargs):
        made = build(*args, **kwargs)
        if change == "touched":
            later = path.stat().st_mtime_ns + 10**9
            os.utime(path, ns=(later, later))  # saved again, with the same size
        return made

    monkeypatch.setattr(import_sbom, "build", touched_meanwhile)
    before = path.read_bytes()
    path.chmod(0)
    try:
        if change == "none":
            result = _forced_import(vectors, name)
        else:
            with pytest.raises(
                import_sbom.SbomImportError, match="changed after this import started"
            ):
                _forced_import(vectors, name)
    finally:
        path.chmod(0o644)  # the new model keeps the old one's mode (_take_mode)
    if change == "none":
        assert path.read_text(encoding="utf-8") == result.model_text
    else:
        assert path.read_bytes() == before


@pytest.mark.parametrize("change", ["none", "edited"])
def test_a_forced_import_never_replaces_a_report_edited_while_it_ran(vectors, monkeypatch, change):
    # The review of the fix: the report --force replaces is compared too, as `tmodel
    # import-sbom --help` says; an edit to it keeps both files as they were.
    name = _imported_by_tmodel(vectors)
    model, report = vectors / name, vectors / "alpine-report.md"
    report.write_bytes(b"The report, with a person's notes.\n")
    was = model.read_bytes()
    build = import_sbom.build

    def edited_meanwhile(*args, **kwargs):
        made = build(*args, **kwargs)
        if change == "edited":
            report.write_bytes(b"The report, with a person's notes, and more.\n")
        return made

    monkeypatch.setattr(import_sbom, "build", edited_meanwhile)

    def run():
        return import_sbom.run(
            FIXTURES / "sbom-import" / "alpine-3.24.2.cdx.json",
            platform="linux/arm64/v8",
            output=model,
            report=report,
            force=True,
        )

    if change == "none":
        result = run()
        assert model.read_text(encoding="utf-8") == result.model_text
        assert report.read_text(encoding="utf-8") == result.report_text
    else:
        with pytest.raises(
            import_sbom.SbomImportError, match="alpine-report.md: changed after this import"
        ):
            run()
        assert report.read_bytes() == b"The report, with a person's notes, and more.\n"
        assert model.read_bytes() == was
    assert sorted(p.name for p in vectors.iterdir() if p.name.startswith(".")) == []


@pytest.mark.parametrize("beside", ["model", "decision log"])
def test_a_forced_import_waits_for_a_decision_that_did_not_finish_to_be_dealt_with(vectors, beside):
    # The review of the fix: as `tmodel propose` and `tmodel accept` do, a forced import
    # stops while a decision on the model left its working files: a copy there may hold
    # the model's only earlier text, which the sponsor, following `tmodel accept`'s
    # advice, would then put back over the import.
    name = _imported_by_tmodel(vectors)
    path = vectors / name
    was = path.read_bytes()
    next_to = path if beside == "model" else P.decided_path(path)  # in proposals/
    next_to.parent.mkdir(exist_ok=True)
    left = next_to.parent / f".{next_to.name}.accept-old-1"
    left.write_bytes(b"the text from before that decision\n")
    with pytest.raises(import_sbom.SbomImportError, match="did not finish") as refused:
        _forced_import(vectors, name)
    assert left.name in str(refused.value)
    assert str(refused.value).endswith("then run the import again; nothing was written")
    assert path.read_bytes() == was and left.exists()


def test_an_imported_model_is_checked_against_the_container_ci_uses(vectors, tmp_path):
    # ExampleModelProposed, as .github/workflows/schema.yml checks im- models, never a
    # wider container that would also take environments.
    name = _imported_by_tmodel(vectors)
    doc = yaml.safe_load((vectors / name).read_text())
    assert not doc.get("attack_paths")
    clarified = {
        "collection": "components",
        "id": doc["components"][0]["id"],
        "set": {"description": "Clarified."},
    }
    pid = core.propose(
        patch(
            target=name, add={"parties": PATCH["add"]["parties"]}, assertions=[], edit=[clarified]
        )
    )["proposal"]["id"]
    assert decide(vectors, name, pid, declare_sponsor="nymble")["model_changed"]
    app = model_workspace.ProjectWorkspace(schema_check=False)
    assert app.create_project(tmp_path / "Alpine", source_file=name)["container"] == (
        "ExampleModelProposed"
    )
    lab = {"id": "environment:lab", "name": "Lab"}
    with pytest.raises(
        ValueError,
        match=rf"the app would refuse {name} as it would then be \(at environments\): "
        r"ExampleModelProposed has no collection with this name",
    ):
        core.propose(patch(target=name, add={"environments": [lab]}, assertions=[], edit=[]))
    assert [p["id"] for p in P.load_proposals(vectors / name)] == []


GUI_FIXTURE = ROOT / "apps" / "desktop" / "src" / "fixtures" / "proposals-mvp-01.json"


def fixture_payload(vectors):
    """GET /proposals for mvp-01 with the example patch pending, at a fixed time."""
    from datetime import UTC, datetime

    P.propose(PATCH, vectors / THREAT, XWALK, now=datetime(2026, 11, 7, 20, 0, tzinfo=UTC))
    return core.pending_proposals({"file": THREAT})


def test_gui_fixture_matches_the_engine(vectors):
    """apps/desktop/src/fixtures/proposals-mvp-01.json is what the engine serves.
    Regenerate: python -m tests.test_propose_v2 (from engine/)."""
    assert json.loads(GUI_FIXTURE.read_text()) == fixture_payload(vectors)


if __name__ == "__main__":  # regenerate the GUI fixture
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "spec" / "vectors"
        shutil.copytree(VECTORS, d, ignore=shutil.ignore_patterns("proposals"))
        shutil.copy(ROOT / "spec" / "MAP-0001.yaml", Path(tmp) / "spec" / "MAP-0001.yaml")
        core.APPROVED_VECTOR_DIRECTORY = d
        core.CROSSWALK_FILE = Path(tmp) / "spec" / "MAP-0001.yaml"
        GUI_FIXTURE.write_text(json.dumps(fixture_payload(d), indent=2) + "\n")
