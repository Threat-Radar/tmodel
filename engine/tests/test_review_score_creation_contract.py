"""Executable #310 handoff examples; no real human review is recorded."""

import json
import os
from pathlib import Path

import yaml
from review_support import PRINCIPAL, MemoryWorkspace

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
