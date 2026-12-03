"""Hook v2 (DL-0046): proposals for threat models, SDL models and saved KG views,
the read-only GET /proposals route, and `tmodel accept`, the sponsor's decision."""

import copy
import errno
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
import urllib.request
from datetime import date
from pathlib import Path

import pytest
import yaml

from engine import accept as A
from engine import cli, core
from engine import propose as P
from engine.api import server

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / "spec" / "vectors"
THREAT = "mvp-01-software-doc-service.yaml"
SDL = "sdl-01-tmodel-desktop.yaml"
FIXTURES = Path(__file__).parent / "fixtures"
PATCH = yaml.safe_load((FIXTURES / "threat-patch-example.yaml").read_text())
SDL_PATCH = yaml.safe_load((FIXTURES / "sdl-patch-example.yaml").read_text())
XWALK = yaml.safe_load((ROOT / "spec" / "MAP-0001.yaml").read_text())
TODAY = date(2026, 11, 7)


@pytest.fixture
def vectors(tmp_path, monkeypatch):
    """A copy of the approved model directory, so nothing in the repo is written."""
    d = tmp_path / "spec" / "vectors"
    shutil.copytree(VECTORS, d, ignore=shutil.ignore_patterns("proposals"))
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


def test_rejecting_on_a_model_that_does_not_hold_together_blames_the_model(vectors):
    imported = _indentless(vectors)
    pid = core.propose(patch(target=imported))["proposal"]["id"]
    doc = yaml.safe_load((vectors / imported).read_text())
    doc["attack_paths"][0]["steps"] = ["attack-step:not-there"]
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
