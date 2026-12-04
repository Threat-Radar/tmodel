"""Executable #310 handoff examples; no real human review is recorded."""

import json
import os
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import yaml
from review_support import PRINCIPAL, MemoryWorkspace
from test_review_score_creation import assertion_damage, creation, threat_only, threat_selection
from test_review_service import request, review

from engine import review_service
from engine.review_service import ReviewService
from engine.review_workspace import ReviewError
from engine.risk import MATRIX_ID

EXAMPLES = Path(__file__).parents[1] / "examples/human-review"


def test_first_score_contract_is_the_services_actual_answer(monkeypatch):
    monkeypatch.setattr(review_service, "uuid4", lambda: "fixture-first-assessment")
    doc = yaml.safe_load((EXAMPLES / "first-risk-score.yaml").read_text())
    workspace = MemoryWorkspace(doc)
    service = ReviewService(workspace)
    view = service.refresh_model(
        {"model_id": "local:one", "revision": "r1", "matrix": MATRIX_ID}, PRINCIPAL
    )
    route = view["review_targets"]["routes"][0]
    selected = {
        "model_id": "local:one",
        "revision": "r1",
        "matrix": MATRIX_ID,
        "threat_id": route["threat_id"],
        "route_id": route["route"]["id"],
    }
    payload = {
        "note": (
            "Proposed #310 backend contract: synthetic test judgments, not human sign-offs. "
            "Frontend agreement/integration is separate."
        ),
        "context_before": {
            "request": selected,
            "response": service.get_review_context(selected, PRINCIPAL),
        },
    }
    save = {
        **{k: v for k, v in selected.items() if k != "revision"},
        "expected_revision": "r1",
        "create_risk_score": {
            "damage_scenario_id": "damage:d",
            "stakeholder_id": None,
            "values": {"safety": "severe", "privacy": "major"},
        },
        "feasibility": [{"attack_path_id": "path:a", "rating": "medium"}],
        "reviews": [
            {
                "assertion_id": "assertion:path",
                "verdict": "accepted",
                "rationale": "Synthetic input for API integration testing only.",
            }
        ],
    }
    saved = service.save_model_changes(save, PRINCIPAL)
    payload["save"] = {"request": save, "response": saved}
    after = {**selected, "revision": saved["revision"]}
    payload["context_after"] = {
        "request": after,
        "response": service.get_review_context(after, PRINCIPAL),
    }
    try:
        service.save_model_changes(save, PRINCIPAL)
    except ReviewError as error:
        payload["stale_retry"] = {"request": save, "status": 409, "response": error.to_dict()}
    assert payload["stale_retry"]["response"]["error"]["code"] == "revision_conflict"
    target = EXAMPLES / "first-risk-score-contract.json"
    if os.environ.get("TMODEL_UPDATE_FIXTURES") == "1":
        target.write_text(json.dumps(payload, indent=2) + "\n")
    assert json.loads(target.read_text()) == payload


def test_impact_only_and_blocked_contract_examples_are_actual_service_answers(monkeypatch):
    monkeypatch.setattr(review_service, "uuid4", lambda: "fixture-impact-only")
    ws = MemoryWorkspace(threat_only())
    service = ReviewService(ws)
    selected = threat_selection(ws)
    payload = {
        "note": (
            "Synthetic #310 review-fix examples, not human sign-offs. "
            "Explicit route_id:null is impact-only; "
            "route reviews/feasibility still require an exact route."
        ),
        "source_model": deepcopy(ws.versions["r1"]),
        "refresh_before": {
            "request": selected,
            "response": service.refresh_model(selected, PRINCIPAL),
        },
        "context_before": {
            "request": selected,
            "response": service.get_review_context(selected, PRINCIPAL),
        },
    }
    create = {**threat_selection(ws, True), "create_risk_score": creation()}
    saved = service.save_ratings(create, PRINCIPAL)
    payload["create"] = {"request": create, "response": saved}
    after = threat_selection(ws)
    payload["context_after"] = {
        "request": after,
        "response": service.get_review_context(after, PRINCIPAL),
    }
    update = {
        **threat_selection(ws, True),
        "impacts": [
            {
                "risk_score_id": saved["created_risk_score_id"],
                "damage_scenario_id": "damage:d",
                "stakeholder_id": None,
                "values": {"privacy": "major"},
            }
        ],
    }
    payload["exact_id_update"] = {
        "request": update,
        "response": service.save_ratings(update, PRINCIPAL),
    }
    blocked = {}
    for name in (
        "permission",
        "readonly",
        "damage_scope",
        "software_stakeholder",
        "route_required",
    ):
        doc = threat_only()
        if name == "damage_scope":
            del doc["threat_instances"][0]["realizes_damage"]
        blocked_ws = MemoryWorkspace(doc, editable=name != "readonly")
        actor = (
            replace(PRINCIPAL, actions=frozenset({"read"})) if name == "permission" else PRINCIPAL
        )
        blocked_service = ReviewService(blocked_ws)
        selected = threat_selection(blocked_ws)
        data = {**threat_selection(blocked_ws, True), "create_risk_score": creation()}
        if name == "software_stakeholder":
            data["create_risk_score"]["stakeholder_id"] = "party:agent"
        if name == "route_required":
            data["feasibility"] = [{"attack_path_id": "path:a", "rating": "high"}]
        example = {
            "context": {
                "request": selected,
                "response": blocked_service.get_review_context(selected, actor),
            },
            "request": data,
        }
        before = deepcopy(blocked_ws.versions)
        try:
            blocked_service.save_model_changes(data, actor)
        except ReviewError as error:
            example.update(
                status=403 if error.code == "permission_denied" else 422,
                response=error.to_dict(),
            )
        assert "response" in example and blocked_ws.versions == before
        blocked[name] = example
    # The damage scope is initially allowed, then a combined review invalidates it.
    scope_ws = MemoryWorkspace(assertion_damage())
    scope_service = ReviewService(scope_ws)
    selected = request(scope_ws)
    data = {
        **request(scope_ws, True),
        "create_risk_score": creation(),
        "reviews": [review("rejected", assertion_id="assertion:damage", review_id="review:damage")],
    }
    example = {
        "source_model": deepcopy(scope_ws.versions["r1"]),
        "context_before": {
            "request": selected,
            "response": scope_service.get_review_context(selected, PRINCIPAL),
        },
        "request": data,
    }
    before = deepcopy(scope_ws.versions)
    try:
        scope_service.save_model_changes(data, PRINCIPAL)
    except ReviewError as error:
        example.update(status=422, response=error.to_dict())
    assert "response" in example and scope_ws.versions == before
    blocked["final_candidate_scope"] = example
    payload["blocked"] = blocked
    target = EXAMPLES / "first-risk-score-impact-only-contract.json"
    if os.environ.get("TMODEL_UPDATE_FIXTURES") == "1":
        target.write_text(json.dumps(payload, indent=2) + "\n")
    assert json.loads(target.read_text()) == payload
