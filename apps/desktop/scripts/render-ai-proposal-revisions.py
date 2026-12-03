#!/usr/bin/env python3
"""Replay #303's synthetic source and proposed model through the existing review service."""

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "engine" / "tests")]

from engine.review_service import ReviewService  # noqa: E402
from engine.review_workspace import ReviewPrincipal  # noqa: E402
from review_support import MemoryWorkspace  # noqa: E402

FIXTURES = ROOT / "apps" / "desktop" / "src" / "fixtures"
ENGINE_CONTRACT = ROOT / "engine" / "examples" / "ai-proposals" / "contract.json"


def projection(contract):
    example = contract["examples"]["attack_paths"]
    source = yaml.safe_load(example["request"]["body"]["model_text"])
    proposed = yaml.safe_load(example["answer"]["model_text"])
    workspace = MemoryWorkspace(source)
    workspace.versions["r2"] = proposed
    workspace.current = "r2"
    service = ReviewService(workspace)
    target = {"model_id": "local:one", "matrix": "annex-h-table-h8"}
    principal = ReviewPrincipal(
        "party:reviewer",
        frozenset({"local:one"}),
        frozenset({"read", "review", "rate"}),
        allow_party_creation=True,
    )

    views = {}
    for revision in workspace.versions:
        view = service.refresh_model({**target, "revision": revision}, principal)
        views[revision] = {
            key: view[key] for key in ("graph", "attack_paths", "risk", "review_targets")
        }
        views[revision]["model"] = view["report_data"]["model"]

    contexts = []
    risk = views["r2"]["risk"]
    for entry in views["r2"]["review_targets"]["routes"]:
        request = {
            **target,
            "revision": "r2",
            "threat_id": entry["threat_id"],
            "route_id": entry["route"]["id"],
        }
        context = service.get_review_context(request, principal)
        # Share the same calculation already recorded for /reviews/refresh.
        assert all(
            context["calculated_risk"][key] == risk[key]
            for key in ("matrix", "count", "assessments")
        )
        del context["calculated_risk"]
        contexts.append(context)
    return {"views": views, "contexts": contexts}


if __name__ == "__main__":
    contract = ENGINE_CONTRACT.read_bytes()
    revisions = json.dumps(projection(json.loads(contract)), indent=1, ensure_ascii=False) + "\n"
    outputs = {
        "ai-proposals-contract.json": contract,
        "ai-proposals-revisions.json": revisions.encode(),
    }
    for name, expected in outputs.items():
        output = FIXTURES / name
        if sys.argv[1:] == ["--check"]:
            if output.read_bytes() != expected:
                sys.exit(f"{name} is out of date")
            print(f"{name} is up to date")
        else:
            output.write_bytes(expected)
