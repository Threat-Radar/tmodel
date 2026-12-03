"""First impact assessments through real HTTP, schema validation and YAML revisions."""

from copy import deepcopy

import pytest
import yaml
from review_support import PRINCIPAL, MemoryWorkspace
from test_review_api import TOKEN, call, running
from test_review_project_integration import changes, project, selection
from test_review_project_integration import running as projects_running
from test_review_score_creation import creation, unrated
from test_review_service import request
from test_workspace_api import call as project_call
from workspace_support import EXAMPLE, EXAMPLES, snapshot

from engine.api.reviews import ReviewAPI
from engine.review_service import ReviewService


@pytest.mark.parametrize("route", ["/reviews/ratings", "/reviews/changes"])
def test_authenticated_http_creation_and_stale_retry(route):
    workspace = MemoryWorkspace(unrated())
    api = ReviewAPI(ReviewService(workspace), {TOKEN: PRINCIPAL})
    with running(api) as url:
        payload = {**request(workspace, True), "create_risk_score": creation()}
        status, _, refused = call(url, route, payload, {"Authorization": "Bearer forged-session"})
        assert status == 403 and workspace.current == "r1", refused
        status, _, saved = call(url, route, payload)
        assert status == 200 and saved["created_risk_score_id"], saved
        before = deepcopy(workspace.versions)
        status, _, stale = call(url, route, payload)
        assert status == 409 and stale["error"]["current_revision"] == "r2", stale
        assert workspace.versions == before


def test_first_score_survives_restart_without_changing_existing_evidence(tmp_path):
    source = tmp_path / "AI-proposed-threat.yaml"
    document = yaml.safe_load((EXAMPLES / EXAMPLE).read_bytes())
    del document["risk_scores"]
    source.write_text(yaml.safe_dump(document, sort_keys=False))
    original = source.read_bytes()
    folder = tmp_path / "Human first assessment"
    with projects_running() as url:
        model_id = project(url, folder, source)
        selected = selection(url, model_id)
        status, _, context = project_call(url, "/reviews/context", "POST", selected)
        assert status == 200 and context["permitted_actions"]["create_risk_score"], context
        assert not context["permitted_actions"]["save_impacts"]
        payload = changes(selected)
        del payload["impacts"]
        payload["create_risk_score"] = {
            "damage_scenario_id": "damage-scenario:example",
            "stakeholder_id": "party:example-reviewer",
            "values": {"safety": "severe", "privacy": "major"},
        }
        status, _, saved = project_call(url, "/reviews/changes", "POST", payload)
        assert status == 200 and saved["revision"] == "v002", saved
        score_id = saved["created_risk_score_id"]
        stored = yaml.safe_load((folder / "versions/v002.yaml").read_bytes())
        assert stored["assertions"] == document["assertions"]
        assert len(stored["risk_scores"]) == 1 and stored["risk_scores"][0]["id"] == score_id
        assert stored["risk_scores"][0]["for_stakeholder"] == "party:example-reviewer"
        assert "mitigation_status" not in stored["risk_scores"][0]
        assert saved["risk"]["assessments"][0]["derived_risk"] == {
            "safety": 5,
            "financial": None,
            "operational": None,
            "privacy": 4,
        }
        for view in ("graph", "report_data", "attack_paths", "review_targets", "risk"):
            assert saved[view]["revision"] == "v002"
        before = snapshot(folder)
        assert project_call(url, "/reviews/changes", "POST", payload)[0] == 409
        assert snapshot(folder) == before
        status, _, after = project_call(
            url, "/reviews/context", "POST", {**selected, "revision": "v002"}
        )
        assert status == 200 and not after["permitted_actions"]["create_risk_score"], after
        assert after["permitted_actions"]["save_impacts"]
        assert after["risk_scores"][0]["id"] == score_id
    with projects_running() as url:
        status, _, opened = project_call(
            url, "/workspace/host/open-project", "POST", {"path": str(folder)}
        )
        assert status == 200 and opened["model_id"] == model_id
        status, _, reopened = project_call(
            url, "/reviews/refresh", "POST", {**selected, "revision": "v002"}
        )
        assert status == 200
        assert reopened == {
            key: value for key, value in saved.items() if key != "created_risk_score_id"
        }
        status, _, context = project_call(
            url, "/reviews/context", "POST", {**selected, "revision": "v002"}
        )
        assert status == 200 and context == after
        assert (folder / "original.yaml").read_bytes() == source.read_bytes() == original
        assert (folder / "versions/v001.yaml").read_bytes() == original
