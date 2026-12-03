"""First impact assessments through real HTTP, schema validation and YAML revisions."""

from copy import deepcopy

import pytest
import yaml
from review_support import PRINCIPAL, MemoryWorkspace
from test_review_api import TOKEN, call, running
from test_review_project_integration import changes, project, selection
from test_review_project_integration import running as projects_running
from test_review_score_creation import assertion_damage, creation, unrated
from test_review_service import request
from test_workspace_api import call as project_call
from workspace_support import EXAMPLE, EXAMPLES, snapshot

from engine.api.reviews import ReviewAPI
from engine.review_service import ReviewService
from engine.risk import MATRIX_ID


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


def test_threat_only_assessment_persists_and_updates_after_restart(tmp_path):
    source = tmp_path / "Imported threat without a route.yaml"
    document = yaml.safe_load((EXAMPLES / EXAMPLE).read_bytes())
    for key in ("attack_paths", "attack_steps", "assertions", "risk_scores"):
        del document[key]
    source.write_text(yaml.safe_dump(document, sort_keys=False))
    original = source.read_bytes()
    folder = tmp_path / "Impact-only project"
    with projects_running() as url:
        model_id = project(url, folder, source)
        selected = {"model_id": model_id, "revision": "v001", "matrix": MATRIX_ID}
        status, _, views = project_call(url, "/reviews/refresh", "POST", selected)
        assert status == 200 and views["review_targets"]["routes"] == [], views
        target = views["review_targets"]["threats"][0]
        assert target == {"threat_id": "threat-instance:example", "route_id": None}
        selected.update(target)
        status, _, context = project_call(url, "/reviews/context", "POST", selected)
        assert status == 200 and context["route"] is None, context
        assert context["permitted_actions"]["create_risk_score"]
        assert not context["permitted_actions"]["save_feasibility"]
        payload = {
            **{k: v for k, v in selected.items() if k != "revision"},
            "expected_revision": "v001",
            "create_risk_score": {
                "damage_scenario_id": "damage-scenario:example",
                "stakeholder_id": None,
                "values": {"safety": "major"},
            },
        }
        status, _, saved = project_call(url, "/reviews/ratings", "POST", payload)
        assert status == 200 and saved["revision"] == "v002", saved
        score_id = saved["created_risk_score_id"]
        assessment = saved["risk"]["assessments"][0]
        assert assessment["routes"] == []
        assert all(value is None for value in assessment["derived_risk"].values())
        assert (folder / "original.yaml").read_bytes() == original
    with projects_running() as url:
        status, _, opened = project_call(
            url, "/workspace/host/open-project", "POST", {"path": str(folder)}
        )
        assert status == 200 and opened["model_id"] == model_id
        selected["revision"] = "v002"
        status, _, context = project_call(url, "/reviews/context", "POST", selected)
        assert status == 200 and context["risk_scores"][0]["id"] == score_id, context
        assert context["permitted_actions"]["save_impacts"]
        update = {
            **{k: v for k, v in selected.items() if k != "revision"},
            "expected_revision": "v002",
            "impacts": [
                {
                    "risk_score_id": score_id,
                    "damage_scenario_id": "damage-scenario:example",
                    "stakeholder_id": None,
                    "values": {"privacy": "severe"},
                }
            ],
        }
        status, _, updated = project_call(url, "/reviews/ratings", "POST", update)
        assert status == 200 and updated["revision"] == "v003", updated
        stored = yaml.safe_load((folder / "versions/v003.yaml").read_bytes())
        assert stored["risk_scores"][0]["impact"] == {"safety": "major", "privacy": "severe"}
        assert "attack_paths" not in stored and "assertions" not in stored
        before = snapshot(folder)
        assert project_call(url, "/reviews/ratings", "POST", update)[0] == 409
        assert snapshot(folder) == before


def test_final_candidate_scope_failure_leaves_real_workspace_unchanged(tmp_path):
    source = tmp_path / "Assertion-only damage.yaml"
    source.write_text(yaml.safe_dump(assertion_damage(), sort_keys=False))
    folder = tmp_path / "Atomic scope check"
    with projects_running() as url:
        model_id = project(url, folder, source)
        selected = selection(url, model_id)
        before = snapshot(folder)
        payload = {
            **{k: v for k, v in selected.items() if k != "revision"},
            "expected_revision": "v001",
            "create_risk_score": creation(),
            "reviews": [
                {
                    "assertion_id": "assertion:damage",
                    "verdict": "rejected",
                    "rationale": "Synthetic rejection that conflicts with the prior acceptance.",
                }
            ],
            "feasibility": [{"attack_path_id": "path:a", "rating": "high"}],
        }
        status, _, refused = project_call(url, "/reviews/changes", "POST", payload)
        assert status == 422 and refused["error"]["code"] == "validation_error", refused
        assert refused["error"]["fields"][0]["field"] == "damage_scenario_id"
        assert snapshot(folder) == before
