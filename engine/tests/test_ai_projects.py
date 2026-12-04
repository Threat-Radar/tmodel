"""The desktop host's AI operations on a project's version (#302, DL-0086): generate,
save and lookup, through the real routes, with the stand-in Ollama of test_ai_paths.py,
so no model runs. The project is the synthetic imported example of the AI contract.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import threading
from http.client import HTTPResponse
from socket import create_connection

import pytest
import yaml
from test_ai_paths import (
    CATALOGS,
    CONTRACT_CATALOGS,
    EXAMPLES,
    MODEL,
    FakeOllama,
    call,
    contract_answer,
    other_answer,
)
from workspace_support import TOKEN, Clock, Tokens, fail_at, projects, snapshot

from engine import ai_paths, ai_projects, model_workspace
from engine.api import ai_routes, server
from engine.api.ai_routes import AiService, install_ai_routes
from engine.api.host_reviews import HostReviewAPI
from engine.api.server import make_server
from engine.api.workspace import install_workspace_routes
from engine.model_workspace import ProjectWorkspace
from engine.review_service import _version_summary
from engine.review_workspace import ReviewError
from engine.risk import MATRIX_ID, assess_document

GENERATE, SAVE, LOOKUP = "/ai/project/generate", "/ai/project/save", "/ai/project/lookup"
TEXT = (EXAMPLES / "imported-example.yaml").read_text(encoding="utf-8")
IDENTITY = f"party:local:{'1' * 32}:{os.getuid()}"
OP1 = "00000000-0000-4000-8000-000000000001"
OP2 = "00000000-0000-4000-8000-000000000002"
OP3 = "00000000-0000-4000-8000-000000000003"
OP4 = "00000000-0000-4000-8000-000000000004"
OP_UPPER = "0000000A-0000-4000-8000-00000000000B"  # a UUID, but not in lower case
NOW = dt.datetime(2026, 12, 3, 9, 0, tzinfo=dt.UTC)
CONTRACT = EXAMPLES / "project-contract.json"


class Engine:
    """One engine process: a project workspace, every route on, served on a free port."""

    def __init__(self, fake, *, workspace=None, ai=True, catalogs=CATALOGS, identity=False):
        self.workspace = workspace or ProjectWorkspace(
            schema_check=False, clock=Clock(), token=Tokens()
        )
        self.ai = AiService(llm=fake.llm(), catalogs=catalogs, clock=lambda: NOW) if ai else None
        review_api = (
            HostReviewAPI(self.workspace, TOKEN, IDENTITY, list_models=self.workspace.list_models)
            if identity
            else None
        )
        self.httpd = make_server("127.0.0.1", 0, review_api=review_api)
        install_workspace_routes(self.httpd, self.workspace, TOKEN)
        install_ai_routes(self.httpd, self.ai, workspace=self.workspace, host_token=TOKEN)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"

    @property
    def service(self):
        return self.httpd.RequestHandlerClass.ai_projects

    def post(self, path, body, *, token=TOKEN, headers=None, raw=None):
        sent = {**({"Authorization": f"Bearer {token}"} if token else {}), **(headers or {})}
        status, _, answer = call(self.base, path, body, headers=sent, raw=raw)
        return status, answer

    def generate(self, model_id, revision="v001", **more):
        return self.post(GENERATE, {"model_id": model_id, "revision": revision, **more})

    def save(self, model_id, text, operation=OP1, expected="v001"):
        body = {
            "model_id": model_id,
            "expected_revision": expected,
            "operation_id": operation,
            "model_text": text,
        }
        return self.post(SAVE, body)

    def lookup(self, model_id, operation=OP1, revision="v001"):
        body = {"model_id": model_id, "revision": revision, "operation_id": operation}
        return self.post(LOOKUP, body)

    def versions(self, model_id):
        return self.workspace.list_versions(model_id)["versions"]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def new_project(workspace, tmp_path, name="Project", text=TEXT):
    source = tmp_path / f"{name}.yaml"
    source.write_text(text, encoding="utf-8")
    opened = workspace.open_file(source)
    folder = projects(tmp_path) / name
    return workspace.create_project(folder, model_id=opened["model_id"])["model_id"], folder


@pytest.fixture
def fake():
    stand_in = FakeOllama()
    yield stand_in
    stand_in.close()


@pytest.fixture
def engine(fake):
    running = Engine(fake)
    yield running
    running.close()


@pytest.fixture
def project(engine, tmp_path):
    return new_project(engine.workspace, tmp_path)


def committed(model_id, operation, source, version):
    return {
        "status": "committed",
        "confirmation": {
            "source": {"projectId": model_id, "revision": source},
            "operationId": operation,
            "revision": version,
        },
    }


def app_reads(answer, model_id, revision, operation):
    """What the app's parseProposalSaveOutcome (#305's ai-persistence.ts) makes of it."""
    source = {"projectId": model_id, "revision": revision}
    if (
        answer.get("status") == "not_committed"
        and answer.get("source") == source
        and answer.get("operationId") == operation
    ):
        return "not_committed"
    saved = answer.get("confirmation") or {}
    if (
        answer.get("status") == "committed"
        and saved.get("source") == source
        and saved.get("operationId") == operation
        and isinstance(saved.get("revision"), str)
        and re.fullmatch(r"v\d{3,}", saved["revision"])
        and int(saved["revision"][1:]) > int(revision[1:])
    ):
        return "committed"
    return "unknown"


# generate --------------------------------------------------------------------------------


def test_generate_drafts_the_projects_current_version_read_by_the_engine(engine, project, fake):
    model_id, _ = project
    status, answer = engine.generate(model_id, max_paths=2)
    assert status == 200
    assert answer["source"] == {"model_id": model_id, "revision": "v001"}
    assert answer["summary"] == {"threat_instances": 2, "attack_steps": 4, "attack_paths": 2}
    assert answer["generated_by"]["model"] == MODEL and answer["generated_by"]["attempts"] == 1
    drafted = yaml.safe_load(answer["model_text"])
    for name, items in yaml.safe_load(TEXT).items():  # the version, with the proposals after
        assert drafted[name][: len(items)] == items, name
    assert len(fake.requests) == 1  # one prompt, from the version's text


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"token": None}, 403, "permission_denied"),
        ({"token": "x" * 48}, 403, "permission_denied"),
        ({"headers": {"Origin": "tauri://localhost"}}, 403, "permission_denied"),
        ({"headers": {"Origin": "https://attacker.example"}}, 403, "permission_denied"),
        ({"body": {"model_id": "project:" + "0" * 32}}, 403, "permission_denied"),
        ({"body": {"revision": "v002"}}, 422, "validation_error"),
        ({"body": {"revision": ""}}, 422, "validation_error"),
        ({"body": {"model_id": 7}}, 422, "validation_error"),
        ({"body": {"max_paths": "2"}}, 422, "validation_error"),
        ({"body": {"max_paths": True}}, 422, "validation_error"),
        ({"body": {"max_paths": 11}}, 422, "validation_error"),
        ({"body": {"model_text": TEXT}}, 422, "validation_error"),
        ({"raw": b'{"model_id": "a", "model_id": "b", "revision": "v001"}'}, 422, None),
        ({"raw": b'{"model_id": NaN, "revision": "v001"}'}, 422, None),
        ({"raw": b"[]"}, 422, None),
        ({"raw": b"{" + b" " * ai_routes.SMALL_BODY + b"}"}, 422, None),
    ],
)
def test_generate_refuses_before_any_prompt(engine, project, fake, change, status, code):
    model_id, _ = project
    body = {"model_id": model_id, "revision": "v001", **change.get("body", {})}
    raw = change.get("raw")
    token = change.get("token", TOKEN)
    sent = {**({"Authorization": f"Bearer {token}"} if token else {}), **change.get("headers", {})}
    got, headers, answer = call(engine.base, GENERATE, None if raw else body, headers=sent, raw=raw)
    assert (got, answer["error"]["code"]) == (status, code or "validation_error")
    assert fake.requests == []  # the local model was never asked
    assert "Access-Control-Allow-Origin" not in headers  # no page may read even a refusal


def test_generate_refuses_a_read_only_file_and_a_version_that_is_not_current(
    engine, project, tmp_path, fake
):
    model_id, _ = project
    source = tmp_path / "loose.yaml"
    source.write_text(TEXT, encoding="utf-8")
    file_id = engine.workspace.open_file(source)["model_id"]
    file_revision = engine.workspace.list_versions(file_id)["current_revision"]
    status, answer = engine.generate(file_id, file_revision)
    assert (status, answer["error"]["code"]) == (422, "validation_error")
    assert "read-only" in answer["error"]["message"]
    document = engine.workspace.read(model_id, "v001").document
    engine.workspace.save_version(model_id, "v001", document, "A person's change")
    status, answer = engine.generate(model_id, "v001")
    assert (status, answer["error"]["code"]) == (422, "validation_error")
    assert "current version, v002" in answer["error"]["message"]
    assert fake.requests == []


def test_the_project_routes_are_off_without_ai_or_projects(fake, tmp_path):
    workspace = ProjectWorkspace(schema_check=False, clock=Clock(), token=Tokens())
    model_id, _ = new_project(workspace, tmp_path)
    off = Engine(fake, workspace=workspace, ai=False)
    bare = make_server("127.0.0.1", 0)
    install_ai_routes(bare, AiService(llm=fake.llm(), catalogs=CATALOGS))  # no projects
    threading.Thread(target=bare.serve_forever, daemon=True).start()
    try:
        for base in (off.base, f"http://127.0.0.1:{bare.server_address[1]}"):
            for path in (GENERATE, SAVE, LOOKUP):
                body = {"model_id": model_id, "revision": "v001"}
                headers = {"Authorization": f"Bearer {TOKEN}"}
                status, _, answer = call(base, path, body, headers=headers)
                assert (status, answer["error"]["code"]) == (503, "not_enabled")
        assert not off.httpd.RequestHandlerClass.ai_operations
        assert not bare.RequestHandlerClass.ai_operations
    finally:
        off.close()
        bare.shutdown()
        bare.server_close()
    with pytest.raises(ValueError, match="host token"):  # projects without the secret
        install_ai_routes(make_server("127.0.0.1", 0), off.ai or AiService(), workspace=workspace)


def test_generate_is_busy_while_another_draft_runs(engine, project, fake):
    model_id, _ = project
    engine.ai.lock.acquire()
    try:
        status, answer = engine.generate(model_id)
    finally:
        engine.ai.lock.release()
    assert (status, answer["error"]["code"]) == (503, "busy")
    assert fake.requests == []


class Seconds:
    """A monotonic clock that moves only when a test moves it."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_a_project_draft_stops_ten_seconds_before_the_app_gives_up(engine, project, monkeypatch):
    model_id, _ = project
    engine.service.monotonic = Seconds()  # no time passes
    limits = []
    real = ai_routes.draft

    def timed(*args, **kwargs):
        limits.append(kwargs["seconds"])
        return real(*args, **kwargs)

    monkeypatch.setattr(ai_routes, "draft", timed)
    assert engine.generate(model_id)[0] == 200
    assert call(engine.base, "/ai/attack-paths", {"model_text": TEXT})[0] == 200
    assert limits == [ai_projects.PROJECT_DRAFT_SECONDS, ai_paths.DRAFT_SECONDS]
    # #305's GENERATION_TIMEOUT_MS is five minutes, counted before the host's socket opens.
    assert ai_projects.PROJECT_DRAFT_SECONDS == 5 * 60 - 10


def test_the_deadline_counts_the_whole_operation_from_the_requests_arrival(
    engine, project, fake, monkeypatch
):
    # kriishnaa-18's review of #309: reading the body and the version came before the
    # draft's 290 seconds started, and an answer built after them was still given out.
    model_id, folder = project
    clock = engine.service.monotonic = Seconds()
    spent = {"body": 20.0, "read": 30.0, "draft": 0.0}
    body = ai_routes.AiRoutes._ai_body
    read = engine.workspace.current_version_text
    draft = engine.ai.draft_answer
    limits, texts = [], []

    def slow_body(self, *args, **kwargs):
        clock.now += spent["body"]
        return body(self, *args, **kwargs)

    def slow_read(*args, **kwargs):
        clock.now += spent["read"]
        return read(*args, **kwargs)

    def slow_draft(text, paths, *, seconds):
        limits.append(seconds)
        answer = draft(text, paths, seconds=seconds)
        texts.append(answer["model_text"])
        clock.now += spent["draft"]
        return answer

    monkeypatch.setattr(ai_routes.AiRoutes, "_ai_body", slow_body)
    monkeypatch.setattr(engine.workspace, "current_version_text", slow_read)
    monkeypatch.setattr(engine.ai, "draft_answer", slow_draft)
    assert engine.generate(model_id)[0] == 200
    assert limits == [ai_projects.PROJECT_DRAFT_SECONDS - 50]  # what the reads left

    spent["read"] = ai_projects.PROJECT_DRAFT_SECONDS - 20  # the reads took all of it
    asked = len(fake.requests)
    status, answer = engine.generate(model_id)
    assert (status, answer["error"]["code"]) == (504, "generation_timeout")
    assert answer["error"]["message"] == "The draft did not finish within 290 s."
    assert len(fake.requests) == asked and len(limits) == 1  # no prompt was sent

    spent["read"], spent["draft"] = 30.0, ai_projects.PROJECT_DRAFT_SECONDS - 49
    fake.answers = [other_answer]  # a draft unlike the one given out above
    status, answer = engine.generate(model_id)  # drafted, but done one second too late
    assert (status, answer["error"]["code"]) == (504, "generation_timeout")
    assert len(limits) == 2 and texts[-1] != texts[0]
    before = snapshot(folder)
    status, answer = engine.save(model_id, texts[-1])  # never given out, so never saved
    assert (status, answer["error"]["code"]) == (403, "permission_denied")
    assert snapshot(folder) == before


def test_other_methods_and_the_preflight_are_refused_without_cors(engine, project):
    status, _, answer = call(engine.base, GENERATE, method="GET")
    assert (status, answer["error"]["code"]) == (404, "not_found")
    app = {"Origin": "tauri://localhost"}
    asked = {**app, "Access-Control-Request-Method": "POST"}
    body = {"model_id": project[0], "revision": "v001", "operation_id": OP1}
    for path in (GENERATE, SAVE, LOOKUP):
        for method, headers, expected in (
            ("OPTIONS", asked, (403, "permission_denied")),
            ("GET", app, (404, "not_found")),
            ("POST", {**app, **bearer()}, (403, "permission_denied")),
        ):
            sent = body if method == "POST" else None
            status, got, answer = call(engine.base, path, sent, method=method, headers=headers)
            assert (status, answer["error"]["code"]) == expected, (path, method)
            assert not {"Access-Control-Allow-Origin", "Access-Control-Allow-Methods"} & set(got)
    status, got, _ = call(engine.base, "/ai/status", headers=app)  # the app's routes keep it
    assert status == 200 and got["Access-Control-Allow-Origin"] == "tauri://localhost"


# save ------------------------------------------------------------------------------------


def test_save_makes_the_issued_draft_the_next_version_and_records_the_save(
    engine, project, tmp_path
):
    model_id, folder = project
    before = snapshot(folder)
    _, draft = engine.generate(model_id)
    status, answer = engine.save(model_id, draft["model_text"])
    assert (status, answer) == (200, committed(model_id, OP1, "v001", "v002"))
    assert app_reads(answer, model_id, "v001", OP1) == "committed"
    first, second = engine.versions(model_id)
    digest = hashlib.sha256(draft["model_text"].encode("utf-8")).hexdigest()
    assert second["parent_version"] == "v001" and second["number"] == 2
    assert second["ai_draft"] == {
        "operation_id": OP1,
        "sha256": digest,
        "generated_by": draft["generated_by"],
    }
    assert (
        second["description"] == f"AI draft: 2 proposed attack paths by {MODEL}, not yet reviewed"
    )
    saved = engine.workspace.read(model_id, "v002").document
    assert saved == yaml.safe_load(draft["model_text"])  # the draft, exactly, as a document
    risk = assess_document(saved, matrix=MATRIX_ID)  # the summary a review save writes
    assert second["summary"] == _version_summary(risk) and second["summary"]["assessments"]
    assert "ai_draft" not in first
    after = snapshot(folder)  # original.yaml and v001 kept, byte for byte
    assert {k: v for k, v in after.items() if k in before and k != "project.json"} == {
        k: v for k, v in before.items() if k != "project.json"
    }
    status, _, listed = call(
        engine.base, f"/workspace/versions?model_id={model_id}", headers=bearer()
    )
    assert status == 200 and listed["versions"][1]["ai_draft"]["operation_id"] == OP1


def bearer():
    return {"Authorization": f"Bearer {TOKEN}"}


def test_saving_again_with_the_same_operation_id_never_makes_a_second_version(engine, project):
    model_id, folder = project
    _, draft = engine.generate(model_id)
    first = engine.save(model_id, draft["model_text"])
    after_first = snapshot(folder)
    assert engine.save(model_id, draft["model_text"]) == first  # the answer was lost: again
    assert snapshot(folder) == after_first and len(engine.versions(model_id)) == 2
    status, answer = engine.save(model_id, draft["model_text"], operation=OP2)
    # Used up, and from an older version: a conflict, so the app reloads and drafts again
    # (kriishnaa-18's review of #309: it was a refusal, which the app cannot act on).
    assert (status, answer["error"]["code"]) == (409, "revision_conflict")
    assert answer["error"]["current_revision"] == "v002"
    assert snapshot(folder) == after_first


def test_save_takes_only_a_draft_this_engine_made_for_that_version(engine, project, fake):
    model_id, folder = project
    before = snapshot(folder)
    status, answer = engine.save(model_id, TEXT)  # the version itself, never drafted
    assert (status, answer["error"]["code"]) == (403, "permission_denied")
    _, draft = engine.generate(model_id)
    tampered = draft["model_text"].replace("Exhaust", "Exhaustz", 1)
    assert tampered != draft["model_text"]
    status, answer = engine.save(model_id, tampered, operation=OP2)
    assert (status, answer["error"]["code"]) == (403, "permission_denied")
    restarted = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    try:  # an engine that did not draft it: after a restart, generate again
        restarted.workspace.open_project(folder)
        status, answer = restarted.save(model_id, draft["model_text"])
        assert (status, answer["error"]["code"]) == (403, "permission_denied")
    finally:
        restarted.close()
    assert snapshot(folder) == before
    # A draft for v001 is no draft for v002, even once v002 is the current version.
    document = engine.workspace.read(model_id, "v001").document
    engine.workspace.save_version(model_id, "v001", document, "A person's change")
    status, answer = engine.save(model_id, draft["model_text"], operation=OP3, expected="v002")
    assert (status, answer["error"]["code"]) == (403, "permission_denied")  # issued for v001
    assert len(engine.versions(model_id)) == 2


def test_a_draft_from_an_older_version_is_a_conflict(engine, project):
    model_id, folder = project
    _, draft = engine.generate(model_id)
    document = engine.workspace.read(model_id, "v001").document
    engine.workspace.save_version(model_id, "v001", document, "A person's change")
    before = snapshot(folder)
    status, answer = engine.save(model_id, draft["model_text"])
    assert (status, answer["error"]["code"]) == (409, "revision_conflict")
    assert answer["error"]["current_revision"] == "v002"
    assert snapshot(folder) == before


def test_a_version_put_back_with_other_content_is_a_conflict(engine, project):
    model_id, folder = project
    document = engine.workspace.read(model_id, "v001").document
    engine.workspace.save_version(model_id, "v001", document, "A person's change")
    _, draft = engine.generate(model_id, "v002")
    # The folder is put back from a copy whose v002 has other content under that label.
    put_back_from_a_copy(folder)
    before = snapshot(folder)
    status, answer = engine.save(model_id, draft["model_text"], expected="v002")
    assert (status, answer["error"]["code"]) == (409, "revision_conflict")
    assert answer["error"]["current_revision"] == "v002"
    assert snapshot(folder) == before


def put_back_from_a_copy(folder, label="v002"):
    """Give version `label` other content, project.json's digest for it included, as a
    folder put back from another copy would."""
    version = folder / "versions" / f"{label}.yaml"
    changed = version.read_bytes() + b"# from another copy\n"
    version.write_bytes(changed)
    path = folder / "project.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["versions"][int(label[1:]) - 1]["sha256"] = hashlib.sha256(changed).hexdigest()
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")


def test_a_version_put_back_while_the_save_runs_is_a_conflict(engine, project, monkeypatch):
    # kriishnaa-18's review of #309: the source's digest was compared once, before the
    # project's lock; it is compared again under it.
    model_id, folder = project
    document = engine.workspace.read(model_id, "v001").document
    engine.workspace.save_version(model_id, "v001", document, "A person's change")
    _, draft = engine.generate(model_id, "v002")
    checked, calls = engine.workspace._checked, []

    def put_back_meanwhile(*args, **kwargs):  # after the first checks, before the lock
        data = checked(*args, **kwargs)
        calls.append(1)
        put_back_from_a_copy(folder)
        return data

    monkeypatch.setattr(engine.workspace, "_checked", put_back_meanwhile)
    status, answer = engine.save(model_id, draft["model_text"], expected="v002")
    assert calls == [1]
    assert (status, answer["error"]["code"]) == (409, "revision_conflict")
    assert answer["error"]["current_revision"] == "v002"
    assert len(engine.versions(model_id)) == 2


def test_a_version_file_changed_outside_the_app_is_never_saved_from(engine, project):
    # kriishnaa-18's review of #309: the save trusted project.json's digest for the
    # draft's source and never read the file, so a source changed on disk was missed.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    source = folder / "versions" / "v001.yaml"
    source.write_bytes(source.read_bytes() + b"# changed outside the app\n")
    before = snapshot(folder)
    status, answer = engine.save(model_id, draft["model_text"])
    assert (status, answer["error"]["code"]) == (404, "not_found")
    assert "outside the app" in answer["error"]["message"]
    assert snapshot(folder) == before
    source.unlink()  # or gone, as a sync tool might do
    status, answer = engine.save(model_id, draft["model_text"], OP2)
    assert (status, answer["error"]["code"]) == (404, "not_found")
    assert len(engine.versions(model_id)) == 1


def test_a_draft_for_an_older_version_is_a_conflict_after_a_restart_too(engine, project, fake):
    # kriishnaa-18's review of #309: a draft the engine no longer remembered was refused
    # before its version was compared, so the app could not tell it to reload.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    document = engine.workspace.read(model_id, "v001").document
    engine.workspace.save_version(model_id, "v001", document, "A person's change")
    restarted = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    try:
        restarted.workspace.open_project(folder)
        status, answer = restarted.save(model_id, draft["model_text"])
        assert (status, answer["error"]["code"]) == (409, "revision_conflict")
        assert answer["error"]["current_revision"] == "v002"
    finally:
        restarted.close()


def test_a_save_stopped_before_its_commit_point_never_stops_the_next_one(engine, project):
    # kriishnaa-18's review of #309: a save stopped before its commit point (the engine
    # killed, the Mac's power cut) left a versions/v002.yaml that project.json does not
    # list, and every later save of the project was refused.
    model_id, folder = project
    left = folder / "versions" / "v002.yaml"
    left.write_bytes(b"left by a save that never committed\n")
    (folder / "versions" / ".v002.yaml.saving").touch()  # its mark, which it never removed
    _, draft = engine.generate(model_id)
    status, answer = engine.save(model_id, draft["model_text"])
    assert (status, answer) == (200, committed(model_id, OP1, "v001", "v002"))
    aside = [p for p in (folder / "versions").iterdir() if p.name.endswith(".interrupted")]
    assert [p.read_bytes() for p in aside] == [b"left by a save that never committed\n"]
    assert re.fullmatch(r"\.v002\.yaml\.[0-9a-f]{16}\.interrupted", aside[0].name)
    saved = engine.workspace.read(model_id, "v002").document
    assert saved == yaml.safe_load(draft["model_text"])


def test_one_operation_id_saves_one_draft_only(engine, project, fake):
    model_id, folder = project
    _, draft = engine.generate(model_id)
    assert engine.save(model_id, draft["model_text"])[0] == 200
    fake.answers = [other_answer]
    _, second = engine.generate(model_id, "v002")
    before = snapshot(folder)
    status, answer = engine.save(model_id, second["model_text"], expected="v002")  # OP1 again
    assert (status, answer["error"]["code"]) == (422, "validation_error")
    assert answer["error"]["fields"][0]["field"] == "operation_id"
    assert snapshot(folder) == before
    assert engine.save(model_id, second["model_text"], OP2, "v002")[1] == committed(
        model_id, OP2, "v002", "v003"
    )


def test_a_refused_request_never_unsettles_a_saved_operation(engine, project, monkeypatch):
    model_id, _ = project
    _, draft = engine.generate(model_id)
    first = engine.save(model_id, draft["model_text"])
    assert first == (200, committed(model_id, OP1, "v001", "v002"))
    for text, expected in (
        (draft["model_text"] + "\n# changed\n", "v001"),
        (draft["model_text"], "v002"),
    ):
        status, answer = engine.save(model_id, text, expected=expected)  # another draft or source
        assert (status, answer["error"]["fields"][0]["field"]) == (422, "operation_id")

    def unreadable(*args):
        raise ReviewError("workspace_failure", "The project folder could not be read.")

    with monkeypatch.context() as patch:
        patch.setattr(engine.workspace, "saved_ai_draft", unreadable)
        status, answer = engine.save(model_id, draft["model_text"])  # it cannot tell
        assert (status, answer["error"]["code"]) == (503, "workspace_failure")
    assert engine.save(model_id, draft["model_text"]) == first  # the same answer, still
    assert engine.lookup(model_id) == first
    assert len(engine.versions(model_id)) == 2


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"operation_id": OP_UPPER}, "operation_id"),
        ({"operation_id": "op-1"}, "operation_id"),
        ({"operation_id": 1}, "operation_id"),
        ({"model_text": ""}, "model_text"),
        ({"model_text": " \n"}, "model_text"),
        ({"model_text": "\ud800"}, "model_text"),
        ({"expected_revision": None}, "expected_revision"),
        ({"colour": "red"}, "colour"),
    ],
)
def test_save_refuses_a_malformed_request(engine, project, change, field):
    model_id, folder = project
    before = snapshot(folder)
    body = {
        "model_id": model_id,
        "expected_revision": "v001",
        "operation_id": OP1,
        "model_text": TEXT,
        **change,
    }
    status, answer = engine.post(SAVE, body)
    assert (status, answer["error"]["code"]) == (422, "validation_error")
    assert answer["error"]["fields"][0]["field"] == field
    assert snapshot(folder) == before


def test_save_refuses_text_larger_than_a_version_and_a_body_over_the_limit(
    engine, project, monkeypatch
):
    model_id, _ = project
    monkeypatch.setattr(ai_projects, "MAX_DRAFT_BYTES", 10)
    status, answer = engine.save(model_id, "a: 12345678901")
    assert (status, answer["error"]["fields"][0]["field"]) == (422, "model_text")
    monkeypatch.setattr(ai_routes, "SAVE_BODY", 100)
    status, answer = engine.save(model_id, "a: " + "x" * 200)
    assert (status, answer["error"]["code"]) == (422, "validation_error")
    assert "at most 100 bytes" in answer["error"]["message"]


# lookup ----------------------------------------------------------------------------------


def test_lookup_finds_the_save_after_later_versions_and_after_a_restart(engine, project, fake):
    model_id, folder = project
    _, draft = engine.generate(model_id)
    engine.save(model_id, draft["model_text"])
    document = engine.workspace.read(model_id, "v002").document
    engine.workspace.save_version(model_id, "v002", document, "A person's review")
    status, answer = engine.lookup(model_id)
    assert (status, answer) == (200, committed(model_id, OP1, "v001", "v002"))
    assert app_reads(answer, model_id, "v001", OP1) == "committed"
    restarted = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    try:
        restarted.workspace.open_project(folder)
        assert restarted.lookup(model_id) == (200, answer)
    finally:
        restarted.close()


def test_not_saved_is_final_even_for_a_save_still_on_its_way(engine, project):
    model_id, folder = project
    status, answer = engine.lookup(model_id, OP2)
    assert (status, answer) == (
        200,
        {
            "status": "not_committed",
            "source": {"projectId": model_id, "revision": "v001"},
            "operationId": OP2,
        },
    )
    assert app_reads(answer, model_id, "v001", OP2) == "not_committed"
    _, draft = engine.generate(model_id)
    before = snapshot(folder)
    status, refused = engine.save(model_id, draft["model_text"], OP2)  # arrives after it
    assert (status, refused["error"]["fields"][0]["field"]) == (422, "operation_id")
    assert snapshot(folder) == before
    assert engine.lookup(model_id, OP2) == (200, answer)
    assert engine.save(model_id, draft["model_text"], OP3)[1] == committed(
        model_id, OP3, "v001", "v002"
    )  # a new operation saves the same draft


def test_not_saved_stays_final_after_a_restart_and_in_another_engine(engine, project, fake):
    # kriishnaa-18's review of #309: "not saved" was remembered in memory only, so a
    # restarted engine, or a second one on the same folder, could still save the operation.
    model_id, folder = project
    assert engine.lookup(model_id, OP2)[1]["status"] == "not_committed"
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    try:
        other.workspace.open_project(folder)
        assert other.lookup(model_id, OP3)[1]["status"] == "not_committed"
        _, draft = engine.generate(model_id)
        before = snapshot(folder)
        for operation in (OP2, OP3):  # OP3 was looked up in the other engine
            status, answer = engine.save(model_id, draft["model_text"], operation)
            assert (status, answer["error"]["fields"][0]["field"]) == (422, "operation_id")
        _, drafted = other.generate(model_id)  # as after a restart: its own draft
        status, answer = other.save(model_id, drafted["model_text"], OP2)
        assert (status, answer["error"]["fields"][0]["field"]) == (422, "operation_id")
        assert snapshot(folder) == before
        assert other.lookup(model_id, OP2)[1]["status"] == "not_committed"
        assert engine.lookup(model_id, OP3)[1]["status"] == "not_committed"
        assert snapshot(folder) == before  # an answer recorded once, then read
    finally:
        other.close()
    listed = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    assert listed["ai_not_saved"] == [OP2, OP3]
    assert len(engine.versions(model_id)) == 1


def test_a_lookup_just_before_the_save_takes_the_lock_stops_it(engine, project, fake, monkeypatch):
    # A save checks the id before the project's lock and again under it, from project.json
    # read there: another engine's lookup between the two is final, and the save then
    # refuses the id (the review of kriishnaa-18's fixes: no test held this).
    model_id, folder = project
    _, draft = engine.generate(model_id)
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    lock, answers = engine.workspace._lock, []

    def lookup_first(model):  # after the save's first checks, before its lock
        if not answers:
            answers.append(other.lookup(model_id, OP1))
        return lock(model)

    try:
        other.workspace.open_project(folder)
        monkeypatch.setattr(engine.workspace, "_lock", lookup_first)
        status, answer = engine.save(model_id, draft["model_text"])
    finally:
        other.close()
    assert answers[0][1]["status"] == "not_committed"
    assert (status, answer["error"]["fields"][0]["field"]) == (422, "operation_id")
    project_json = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    assert project_json["ai_not_saved"] == [OP1]
    assert len(project_json["versions"]) == 1
    assert engine.lookup(model_id, OP1)[1]["status"] == "not_committed"


@pytest.mark.skipif(model_workspace.fcntl is None, reason="no flock on this platform")
def test_a_lookup_waits_for_the_lock_another_process_holds(engine, project, monkeypatch):
    # Engines in two processes share no thread lock: the flock on versions/ orders them.
    import fcntl

    model_id, folder = project
    monkeypatch.setattr(model_workspace, "LOCK_TIMEOUT_S", 0.2)
    held = os.open(folder / "versions", os.O_RDONLY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)  # what another engine holds while it saves
        before = snapshot(folder)
        status, answer = engine.lookup(model_id, OP1)
        assert (status, answer["error"]["code"]) == (503, "save_failure")
        assert snapshot(folder) == before  # nothing recorded
    finally:
        os.close(held)
    assert engine.lookup(model_id, OP1)[1]["status"] == "not_committed"


def test_a_source_changed_just_before_the_save_takes_the_lock_is_never_saved_from(
    engine, project, monkeypatch
):
    # The source file's bytes are read under the project's lock, not before it.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    lock, changed = engine.workspace._lock, []

    def change_first(model):
        if not changed:
            source = folder / "versions" / "v001.yaml"
            source.write_bytes(source.read_bytes() + b"# changed outside the app\n")
            changed.append(source)
        return lock(model)

    monkeypatch.setattr(engine.workspace, "_lock", change_first)
    status, answer = engine.save(model_id, draft["model_text"])
    assert changed and (status, answer["error"]["code"]) == (404, "not_found")
    project_json = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    assert len(project_json["versions"]) == 1


def test_an_answer_built_past_the_deadline_is_never_given_out(engine, project, monkeypatch):
    # The deadline is checked last, after the answer is built.
    model_id, _ = project
    clock = engine.service.monotonic = Seconds()
    draft, texts = engine.ai.draft_answer, []

    def drafted(text, paths, *, seconds):
        answer = draft(text, paths, seconds=seconds)
        texts.append(answer["model_text"])
        return answer

    class SlowJson:  # building the answer takes the rest of the time, and a second more
        def __getattr__(self, name):
            return getattr(json, name)

        def dumps(self, *args, **kwargs):
            clock.now += ai_projects.PROJECT_DRAFT_SECONDS + 1
            return json.dumps(*args, **kwargs)

    monkeypatch.setattr(engine.ai, "draft_answer", drafted)
    monkeypatch.setattr(ai_projects, "json", SlowJson())
    status, answer = engine.generate(model_id)
    assert (status, answer["error"]["code"]) == (504, "generation_timeout")
    monkeypatch.setattr(ai_projects, "json", json)
    status, answer = engine.save(model_id, texts[0])  # it was never given out
    assert (status, answer["error"]["code"]) == (403, "permission_denied")


def test_a_lookup_that_would_damage_project_json_records_nothing(engine, project, monkeypatch):
    model_id, folder = project
    valid = model_workspace._valid_project
    monkeypatch.setattr(
        model_workspace, "_valid_project", lambda p: valid(p) and not p.get("ai_not_saved")
    )
    before = snapshot(folder)
    status, answer = engine.lookup(model_id, OP1)
    assert (status, answer["error"]["code"]) == (503, "workspace_failure")
    assert snapshot(folder) == before


def test_a_lookup_waits_for_a_save_another_engine_is_making(engine, project, fake, monkeypatch):
    # The answer is decided under the project's lock, the lock every engine's saves take,
    # so one engine never says "not saved" while another engine's save goes on to commit.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    entered, release = threading.Event(), threading.Event()
    put = model_workspace._put

    def slow_put(path, data, *, replace):
        if path.name == "v002.yaml":  # the save holds the project's lock here
            entered.set()
            release.wait(10)
        return put(path, data, replace=replace)

    monkeypatch.setattr(model_workspace, "_put", slow_put)
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    saved, looked = [], []
    saving = threading.Thread(
        target=lambda: saved.append(engine.save(model_id, draft["model_text"]))
    )
    looking = threading.Thread(target=lambda: looked.append(other.lookup(model_id)))
    try:
        other.workspace.open_project(folder)
        saving.start()
        assert entered.wait(10)
        looking.start()
        looking.join(0.5)
        assert not looked  # it waits for the lock
    finally:
        release.set()
        saving.join(10)
        if looking.is_alive() or looked:
            looking.join(10)
        other.close()
    assert saved == [(200, committed(model_id, OP1, "v001", "v002"))]
    assert looked == [(200, committed(model_id, OP1, "v001", "v002"))]


def meanwhile(monkeypatch, workspace, step, action):
    """Once the first call of `workspace.step` has read, `action` runs, before the caller
    goes on with what it read: what another engine process does between two steps of
    this one. Returns the list that gets `action`'s answer."""
    read, done = getattr(workspace, step), []

    def read_then_act(*args):
        seen = read(*args)
        if not done:
            done.append(action())
        return seen

    monkeypatch.setattr(workspace, step, read_then_act)
    return done


@pytest.mark.parametrize(
    ("drafted", "step"),
    [(True, "saved_ai_draft"), (False, "list_versions")],
    ids=["409-after-its-id-check", "403-after-its-version-check"],
)
def test_a_save_another_engine_made_of_the_operation_meanwhile_is_the_answer(
    engine, project, fake, monkeypatch, drafted, step
):
    # kriishnaa-18's re-review of #309: two engine processes given the same save (operation
    # id, version and draft) answered differently: one saved v002, the other said 409
    # revision_conflict, which the app takes as final and never looks up. In the same gap,
    # an engine that did not draft the text said 403. Now project.json is read again before
    # a refusal, and a version that holds the operation is the answer.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    try:
        other.workspace.open_project(folder)
        if drafted:  # the same draft from the same version, in both engines
            assert other.generate(model_id)[1]["model_text"] == draft["model_text"]
        made = meanwhile(
            monkeypatch, other.workspace, step, lambda: engine.save(model_id, draft["model_text"])
        )
        answer = other.save(model_id, draft["model_text"])
    finally:
        other.close()
    saved = (200, committed(model_id, OP1, "v001", "v002"))
    assert made == [saved] and answer == saved
    assert app_reads(answer[1], model_id, "v001", OP1) == "committed"
    assert len(engine.versions(model_id)) == 2  # one operation, one version
    assert engine.lookup(model_id) == saved


@pytest.mark.parametrize("change", ["another operation", "another draft", "another version"])
def test_a_refusal_stands_unless_a_version_holds_its_operation_and_draft(
    engine, project, fake, monkeypatch, change
):
    # What another engine saved meanwhile is the answer only for the same operation, draft
    # and version: a version another operation made is still a conflict, and an operation
    # id that saved another draft, or a draft for another version, is refused, as when a
    # request is repeated.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    try:
        other.workspace.open_project(folder)
        if change == "another draft":
            fake.answers = [other_answer]
        _, drafted = other.generate(model_id)
        assert (drafted["model_text"] != draft["model_text"]) == (change == "another draft")
        operation = OP2 if change == "another operation" else OP1
        made = meanwhile(
            monkeypatch,
            other.workspace,
            "saved_ai_draft",
            lambda: (engine.save(model_id, draft["model_text"], operation), snapshot(folder)),
        )
        expected = "v002" if change == "another version" else "v001"  # v002: made meanwhile
        status, answer = other.save(model_id, drafted["model_text"], expected=expected)  # OP1
    finally:
        other.close()
    assert made[0][0] == (200, committed(model_id, operation, "v001", "v002"))
    assert snapshot(folder) == made[0][1]  # the refused request wrote nothing
    if change == "another operation":
        assert (status, answer["error"]["code"]) == (409, "revision_conflict")
        assert answer["error"]["current_revision"] == "v002"
    else:
        assert (status, answer["error"]["code"]) == (422, "validation_error")
        assert answer["error"]["fields"][0]["field"] == "operation_id"


@pytest.mark.parametrize(
    "failure",
    [ReviewError("workspace_failure", "The project folder could not be read."), OSError(5)],
    ids=["refused", "unexpected"],
)
def test_a_refusal_stands_when_project_json_cannot_say_whether_a_version_holds_it(
    engine, project, monkeypatch, failure
):
    # The read before a refusal looks for a version. Where it fails, a refusal for this
    # engine's own reason stands as the request met it (here, it never drafted the text);
    # a conflict, which another engine's save of the operation may have caused, is unknown
    # instead (below).
    model_id, folder = project
    read, calls = engine.workspace.saved_ai_draft, []

    def unreadable_after_the_first(*args):
        calls.append(args)
        if len(calls) > 1:
            raise failure
        return read(*args)

    monkeypatch.setattr(engine.workspace, "saved_ai_draft", unreadable_after_the_first)
    before = snapshot(folder)
    status, answer = engine.save(model_id, TEXT)
    assert (status, answer["error"]["code"]) == (403, "permission_denied")
    assert len(calls) == 2 and snapshot(folder) == before


@pytest.mark.parametrize("whose", ["this operation's", "another operation's"])
@pytest.mark.parametrize(
    "failure",
    [ReviewError("workspace_failure", "The project folder could not be read."), OSError(5)],
    ids=["refused", "unexpected"],
)
def test_a_conflict_project_json_cannot_be_read_again_to_explain_is_unknown(
    engine, project, fake, monkeypatch, whose, failure
):
    # The review of the fix: the newer version may be this operation's, saved by another
    # engine, and only project.json tells. Where it cannot be read again, a 409 would be
    # final for the app either way, so the answer is unknown, and lookup tells.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    operation = OP1 if whose == "this operation's" else OP2
    calls, made = [], []
    try:
        other.workspace.open_project(folder)
        assert other.generate(model_id)[1]["model_text"] == draft["model_text"]
        read = other.workspace.saved_ai_draft

        def reads_once_then_fails(*args):  # the other engine's save lands after the first
            calls.append(args)
            if len(calls) > 1:
                raise failure
            seen = read(*args)
            made.append((engine.save(model_id, draft["model_text"], operation), snapshot(folder)))
            return seen

        monkeypatch.setattr(other.workspace, "saved_ai_draft", reads_once_then_fails)
        status, answer = other.save(model_id, draft["model_text"])  # OP1
    finally:
        other.close()
    assert made[0][0] == (200, committed(model_id, operation, "v001", "v002"))
    assert (status, answer["status"]) == (200, "unknown")
    assert app_reads(answer, model_id, "v001", OP1) == "unknown"
    assert len(calls) == 2 and snapshot(folder) == made[0][1]  # it wrote nothing
    if operation == OP1:
        assert engine.lookup(model_id) == made[0][0]
    else:
        assert engine.lookup(model_id)[1]["status"] == "not_committed"


def test_a_conflict_stands_for_an_operation_a_lookup_answered_as_not_saved(
    engine, project, fake, monkeypatch
):
    # Read again, project.json can also say the operation is settled as not saved: then
    # no engine saves it, and the newer version is another operation's, a conflict.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    try:
        other.workspace.open_project(folder)
        assert other.generate(model_id)[1]["model_text"] == draft["model_text"]
        made = meanwhile(
            monkeypatch,
            other.workspace,
            "saved_ai_draft",
            lambda: (engine.lookup(model_id), engine.save(model_id, draft["model_text"], OP2)),
        )
        status, answer = other.save(model_id, draft["model_text"])  # OP1
    finally:
        other.close()
    assert made[0][0][1]["status"] == "not_committed"
    assert made[0][1] == (200, committed(model_id, OP2, "v001", "v002"))
    assert (status, answer["error"]["code"]) == (409, "revision_conflict")
    assert answer["error"]["current_revision"] == "v002"


@pytest.mark.parametrize(
    "holder",
    [
        "this operation's save, in this process",
        pytest.param(
            "a save in another process",
            marks=pytest.mark.skipif(model_workspace.fcntl is None, reason="no flock here"),
        ),
    ],
)
def test_a_save_kept_waiting_by_another_save_is_unknown(engine, project, fake, monkeypatch, holder):
    # The review of the fix: an engine that cannot take the project's lock cannot tell
    # whether the save holding it is this operation's, given to another engine too, and a
    # refusal would be final for the app while that save lands. It answers unknown,
    # having written nothing, and lookup, which waits for the lock, gives the outcome.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    monkeypatch.setattr(model_workspace, "LOCK_TIMEOUT_S", 0.2)
    made = []
    try:
        other.workspace.open_project(folder)
        assert other.generate(model_id)[1]["model_text"] == draft["model_text"]
        before = snapshot(folder)
        if holder == "a save in another process":
            import fcntl

            held = os.open(folder / "versions", os.O_RDONLY)
            try:
                fcntl.flock(held, fcntl.LOCK_EX)  # what another engine holds while it saves
                status, answer = other.save(model_id, draft["model_text"])
                assert snapshot(folder) == before
            finally:
                os.close(held)
        else:  # the other engine is writing this operation's version, holding the lock
            entered, release = threading.Event(), threading.Event()
            put = model_workspace._put

            def slow_put(path, data, *, replace):
                if path.name == "v002.yaml":
                    entered.set()
                    release.wait(10)
                return put(path, data, replace=replace)

            monkeypatch.setattr(model_workspace, "_put", slow_put)
            saving = threading.Thread(
                target=lambda: made.append(engine.save(model_id, draft["model_text"]))
            )
            saving.start()
            try:
                assert entered.wait(10)
                status, answer = other.save(model_id, draft["model_text"])
            finally:
                release.set()
                saving.join(10)
        outcome = other.lookup(model_id)
    finally:
        other.close()
    assert (status, answer["status"]) == (200, "unknown")
    assert app_reads(answer, model_id, "v001", OP1) == "unknown"
    if holder == "a save in another process":  # nothing saved the operation
        assert outcome[1]["status"] == "not_committed"
        assert len(engine.versions(model_id)) == 1
    else:  # the save it waited for was this operation's
        assert made == [(200, committed(model_id, OP1, "v001", "v002"))]
        assert outcome == made[0] and len(engine.versions(model_id)) == 2


def test_a_save_kept_waiting_finds_the_version_its_operation_saved_meanwhile(
    engine, project, fake, monkeypatch
):
    # The save that held the lock, or one before it, may have saved this very operation
    # by then: that version is the answer, as for any refusal.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    other = Engine(fake, workspace=ProjectWorkspace(schema_check=False))
    made = []

    def saved_then_busy(model):  # this operation's save ends, and another holds the lock
        made.append(engine.save(model_id, draft["model_text"]))
        raise model_workspace._busy()

    try:
        other.workspace.open_project(folder)
        assert other.generate(model_id)[1]["model_text"] == draft["model_text"]
        monkeypatch.setattr(other.workspace, "_lock", saved_then_busy)
        answer = other.save(model_id, draft["model_text"])
    finally:
        other.close()
    saved = (200, committed(model_id, OP1, "v001", "v002"))
    assert made == [saved] and answer == saved
    assert len(engine.versions(model_id)) == 2


@pytest.mark.parametrize("second", ["reads", "fails too"])
def test_a_save_whose_first_read_fails_is_answered_by_the_read_before_its_refusal(
    engine, project, monkeypatch, second
):
    # The review of the fix: a request repeated after its save, whose first read of
    # project.json fails, is answered by the read before the refusal, with the version it
    # saved. Where that read fails too, the refusal stands: the engine could not read the
    # project, a reason of its own, which no other engine's save causes.
    model_id, folder = project
    _, draft = engine.generate(model_id)
    saved = (200, committed(model_id, OP1, "v001", "v002"))
    assert engine.save(model_id, draft["model_text"]) == saved
    read, calls = engine.workspace.saved_ai_draft, []

    def fails_first(*args):
        calls.append(args)
        if len(calls) == 1 or second == "fails too":
            raise ReviewError("workspace_failure", "The project folder could not be read.")
        return read(*args)

    monkeypatch.setattr(engine.workspace, "saved_ai_draft", fails_first)
    before = snapshot(folder)
    status, answer = engine.save(model_id, draft["model_text"])
    assert len(calls) == 2 and snapshot(folder) == before
    if second == "reads":
        assert (status, answer) == saved
    else:
        assert (status, answer["error"]["code"]) == (503, "workspace_failure")


def test_a_project_lists_at_most_so_many_operations_as_not_saved(engine, project, monkeypatch):
    model_id, folder = project
    monkeypatch.setattr(model_workspace, "MAX_NOT_SAVED", 2)
    for operation in (OP1, OP2):
        assert engine.lookup(model_id, operation)[1]["status"] == "not_committed"
    before = snapshot(folder)
    status, answer = engine.lookup(model_id, OP3)  # it cannot record a third
    assert (status, answer["error"]["code"]) == (503, "workspace_failure")
    assert app_reads(answer, model_id, "v001", OP3) == "unknown"
    assert snapshot(folder) == before
    assert engine.lookup(model_id, OP2)[1]["status"] == "not_committed"  # still read
    _, draft = engine.generate(model_id)  # never reported as not saved, so it may save
    assert engine.save(model_id, draft["model_text"], OP3)[1] == committed(
        model_id, OP3, "v001", "v002"
    )


@pytest.mark.parametrize("listed", [OP2, None, {OP2: 1}, [OP_UPPER], [OP2, OP2], [OP2, 2], [OP1]])
def test_a_damaged_not_saved_list_makes_the_project_damaged(engine, project, listed):
    model_id, folder = project
    _, draft = engine.generate(model_id)
    assert engine.save(model_id, draft["model_text"])[0] == 200  # OP1 saved v002
    path = folder / "project.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**record, "ai_not_saved": listed}, indent=2), encoding="utf-8")
    status, answer = engine.lookup(model_id, OP3)
    assert (status, answer["error"]["code"]) == (503, "workspace_failure")
    with pytest.raises(ReviewError) as error:
        engine.workspace.list_versions(model_id)
    assert error.value.code == "workspace_failure"


def test_a_save_still_running_is_unknown_and_then_resolved(engine, project, monkeypatch):
    model_id, _ = project
    _, draft = engine.generate(model_id)
    entered, release = threading.Event(), threading.Event()
    real = engine.workspace.save_version

    def slow(*args, **kwargs):
        entered.set()
        release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(engine.workspace, "save_version", slow)
    results = []
    worker = threading.Thread(
        target=lambda: results.append(engine.save(model_id, draft["model_text"]))
    )
    worker.start()
    assert entered.wait(10)
    try:
        status, answer = engine.lookup(model_id)
        assert (status, answer["status"]) == (200, "unknown")
        assert app_reads(answer, model_id, "v001", OP1) == "unknown"
        status, again = engine.save(model_id, draft["model_text"])  # a second request
        assert (status, again["status"]) == (200, "unknown")
    finally:
        release.set()
        worker.join(10)
    assert results == [(200, committed(model_id, OP1, "v001", "v002"))]
    assert engine.lookup(model_id) == (200, committed(model_id, OP1, "v001", "v002"))
    assert len(engine.versions(model_id)) == 2


def test_a_slow_lookup_holds_up_no_other_operation(engine, project, monkeypatch):
    model_id, _ = project
    entered, release = threading.Event(), threading.Event()
    real = engine.workspace.settle_ai_draft

    def slow(*args):
        if args[1] == OP2:  # only this lookup waits, as on a slow or evicted folder
            entered.set()
            release.wait(10)
        return real(*args)

    monkeypatch.setattr(engine.workspace, "settle_ai_draft", slow)
    looked = []
    worker = threading.Thread(target=lambda: looked.append(engine.lookup(model_id, OP2)))
    worker.start()
    assert entered.wait(10)
    try:
        drafted = []
        other = threading.Thread(target=lambda: drafted.append(engine.generate(model_id)))
        other.start()
        other.join(10)
        assert drafted and drafted[0][0] == 200  # given out while the lookup reads
        text = drafted[0][1]["model_text"]
        assert engine.save(model_id, text)[1] == committed(model_id, OP1, "v001", "v002")
        status, answer = engine.save(model_id, text, OP2)  # being looked up: it waits for that
        assert (status, answer["status"]) == (200, "unknown")
    finally:
        release.set()
        worker.join(10)
    assert looked[0][1]["status"] == "not_committed"
    status, answer = engine.save(model_id, text, OP2)
    assert (status, answer["error"]["fields"][0]["field"]) == (422, "operation_id")
    assert len(engine.versions(model_id)) == 2


def test_a_failed_write_is_an_error_and_lookup_settles_it_as_not_saved(
    engine, project, monkeypatch
):
    model_id, folder = project
    _, draft = engine.generate(model_id)
    before = snapshot(folder)
    fail_at(monkeypatch, "_replace", 1, folder / "project.json")  # the commit point fails
    status, answer = engine.save(model_id, draft["model_text"])
    assert (status, answer["error"]["code"]) == (503, "save_failure")
    assert str(folder) not in json.dumps(answer)
    assert snapshot(folder) == before
    assert engine.lookup(model_id)[1]["status"] == "not_committed"
    status, answer = engine.save(model_id, draft["model_text"])  # settled: never saved now
    assert (status, answer["error"]["fields"][0]["field"]) == (422, "operation_id")


def test_lookup_records_nothing_when_it_cannot_and_says_so(engine, project, monkeypatch):
    model_id, folder = project
    before = snapshot(folder)
    fail_at(monkeypatch, "_replace", 1, folder / "project.json")  # its record is not written
    status, answer = engine.lookup(model_id)
    assert (status, answer["error"]["code"]) == (503, "save_failure")
    assert app_reads(answer, model_id, "v001", OP1) == "unknown"
    assert snapshot(folder) == before
    _, draft = engine.generate(model_id)  # never reported as not saved, so it may save
    assert engine.save(model_id, draft["model_text"])[1] == committed(model_id, OP1, "v001", "v002")


def test_an_unexpected_failure_is_settled_by_what_project_json_says(
    engine, project, fake, monkeypatch
):
    model_id, _ = project
    _, draft = engine.generate(model_id)
    real = engine.workspace.save_version

    def fails_before(*args, **kwargs):
        raise RuntimeError("before the commit point")

    monkeypatch.setattr(engine.workspace, "save_version", fails_before)
    status, answer = engine.save(model_id, draft["model_text"])
    assert (status, answer["error"]["code"]) == (503, "save_failure")  # nothing was saved
    assert engine.lookup(model_id)[1]["status"] == "not_committed"

    def fails_after(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("after the commit point")

    monkeypatch.setattr(engine.workspace, "save_version", fails_after)
    status, answer = engine.save(model_id, draft["model_text"], OP2)
    assert (status, answer) == (200, committed(model_id, OP2, "v001", "v002"))

    def unreadable(*args, **kwargs):
        raise ReviewError("workspace_failure", "The project folder could not be read.")

    fake.answers = [other_answer]
    _, second = engine.generate(model_id, "v002")
    reads = []
    readable = engine.workspace.saved_ai_draft

    def unreadable_later(*args, **kwargs):  # readable for the save's first look only
        reads.append(args)
        return readable(*args, **kwargs) if len(reads) == 1 else unreadable()

    monkeypatch.setattr(engine.workspace, "save_version", fails_before)
    monkeypatch.setattr(engine.workspace, "saved_ai_draft", unreadable_later)
    status, answer = engine.save(model_id, second["model_text"], OP3, "v002")
    assert (status, answer["status"]) == (200, "unknown")  # it cannot tell, so it does not say
    assert len(reads) == 2
    monkeypatch.undo()
    assert engine.lookup(model_id, OP3, "v002")[1]["status"] == "not_committed"


def test_lookup_refuses_a_model_this_engine_has_not_opened(engine, project):
    status, answer = engine.lookup("project:" + "0" * 32)
    assert (status, answer["error"]["code"]) == (403, "permission_denied")
    status, answer = engine.post(LOOKUP, {"model_id": project[0], "operation_id": OP1})
    assert (status, answer["error"]["fields"][0]["field"]) == (422, "revision")


# The host's verified connection ---------------------------------------------------------


@pytest.mark.parametrize("on", [False, True])
def test_the_host_proof_keeps_an_ai_connection_open_only_when_the_operations_are_on(
    fake, tmp_path, on
):
    workspace = ProjectWorkspace(schema_check=False, clock=Clock(), token=Tokens())
    model_id, _ = new_project(workspace, tmp_path)
    running = Engine(fake, workspace=workspace, ai=on, identity=True)
    challenge = "b" * 64
    try:
        api = running.httpd.RequestHandlerClass.review_api
        with create_connection(("127.0.0.1", running.port), timeout=5) as sock:
            sock.sendall(
                f"GET /host/health?challenge={challenge} HTTP/1.0\r\n"
                f"Host: 127.0.0.1:{running.port}\r\nX-Tmodel-Ai: 1\r\n\r\n".encode()
            )
            with HTTPResponse(sock) as response:
                response.begin()
                assert response.status == 200
                assert json.load(response) == api.host_proof(challenge)
                assert response.getheader("Connection") == ("keep-alive" if on else None)
            if on:
                payload = json.dumps(
                    {"model_id": model_id, "revision": "v001", "operation_id": OP1}
                ).encode()
                sock.sendall(
                    (
                        f"POST {LOOKUP} HTTP/1.0\r\nHost: 127.0.0.1:{running.port}\r\n"
                        f"Authorization: Bearer {TOKEN}\r\nContent-Type: application/json\r\n"
                        f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
                    ).encode()
                    + payload
                )
                with HTTPResponse(sock) as response:
                    response.begin()
                    assert response.status == 200
                    assert json.load(response)["status"] == "not_committed"
            assert sock.recv(1) == b""
    finally:
        running.close()


def test_serve_turns_the_project_operations_on_with_projects_and_ai(monkeypatch):
    made = []
    real = server.make_desktop_server

    def recorded(*args, **kwargs):
        httpd = real(*args, **kwargs)
        made.append(httpd)
        httpd.serve_forever = lambda: (_ for _ in ()).throw(KeyboardInterrupt)
        return httpd

    monkeypatch.setattr(server, "make_desktop_server", recorded)
    for token, ai, on in [(TOKEN, True, True), (TOKEN, False, False), (None, True, False)]:
        server.serve("127.0.0.1", 0, host_token=token, ai_enabled=ai)
        handler = made[-1].RequestHandlerClass
        assert handler.ai_operations is on and (handler.ai_projects is not None) is on
        assert handler.ai_host_token == (TOKEN if on else None)


# project.json ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "damage",
    [
        lambda versions: versions[1].update(ai_draft=None),
        lambda versions: versions[1]["ai_draft"].pop("generated_by"),
        lambda versions: versions[1]["ai_draft"].update(operation_id="OP1"),
        lambda versions: versions[1]["ai_draft"].update(sha256="0" * 63),
        lambda versions: versions[0].update(ai_draft=versions[1]["ai_draft"]),
        lambda versions: versions[2].update(ai_draft=versions[1]["ai_draft"]),
        lambda versions: versions[1]["ai_draft"]["generated_by"].update(seconds=float("nan")),
        lambda versions: versions[1]["ai_draft"]["generated_by"].update(x=[[[[[[[[[1]]]]]]]]]),
    ],
)
def test_a_damaged_ai_draft_record_makes_the_project_damaged(engine, project, damage):
    model_id, folder = project
    _, draft = engine.generate(model_id)
    engine.save(model_id, draft["model_text"])
    document = engine.workspace.read(model_id, "v002").document
    engine.workspace.save_version(model_id, "v002", document, "A person's review")
    path = folder / "project.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    damage(record["versions"])
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    with pytest.raises(ReviewError) as error:
        engine.workspace.list_versions(model_id)
    assert error.value.code == "workspace_failure"


def test_an_ai_draft_record_from_a_newer_engine_with_more_fields_still_reads(engine, project):
    model_id, folder = project
    _, draft = engine.generate(model_id)
    engine.save(model_id, draft["model_text"])
    path = folder / "project.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["versions"][1]["ai_draft"]["issued_at"] = "2026-12-03T09:00:00Z"
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    assert engine.lookup(model_id) == (200, committed(model_id, OP1, "v001", "v002"))


@pytest.mark.parametrize(
    "record",
    [
        {"operation_id": OP1, "sha256": "a" * 64},
        {"operation_id": OP_UPPER, "sha256": "a" * 64, "generated_by": {}},
        {"operation_id": OP1, "sha256": "A" * 64, "generated_by": {}},
        {"operation_id": OP1, "sha256": "a" * 64, "generated_by": []},
        {"operation_id": OP1, "sha256": "a" * 64, "generated_by": {"x": float("nan")}},
        {"operation_id": OP1, "sha256": "a" * 64, "generated_by": {"x": "y" * 5000}},
    ],
)
def test_save_version_checks_the_ai_draft_record(engine, project, record):
    model_id, folder = project
    before = snapshot(folder)
    document = engine.workspace.read(model_id, "v001").document
    source = engine.versions(model_id)[0]["sha256"]  # right: only the record is wrong
    with pytest.raises(ReviewError) as error:
        engine.workspace.save_version(
            model_id, "v001", document, ai_draft=record, source_sha256=source
        )
    assert error.value.code == "validation_error"
    assert error.value.field in {"ai_draft", "operation_id"}
    assert snapshot(folder) == before


@pytest.mark.parametrize("source", [None, "A" * 64, "a" * 63, 64])
def test_save_version_needs_the_digest_of_an_ai_drafts_source(engine, project, source):
    model_id, folder = project
    before = snapshot(folder)
    document = engine.workspace.read(model_id, "v001").document
    record = {"operation_id": OP1, "sha256": "a" * 64, "generated_by": {}}
    with pytest.raises(ReviewError) as error:
        engine.workspace.save_version(
            model_id, "v001", document, ai_draft=record, source_sha256=source
        )
    assert (error.value.code, error.value.field) == ("validation_error", "source_sha256")
    assert snapshot(folder) == before


def test_the_answer_bounds_refuse_a_draft_too_large_to_send_or_save(engine, project, monkeypatch):
    model_id, _ = project
    for name in ("MAX_ANSWER_BYTES", "MAX_DRAFT_BYTES"):
        with monkeypatch.context() as patch:
            patch.setattr(ai_projects, name, 1000)
            status, answer = engine.generate(model_id)
        assert (status, answer["error"]["code"]) == (422, "generation_failed")
    assert engine.service._issued == {}  # neither was given out, so neither can be saved
    # PR 305's project_host.rs reads at most 32 MiB, its 4 KiB of headers included.
    assert ai_projects.MAX_ANSWER_BYTES + 4096 == 32 * 1024 * 1024


@pytest.mark.parametrize("name", ["Café on the TLS path", "\ud800"])
def test_generate_sends_utf_8_and_refuses_text_it_could_not_send(
    engine, project, monkeypatch, name
):
    model_id, _ = project
    real = engine.ai.draft_answer

    def renamed(text, paths, **limits):
        answer = real(text, paths, **limits)
        answer["paths"][0]["name"] = name
        return answer

    monkeypatch.setattr(engine.ai, "draft_answer", renamed)
    request = {"model_id": model_id, "revision": "v001"}
    if name.isprintable():
        body = engine.service.generate(request)
        assert name.encode("utf-8") in body  # not \u escapes: near the draft's own size
        assert json.loads(body)["paths"][0]["name"] == name
    else:
        status, answer = engine.post(GENERATE, request)
        assert (status, answer["error"]["code"]) == (422, "generation_failed")
        assert engine.service._issued == {}


# The contract for the host and the app ---------------------------------------------------


def _exchange(engine, path, body, *, token=TOKEN):
    status, answer = engine.post(path, body, token=token)
    shown = {"Authorization": "Bearer <the host's secret>"} if token else {}
    return {
        "request": {"path": path, "headers": shown, "body": body},
        "status": status,
        "answer": answer,
    }


def build_contract(tmp_path):
    """The answers the host may get, from the real routes with a stand-in Ollama."""
    stand_in = FakeOllama([contract_answer])
    workspace = ProjectWorkspace(schema_check=False, clock=Clock(), token=Tokens("contract"))
    running = Engine(stand_in, workspace=workspace, catalogs=CONTRACT_CATALOGS)
    off = Engine(stand_in, workspace=workspace, ai=False)
    try:
        model_id, _ = new_project(workspace, tmp_path, "Example")
        e = {}
        ask = {"model_id": model_id, "revision": "v001", "max_paths": 2}
        e["generate"] = _exchange(running, GENERATE, ask)
        text = e["generate"]["answer"]["model_text"]
        save = {
            "model_id": model_id,
            "expected_revision": "v001",
            "operation_id": OP1,
            "model_text": text,
        }
        e["save"] = _exchange(running, SAVE, save)
        e["save_again"] = _exchange(running, SAVE, save)
        e["lookup_committed"] = _exchange(
            running, LOOKUP, {"model_id": model_id, "revision": "v001", "operation_id": OP1}
        )
        e["lookup_not_committed"] = _exchange(
            running, LOOKUP, {"model_id": model_id, "revision": "v002", "operation_id": OP2}
        )
        e["error_save_already_not_saved"] = _exchange(
            running, SAVE, {**save, "expected_revision": "v002", "operation_id": OP2}
        )
        e["error_save_not_drafted_here"] = _exchange(
            running, SAVE, {**save, "expected_revision": "v002", "operation_id": OP3}
        )
        e["error_generate_not_current"] = _exchange(running, GENERATE, ask)
        stand_in.answers = [other_answer]
        again = {**ask, "revision": "v002"}
        stale = _exchange(running, GENERATE, again)["answer"]["model_text"]
        document = workspace.read(model_id, "v002").document
        workspace.save_version(model_id, "v002", document, "A person's review")
        e["error_save_conflict"] = _exchange(
            running,
            SAVE,
            {**save, "expected_revision": "v002", "operation_id": OP4, "model_text": stale},
        )
        e["error_permission_denied"] = _exchange(
            running, LOOKUP, {"model_id": model_id}, token=None
        )
        e["error_validation"] = _exchange(
            running, LOOKUP, {"model_id": model_id, "revision": "v001"}
        )
        e["error_not_enabled"] = _exchange(off, GENERATE, ask)
        for name in ("save", "save_again", "error_save_already_not_saved", "error_save_conflict"):
            e[name]["request"]["body"]["model_text"] = "<the model_text of a generate answer>"
        e["error_save_not_drafted_here"]["request"]["body"]["model_text"] = (
            "<the model_text of a generate answer for v001>"
        )
    finally:
        running.close()
        off.close()
        stand_in.close()
    out = {
        "note": (
            "Answers of the engine's /ai/project/* operations for the desktop host (#302, "
            "DL-0086), made by tests/test_ai_projects.py from the real routes, with a stand-in "
            "for Ollama, sample CAPEC text and a synthetic project made from "
            "imported-example.yaml. Ids, times and drafted names are test data; "
            "generated_by.seconds is fixed for the example, and a save request's model_text "
            "is shortened: the host sends the generate answer's model_text exactly."
        ),
        "examples": e,
    }
    text_out = json.dumps(out, indent=1, ensure_ascii=False) + "\n"
    return re.sub(r'"seconds": [0-9.]+', '"seconds": 56.2', text_out)


def test_the_contract_examples_are_what_the_operations_answer(tmp_path):
    generated = build_contract(tmp_path)
    if os.environ.get("TMODEL_UPDATE_FIXTURES") == "1":
        CONTRACT.write_text(generated, encoding="utf-8")
    assert CONTRACT.read_text(encoding="utf-8") == generated, (
        "engine/examples/ai-proposals/project-contract.json is stale: after an agreed "
        "change, run TMODEL_UPDATE_FIXTURES=1 pytest tests/test_ai_projects.py"
    )
    examples = json.loads(generated)["examples"]
    model_id = examples["save"]["request"]["body"]["model_id"]
    assert app_reads(examples["save"]["answer"], model_id, "v001", OP1) == "committed"
    assert app_reads(examples["lookup_not_committed"]["answer"], model_id, "v002", OP2) == (
        "not_committed"
    )


def test_no_answer_names_a_path_or_the_secret(tmp_path):
    text = build_contract(tmp_path)
    assert str(tmp_path) not in text and TOKEN not in text
