#!/usr/bin/env python3
"""Replay #303's synthetic source and proposed model through the existing review service."""

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "engine" / "tests")]

from engine.graph import AttackGraph  # noqa: E402
from engine.review_service import ReviewService  # noqa: E402
from engine.review_workspace import ReviewPrincipal  # noqa: E402
from engine.risk_routes import rated_routes  # noqa: E402
from review_support import MemoryWorkspace  # noqa: E402

FIXTURES = ROOT / "apps" / "desktop" / "src" / "fixtures"


def projection():
    contract = json.loads((FIXTURES / "ai-proposals-contract.json").read_text(encoding="utf-8"))
    example = contract["examples"]["attack_paths"]
    source = yaml.safe_load(example["request"]["body"]["model_text"])
    proposed = yaml.safe_load(example["answer"]["model_text"])
    workspace = MemoryWorkspace(source)
    workspace.versions["r2"] = proposed
    workspace.current = "r2"
    service = ReviewService(workspace)
    target = {"model_id": "local:one", "matrix": "annex-h-table-h8"}
    principal = ReviewPrincipal(
        "party:reviewer", frozenset({"local:one"}), frozenset({"read", "review", "rate"}),
        allow_party_creation=True,
    )

    views = {}
    for revision in workspace.versions:
        view = service.refresh_model({**target, "revision": revision}, principal)
        views[revision] = {key: view[key] for key in ("graph", "attack_paths", "risk")}
        views[revision]["model"] = view["report_data"]["model"]

    contexts = []
    graph = AttackGraph.from_dict(proposed)
    ratings = {path["id"]: path.get("attack_feasibility") for path in proposed["attack_paths"]}
    risk = views["r2"]["risk"]
    for threat in graph.threats():
        for route in rated_routes(graph, threat, ratings):
            request = {**target, "revision": "r2", "threat_id": threat, "route_id": route["id"]}
            context = service.get_review_context(request, principal)
            # Share the same calculation already recorded for /reviews/refresh.
            assert all(context["calculated_risk"][key] == risk[key] for key in
                       ("matrix", "count", "assessments"))
            del context["calculated_risk"]
            contexts.append(context)
    return {"views": views, "contexts": contexts}


if __name__ == "__main__":
    output = FIXTURES / "ai-proposals-revisions.json"
    expected = json.dumps(projection(), indent=1, ensure_ascii=False) + "\n"
    if sys.argv[1:] == ["--check"]:
        if output.read_text(encoding="utf-8") != expected:
            sys.exit(f"{output.name} is out of date")
        print(f"{output.name} is up to date")
    else:
        output.write_text(expected, encoding="utf-8")
