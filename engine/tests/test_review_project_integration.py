"""C7 against the production workspace, HTTP configuration and real YAML files."""

import hashlib
import hmac
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from http.client import HTTPConnection
from urllib.parse import urlencode, urlsplit

import pytest
import yaml
from test_import_route import upload
from test_workspace_api import call
from workspace_support import EXAMPLE, EXAMPLES, TOKEN, fail_at, snapshot

from engine.api.server import make_desktop_server
from engine.cli import main
from engine.risk import MATRIX_ID

IDENTITY = f"party:local:{'2' * 32}:{os.getuid()}"


@contextmanager
def running(**options):
    httpd = make_desktop_server(port=0, host_token=TOKEN, reviewer_identity=IDENTITY, **options)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def project(url, folder, source):
    status, _, opened = call(url, "/workspace/host/open-file", "POST", {"path": str(source)})
    assert status == 200, opened
    # A loose model can be shown before it contains this host's reviewer Party.
    loose = {"model_id": opened["model_id"], "revision": opened["revision"], "matrix": MATRIX_ID}
    status, _, view = call(url, "/reviews/refresh", "POST", loose)
    assert status == 200, view
    assert view["report_data"]["model"]["kind_label"] == "Read-only local model"
    status, _, created = call(
        url,
        "/workspace/host/create-project",
        "POST",
        {"path": str(folder), "model_id": opened["model_id"]},
    )
    assert status == 201, created
    return created["model_id"]


def selection(url, model_id, revision="v001"):
    base = {"model_id": model_id, "revision": revision, "matrix": MATRIX_ID}
    status, _, views = call(url, "/reviews/refresh", "POST", base)
    assert status == 200, views
    assessment = views["risk"]["assessments"][0]
    return {
        **base,
        "threat_id": assessment["threat"],
        "route_id": assessment["routes"][0]["id"],
    }


def changes(context, verdict="accepted"):
    context = {**context, "expected_revision": context["revision"]}
    del context["revision"]
    return {
        **context,
        "description": "Synthetic review and rating test",
        "reviews": [
            {
                "assertion_id": "assertion:example-path",
                "verdict": verdict,
                "rationale": "Synthetic test input, not project human acceptance.",
                "annotation": "Test annotation",
            }
        ],
        "feasibility": [{"attack_path_id": "attack-path:example", "rating": "high"}],
        "impacts": [
            {
                "risk_score_id": "risk-score:example",
                "damage_scenario_id": "damage-scenario:example",
                "stakeholder_id": "party:example-reviewer",
                "values": {"safety": "severe"},
            }
        ],
    }


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source.yaml"
    path.write_bytes((EXAMPLES / EXAMPLE).read_bytes())
    return path


def test_review_rating_save_history_and_reopen_use_real_versions(tmp_path, source):
    folder = tmp_path / "Review project"
    original = source.read_bytes()
    with running() as url:
        model_id = project(url, folder, source)
        selected = selection(url, model_id)
        status, _, context = call(url, "/reviews/context", "POST", selected)
        assert status == 200 and context["reviewer_id"] == IDENTITY
        assert context["permitted_actions"]["submit_review"]
        assert not context["permitted_actions"]["accept_proposal"]
        payload = changes(selected)
        status, _, saved = call(
            url, "/reviews/changes", "POST", payload, headers={"Origin": "tauri://localhost"}
        )
        assert status == 200, saved
        assert saved["revision"] == "v002"
        for name in ("report_data", "graph", "attack_paths", "risk"):
            assert saved[name]["revision"] == "v002"
            assert saved[name]["model_id"] == model_id
        assert saved["risk"]["assessments"][0]["derived_risk"] == {
            "safety": 5,
            "financial": 4,
            "operational": 3,
            "privacy": 1,
        }
        version2 = (folder / "versions/v002.yaml").read_bytes()
        document = yaml.safe_load(version2)
        assert document["reviews"][0]["reviewer"] == IDENTITY
        assert document["assertions"] == yaml.safe_load(original)["assertions"]
        metadata = json.loads((folder / "project.json").read_text())["versions"][-1]
        assert metadata["description"] == payload["description"]
        assert metadata["summary"]["incomplete"] == 0
        assert (
            metadata["summary"]["derived_risk"] == saved["risk"]["assessments"][0]["derived_risk"]
        )

        corrected = changes(selection(url, model_id, "v002"), "rejected")
        corrected["reviews"][0]["review_id"] = document["reviews"][0]["id"]
        assert call(url, "/reviews/changes", "POST", corrected)[0] == 200
        assert (folder / "versions/v002.yaml").read_bytes() == version2
        assert (folder / "versions/v001.yaml").read_bytes() == original
        assert (folder / "original.yaml").read_bytes() == source.read_bytes() == original
        before = snapshot(folder)
        status, _, conflict = call(url, "/reviews/changes", "POST", payload)
        assert status == 409 and conflict["error"]["current_revision"] == "v003"
        assert snapshot(folder) == before

    with running() as restarted:
        assert call(restarted, "/reviews/refresh", "POST", selected)[0] == 403
        status, _, opened = call(
            restarted, "/workspace/host/open-project", "POST", {"path": str(folder)}
        )
        assert status == 200 and opened["model_id"] == model_id
        status, _, views = call(
            restarted, "/reviews/refresh", "POST", {**selected, "revision": "v002"}
        )
        assert status == 200 and views == saved
        status, _, context = call(
            restarted, "/reviews/context", "POST", {**selected, "revision": "v003"}
        )
        assert status == 200
        assert [
            (item["revision"], item["review"]["review_status"]) for item in context["history"]
        ] == [
            ("v002", "accepted"),
            ("v003", "rejected"),
        ]
        assert context["assertions"][0]["assertion_status"] == "proposed"


@pytest.mark.parametrize("description", ["x" * 501, " "])
def test_invalid_version_description_writes_nothing(tmp_path, source, description):
    folder = tmp_path / "Description test"
    with running() as url:
        model_id = project(url, folder, source)
        payload = changes(selection(url, model_id))
        payload["description"] = description
        before = snapshot(folder)
        status, _, error = call(url, "/reviews/changes", "POST", payload)
        assert status == 422 and error["error"]["fields"][0]["field"] == "description"
        assert snapshot(folder) == before


def test_production_save_failure_preserves_yaml_and_metadata(tmp_path, source, monkeypatch):
    folder = tmp_path / "Failure test"
    with running() as url:
        model_id = project(url, folder, source)
        payload = changes(selection(url, model_id))
        before = snapshot(folder)
        fail_at(monkeypatch, "_replace", 1, "private-path-and-token")
        status, _, error = call(url, "/reviews/changes", "POST", payload)
        assert status == 503 and error["error"]["code"] == "save_failure"
        assert "private-path-and-token" not in json.dumps(error)
        assert snapshot(folder) == before


def test_two_http_review_saves_have_one_winner(tmp_path, source):
    folder = tmp_path / "Concurrent test"
    with running() as url:
        model_id = project(url, folder, source)
        payload = changes(selection(url, model_id))
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(
                pool.map(lambda _: call(url, "/reviews/changes", "POST", payload), range(2))
            )
        assert sorted(answer[0] for answer in answers) == [200, 409]
        assert len(list((folder / "versions").glob("*.yaml"))) == 2
        assert len(yaml.safe_load((folder / "versions/v002.yaml").read_bytes())["reviews"]) == 1


def test_host_permissions_and_invalid_targets_do_not_write(tmp_path, source):
    folder = tmp_path / "Permission test"
    with running() as url:
        model_id = project(url, folder, source)
        payload = changes(selection(url, model_id))
        before = snapshot(folder)
        for headers, token in (({}, "wrong-token"), ({"Origin": "https://foreign.invalid"}, TOKEN)):
            assert (
                call(url, "/reviews/changes", "POST", payload, token=token, headers=headers)[0]
                == 403
            )
        bad = deepcopy(payload)
        bad["reviews"][0]["assertion_id"] = "assertion:unrelated"
        assert call(url, "/reviews/changes", "POST", bad)[0] == 422
        bad = {**payload, "reviewer_id": "party:example-reviewer"}
        assert call(url, "/reviews/changes", "POST", bad)[0] == 422
        assert snapshot(folder) == before
        status, _, versions = call(url, "/workspace/versions?" + urlencode({"model_id": model_id}))
        assert status == 200 and versions["current_revision"] == "v001"


def test_cli_uses_the_host_identity_only_when_projects_are_enabled(monkeypatch):
    from engine.api import server

    seen = {}
    monkeypatch.setattr(server, "serve", lambda **kwargs: seen.update(kwargs))
    monkeypatch.setenv("TMODEL_HOST_TOKEN", TOKEN)
    monkeypatch.setenv("TMODEL_REVIEWER_ID", IDENTITY)
    assert main(["serve"]) == 0 and seen["reviewer_identity"] is None
    assert main(["serve", "--projects"]) == 0 and seen["reviewer_identity"] == IDENTITY
    assert seen["import_enabled"] is False
    assert main(["serve", "--projects", "--enable-import"]) == 0
    assert seen["reviewer_identity"] == IDENTITY and seen["import_enabled"] is True


def test_invalid_host_identity_fails_before_binding():
    with pytest.raises(ValueError, match="OS user"):
        make_desktop_server(port=0, host_token=TOKEN, reviewer_identity="party:claimed-sponsor")
    with pytest.raises(ValueError, match="workspace"):
        make_desktop_server(port=0, reviewer_identity=IDENTITY)


@pytest.mark.parametrize("import_enabled", [False, True])
def test_import_and_review_share_one_server_without_changing_permissions(
    tmp_path, source, import_enabled
):
    with running(import_enabled=import_enabled) as url:
        # Each route keeps its own CORS contract, with no host token sent by import.
        for path, expected in (
            ("/import/sbom", "Content-Type"),
            ("/reviews/changes", "Authorization, Content-Type"),
        ):
            status, headers, _ = call(
                url, path, "OPTIONS", token=None, headers={"Origin": "tauri://localhost"}
            )
            assert status == 204
            assert headers["Access-Control-Allow-Headers"] == expected
        status, _, imported = call(url, "/import/sbom", "POST", upload(), token=None)
        if import_enabled:
            assert status == 200, imported
            imported_source = tmp_path / "imported.yaml"
            imported_source.write_text(imported["model_text"])
            imported_id = project(url, tmp_path / "Imported project", imported_source)
            status, _, views = call(
                url,
                "/reviews/refresh",
                "POST",
                {"model_id": imported_id, "revision": "v001", "matrix": MATRIX_ID},
            )
            assert status == 200, views
            assert views["graph"]["model_id"] == imported_id
            assert views["risk"]["assessments"] == []  # Import does not invent threats or ratings.
        else:
            assert status == 503 and imported["error"]["code"] == "not_enabled"
        # Import being on or off must not disable authenticated review/rating saves.
        model_id = project(url, tmp_path / "Reviewed project", source)
        payload = changes(selection(url, model_id))
        status, _, refused = call(url, "/reviews/changes", "POST", payload, token=None)
        assert status == 403 and refused["error"]["code"] == "permission_denied"
        status, _, saved = call(url, "/reviews/changes", "POST", payload)
        assert status == 200, saved
        assert saved["revision"] == "v002"
        assert saved["risk"]["assessments"][0]["derived_risk"]["safety"] == 5


@pytest.mark.parametrize(
    ("timestamp", "valid"),
    [
        ("2026-11-27", False),
        ("2026-11-27T10:00:00", False),
        (datetime(2026, 11, 27, 10, 0), False),
        ("2026-11-27t10:00:00z", True),
        ("2026-11-27T10:00:00+01:00", True),
    ],
)
def test_review_projects_enforce_schema_dates_and_preserve_valid_provenance(
    tmp_path, source, timestamp, valid
):
    # Exercise the #301 fixes through real HTTP/project/review operations, not just
    # the schema checker: invalid provenance never opens; valid provenance survives a save.
    document = yaml.safe_load(source.read_text())
    document["assertions"][0]["asserted_at"] = timestamp
    source.write_text(yaml.safe_dump(document))
    original = source.read_bytes()
    folder = tmp_path / "Timestamp project"
    with running() as url:
        status, _, opened = call(url, "/workspace/host/open-file", "POST", {"path": str(source)})
        if not valid:
            assert status == 422, opened
            assert opened["error"]["code"] == "validation_error"
            assert "asserted_at" in json.dumps(opened)
            assert not folder.exists() and source.read_bytes() == original
            status, _, models = call(url, "/workspace/models")
            assert status == 200 and models["models"] == []
            return
        assert status == 200, opened
        model_id = project(url, folder, source)
        status, _, saved = call(url, "/reviews/changes", "POST", changes(selection(url, model_id)))
        assert status == 200 and saved["revision"] == "v002", saved
        current = yaml.safe_load((folder / "versions/v002.yaml").read_text())
        assert current["assertions"] == document["assertions"]
        assert (folder / "original.yaml").read_bytes() == original


@pytest.mark.parametrize(("enabled", "probe"), [(True, "1"), (False, "1"), (True, None)])
def test_native_import_uses_the_socket_verified_by_the_host_proof(enabled, probe):
    with running(import_enabled=enabled) as url:
        address = urlsplit(url)
        connection = HTTPConnection(address.hostname, address.port, timeout=5)
        try:
            headers = {"X-Tmodel-Import": probe} if probe else {}
            challenge = "a" * 64
            connection.request("GET", f"/host/health?challenge={challenge}", headers=headers)
            response = connection.getresponse()
            expected = hmac.new(
                TOKEN.encode(), b"tmodel-host-session-v1:" + challenge.encode(), hashlib.sha256
            ).hexdigest()
            assert json.loads(response.read()) == {"challenge": challenge, "proof": expected}
            keep_alive = enabled and probe == "1"
            assert response.getheader("Connection") == ("keep-alive" if keep_alive else None)
            assert response.will_close is not keep_alive
            if not keep_alive:
                return
            verified_socket = connection.sock
            assert verified_socket is not None
            # The native #296 uploader sends no bearer and must not reconnect
            # between authenticating the engine and uploading the product data.
            connection.request(
                "POST", "/import/sbom", json.dumps(upload()), {"Content-Type": "application/json"}
            )
            assert connection.sock is verified_socket
            answer = connection.getresponse()
            imported = json.loads(answer.read())
            assert answer.status == 200, imported
            assert imported["counts"]["components"] == 17
        finally:
            connection.close()


def test_assertion_only_review_correction_survives_save_and_reopen(tmp_path, source):
    document = yaml.safe_load(source.read_text())
    del document["attack_paths"][0]["realizes_threat"]
    document["assertions"][0]["assertion_status"] = "accepted"
    document["parties"].append({"id": IDENTITY, "party_kind": "person", "name": "Test reviewer"})
    document["reviews"] = [
        {
            "id": "review:fixture",
            "reviews": "assertion:example-path",
            "reviewer": IDENTITY,
            "review_status": "accepted",
            "justification": "Synthetic reversible decision.",
        }
    ]
    source.write_text(yaml.safe_dump(document, sort_keys=False))
    original = source.read_bytes()
    folder = tmp_path / "Correctable route"
    with running() as url:
        model_id = project(url, folder, source)
        selected = selection(url, model_id)
        payload = changes(selected, "rejected")
        payload.pop("feasibility")
        payload.pop("impacts")
        payload["reviews"][0] = {
            "assertion_id": "assertion:example-path",
            "review_id": "review:fixture",
            "verdict": "rejected",
            "rationale": "Synthetic reversible decision.",
        }
        status, _, rejected = call(url, "/reviews/changes", "POST", payload)
        assert status == 200, rejected
        assert rejected["risk"]["assessments"][0]["routes"] == []
        assert not rejected["review_targets"]["routes"][0]["effective"]
    with running() as url:
        status, _, opened = call(url, "/workspace/host/open-project", "POST", {"path": str(folder)})
        assert status == 200 and opened["model_id"] == model_id
        selected["revision"] = "v002"
        status, _, context = call(url, "/reviews/context", "POST", selected)
        assert status == 200 and context["permitted_actions"]["correct_own_review"], context
        assert "review_target_not_effective" in context["problems"]
        payload["expected_revision"] = "v002"
        payload["reviews"][0]["verdict"] = "accepted"
        status, _, restored = call(url, "/reviews/changes", "POST", payload)
        assert status == 200, restored
        assert restored["risk"]["assessments"][0]["routes"]
        selected["revision"] = "v003"
        status, _, context = call(url, "/reviews/context", "POST", selected)
        assert status == 200, context
        assert [
            (item["revision"], item["review"]["review_status"]) for item in context["history"]
        ] == [
            ("v001", "accepted"),
            ("v002", "rejected"),
            ("v003", "accepted"),
        ]
        status, _, previous = call(
            url, "/reviews/refresh", "POST", {**selected, "revision": "v002"}
        )
        assert status == 200 and previous == rejected
        assert (folder / "original.yaml").read_bytes() == source.read_bytes() == original


def test_overlapping_review_targets_cannot_change_another_threats_saved_rating(tmp_path, source):
    document = yaml.safe_load(source.read_text())
    original_path = document["attack_paths"][0]
    original_threat = original_path["realizes_threat"]
    document["attack_paths"].append(
        {
            **deepcopy(original_path),
            "id": "attack-path:other",
            "realizes_threat": "threat-instance:other",
        }
    )
    document["threat_instances"].append(
        {
            **deepcopy(document["threat_instances"][0]),
            "id": "threat-instance:other",
        }
    )
    document["risk_scores"].append(
        {
            **deepcopy(document["risk_scores"][0]),
            "id": "risk-score:other",
            "threat": "threat-instance:other",
            "attack_paths": ["attack-path:other"],
            "impact": {"safety": "major"},
        }
    )
    document["assertions"].append(
        {
            **deepcopy(document["assertions"][0]),
            "id": "assertion:rejected-link",
            "subject": "attack-path:other",
            "object": original_threat,
            "assertion_status": "accepted",
        }
    )
    document["parties"].append({"id": IDENTITY, "party_kind": "person", "name": "Test reviewer"})
    document["reviews"] = [
        {
            "id": "review:rejected-link",
            "reviews": "assertion:rejected-link",
            "reviewer": IDENTITY,
            "review_status": "rejected",
            "justification": "Synthetic rejected relationship.",
        }
    ]
    source.write_text(yaml.safe_dump(document, sort_keys=False))
    original = source.read_bytes()
    folder = tmp_path / "Isolated ratings"
    with running() as url:
        model_id = project(url, folder, source)
        selected = selection(url, model_id)
        status, _, before = call(url, "/reviews/refresh", "POST", selected)
        assert status == 200, before
        target = next(
            t for t in before["review_targets"]["routes"] if t["threat_id"] == original_threat
        )
        assert target["route"]["rating_paths"] == [original_path["id"]]
        untouched = snapshot(folder)
        payload = changes(selected)
        payload["feasibility"] = [{"attack_path_id": "attack-path:other", "rating": "medium"}]
        status, _, error = call(url, "/reviews/changes", "POST", payload)
        assert status == 422 and error["error"]["code"] == "validation_error", error
        assert snapshot(folder) == untouched
        payload["feasibility"] = [{"attack_path_id": original_path["id"], "rating": "high"}]
        status, _, saved = call(url, "/reviews/changes", "POST", payload)
        assert status == 200 and saved["revision"] == "v002", saved
    with running() as url:
        status, _, opened = call(url, "/workspace/host/open-project", "POST", {"path": str(folder)})
        assert status == 200 and opened["model_id"] == model_id
        selected["revision"] = "v002"
        status, _, reopened = call(url, "/reviews/refresh", "POST", selected)
        assert status == 200 and reopened == saved
        other = next(
            a for a in reopened["risk"]["assessments"] if a["threat"] == "threat-instance:other"
        )
        assert other["derived_risk"]["safety"] == 2
        status, _, context = call(
            url,
            "/reviews/context",
            "POST",
            {
                **selected,
                "threat_id": "threat-instance:other",
                "route_id": other["routes"][0]["id"],
            },
        )
        assert status == 200, context
        assert (
            context["attack_paths"][0]["attack_feasibility"] == original_path["attack_feasibility"]
        )
        assert (folder / "original.yaml").read_bytes() == source.read_bytes() == original


@pytest.mark.parametrize("ai_enabled", [False, True])
def test_merged_serve_keeps_review_import_and_optional_ai_on_one_server(
    monkeypatch, source, tmp_path, ai_enabled
):
    from types import SimpleNamespace

    from engine.api import ai_routes, server

    service = SimpleNamespace(
        llm=SimpleNamespace(model="test-only-model", url="http://127.0.0.1:11434"),
        status=lambda: {"enabled": True, "ready": False, "reason": "test-only"},
    )
    monkeypatch.setattr(ai_routes, "AiService", lambda: service)
    original_factory = server.make_desktop_server
    captured = []
    ready = threading.Event()
    serving = threading.Event()
    errors = []

    def capture(*args, **kwargs):
        httpd = original_factory(*args, **kwargs)
        captured.append(httpd)
        original_serve = httpd.serve_forever

        def announce():
            serving.set()
            ready.set()
            original_serve()

        httpd.serve_forever = announce
        return httpd

    monkeypatch.setattr(server, "make_desktop_server", capture)

    def run():
        try:
            server.serve(
                port=0,
                host_token=TOKEN,
                reviewer_identity=IDENTITY,
                import_enabled=True,
                ai_enabled=ai_enabled,
            )
        except Exception as exc:
            errors.append(exc)
            ready.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        assert ready.wait(5) and not errors, errors
        httpd = captured[0]
        url = f"http://127.0.0.1:{httpd.server_address[1]}"
        status, _, ai = call(url, "/ai/status")
        assert status == 200 and ai["enabled"] is ai_enabled
        status, _, imported = call(url, "/import/sbom", "POST", upload())
        assert status == 200 and imported["counts"]["components"] == 17, imported
        model_id = project(url, tmp_path / "Merged routes", source)
        status, _, saved = call(url, "/reviews/changes", "POST", changes(selection(url, model_id)))
        assert status == 200 and saved["revision"] == "v002", saved
    finally:
        if captured:
            if serving.is_set():
                captured[0].shutdown()
            else:
                captured[0].server_close()
        thread.join(timeout=5)
    assert not errors and not thread.is_alive(), errors
