"""First human impact assessments: exact scope, atomicity and unchanged provenance."""

from copy import deepcopy
from dataclasses import replace

import pytest
from review_support import PRINCIPAL, MemoryWorkspace, review_model
from test_review_service import request, review

from engine.review_service import ReviewService
from engine.review_workspace import ReviewError
from engine.risk import MATRIX_ID


def unrated():
    doc = review_model()
    del doc["risk_scores"]
    return doc


def creation(**overrides):
    return {
        "damage_scenario_id": "damage:d",
        "stakeholder_id": None,
        "values": {"safety": "severe"},
        **overrides,
    }


def test_first_impact_score_is_created_without_acceptance_or_inferred_inputs():
    ws = MemoryWorkspace(unrated())
    original = deepcopy(ws.versions["r1"])
    service = ReviewService(ws)
    context = service.get_review_context(request(ws), PRINCIPAL)
    assert context["permitted_actions"]["create_risk_score"]
    assert not context["permitted_actions"]["save_impacts"]
    assert context["risk_score_creation"]["damage_scenarios"] == [{"id": "damage:d"}]
    assert context["risk_score_creation"]["stakeholder_optional"]
    saved = service.save_ratings({**request(ws, True), "create_risk_score": creation()}, PRINCIPAL)
    score_id = saved["created_risk_score_id"]
    score = ws.versions["r2"]["risk_scores"][0]
    assert score == {
        "id": score_id,
        "threat": "threat:t",
        "damage_scenario": "damage:d",
        "impact": {"safety": "severe"},
    }
    assert ws.versions["r1"] == original
    assert ws.versions["r2"]["assertions"] == original["assertions"]
    assert ws.versions["r2"].get("reviews") == original.get("reviews")
    assessment = saved["risk"]["assessments"][0]
    assert assessment["derived_risk"] == {
        "safety": 3,
        "financial": None,
        "operational": None,
        "privacy": None,
    }
    assert not assessment["complete"]
    assert "mitigation_status_missing" in assessment["problems"]
    assert "feasibility" not in score and "risk" not in score and "attack_paths" not in score
    after = service.get_review_context(request(ws), PRINCIPAL)
    assert not after["permitted_actions"]["create_risk_score"]
    assert after["permitted_actions"]["save_impacts"]
    assert after["risk_scores"][0]["id"] == score_id


def test_creation_and_review_and_feasibility_are_one_revision_and_all_routes_count():
    doc = unrated()
    doc["attack_steps"].append({"id": "step:b"})
    doc["attack_paths"].append(
        {
            "id": "path:b",
            "steps": ["step:b"],
            "realizes_threat": "threat:t",
            "attack_feasibility": "high",
        }
    )
    ws = MemoryWorkspace(doc)
    service = ReviewService(ws)
    saved = service.save_model_changes(
        {
            **request(ws, True),
            "create_risk_score": creation(stakeholder_id="party:other"),
            "reviews": [review()],
            "feasibility": [{"attack_path_id": "path:a", "rating": "medium"}],
        },
        PRINCIPAL,
    )
    assert list(ws.versions) == ["r1", "r2"]
    assert saved["risk"]["assessments"][0]["derived_risk"]["safety"] == 5
    assert len(saved["risk"]["assessments"][0]["routes"]) == 2
    score = ws.versions["r2"]["risk_scores"][0]
    assert score["for_stakeholder"] == "party:other"
    assert "attack_paths" not in score  # never narrow the worst-path fold to the selected route
    assert ws.versions["r2"]["reviews"][0]["reviewer"] == PRINCIPAL.party_id
    assert ws.versions["r2"]["assertions"] == doc["assertions"]
    for view in ("graph", "risk", "attack_paths", "review_targets", "report_data"):
        assert saved[view]["revision"] == "r2" and saved[view]["model_id"] == "local:one"
    # Existing-score updates still use its exact server-generated identity and scope.
    updated = service.save_ratings(
        {
            **request(ws, True),
            "impacts": [
                {
                    "risk_score_id": score["id"],
                    "damage_scenario_id": "damage:d",
                    "stakeholder_id": "party:other",
                    "values": {"privacy": "major"},
                }
            ],
        },
        PRINCIPAL,
    )
    assert updated["risk"]["assessments"][0]["derived_risk"]["privacy"] == 4
    assert ws.versions["r3"]["risk_scores"][0]["impact"]["safety"] == "severe"


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "client:chosen"},
        {"risk": "1"},
        {"threat": "threat:foreign"},
        {"attack_paths": ["path:a"]},
        {"mitigation_status": "complete"},
        {"reviewer_id": "party:other"},
        {"for_stakeholder": "party:other"},
        {"damage_scenario_id": "missing"},
        {"damage_scenario_id": None},
        {"damage_scenario_id": ["damage:d"]},
        {"stakeholder_id": "party:missing"},
        {"stakeholder_id": []},
        {"values": {}},
        {"values": []},
        {"values": {"safety": True}},
        {"values": {"safety": "catastrophic"}},
        {"values": {"other": "major"}},
        {"values": {"safety": None}},
        {"values": {"financial": None, "privacy": None}},
    ],
)
def test_invalid_creation_is_atomic_even_with_other_valid_updates(changes):
    ws = MemoryWorkspace(unrated())
    before = deepcopy(ws.versions)
    with pytest.raises(ReviewError) as error:
        ReviewService(ws).save_model_changes(
            {
                **request(ws, True),
                "create_risk_score": creation(**changes),
                "reviews": [review()],
                "feasibility": [{"attack_path_id": "path:a", "rating": "high"}],
            },
            PRINCIPAL,
        )
    assert error.value.code == "validation_error"
    assert ws.versions == before and ws.current == "r1"


@pytest.mark.parametrize("value", [None, [], False, "auto"])
def test_creation_requires_an_explicit_object(value):
    ws = MemoryWorkspace(unrated())
    with pytest.raises(ReviewError):
        ReviewService(ws).save_ratings({**request(ws, True), "create_risk_score": value}, PRINCIPAL)
    assert ws.current == "r1"


def test_stakeholder_choice_is_required_even_when_it_is_explicitly_unknown():
    ws = MemoryWorkspace(unrated())
    value = creation()
    del value["stakeholder_id"]
    with pytest.raises(ReviewError, match="explicitly"):
        ReviewService(ws).save_ratings({**request(ws, True), "create_risk_score": value}, PRINCIPAL)
    assert ws.current == "r1"


def test_damage_must_be_effectively_linked_to_the_selected_threat():
    doc = unrated()
    doc["damage_scenarios"].append({"id": "damage:foreign"})
    ws = MemoryWorkspace(doc)
    with pytest.raises(ReviewError, match="linked to this threat"):
        ReviewService(ws).save_ratings(
            {
                **request(ws, True),
                "create_risk_score": creation(damage_scenario_id="damage:foreign"),
            },
            PRINCIPAL,
        )
    assert ws.current == "r1"
    del doc["threat_instances"][0]["realizes_damage"]
    ws = MemoryWorkspace(doc)
    context = ReviewService(ws).get_review_context(request(ws), PRINCIPAL)
    assert context["risk_score_creation"]["damage_scenarios"] == []
    assert context["risk_score_creation"]["problems"] == ["damage_scenario_required"]
    assert not context["permitted_actions"]["create_risk_score"]
    with pytest.raises(ReviewError):
        ReviewService(ws).save_ratings(
            {**request(ws, True), "create_risk_score": creation()}, PRINCIPAL
        )


@pytest.mark.parametrize(
    "editable,actions", [(False, PRINCIPAL.actions), (True, frozenset({"read"}))]
)
def test_creation_requires_an_editable_model_and_rating_permission(editable, actions):
    ws = MemoryWorkspace(unrated(), editable=editable)
    actor = replace(PRINCIPAL, actions=actions)
    service = ReviewService(ws)
    assert not service.get_review_context(request(ws), actor)["permitted_actions"][
        "create_risk_score"
    ]
    with pytest.raises(ReviewError) as error:
        service.save_ratings({**request(ws, True), "create_risk_score": creation()}, actor)
    assert error.value.code == "permission_denied" and ws.current == "r1"


def test_duplicate_creation_and_stale_replay_cannot_add_another_score():
    ws = MemoryWorkspace(unrated())
    service = ReviewService(ws)
    payload = {**request(ws, True), "create_risk_score": creation()}
    saved = service.save_ratings(payload, PRINCIPAL)
    before = deepcopy(ws.versions)
    with pytest.raises(ReviewError) as error:
        service.save_ratings(payload, PRINCIPAL)
    assert error.value.code == "revision_conflict"
    with pytest.raises(ReviewError, match="already has a RiskScore"):
        service.save_ratings({**request(ws, True), "create_risk_score": creation()}, PRINCIPAL)
    assert ws.versions == before and len(ws.versions["r2"]["risk_scores"]) == 1
    assert saved["created_risk_score_id"] == ws.versions["r2"]["risk_scores"][0]["id"]


def test_concurrent_creation_has_one_winner():
    from concurrent.futures import ThreadPoolExecutor

    ws = MemoryWorkspace(unrated())
    service = ReviewService(ws)
    payload = {**request(ws, True), "create_risk_score": creation()}

    def save():
        try:
            return service.save_ratings(payload, PRINCIPAL)["revision"]
        except ReviewError as error:
            return error.code

    with ThreadPoolExecutor(2) as executor:
        assert sorted(executor.map(lambda _: save(), range(2))) == ["r2", "revision_conflict"]
    assert len(ws.versions) == 2 and len(ws.versions["r2"]["risk_scores"]) == 1


def test_creation_failure_preserves_original_model():
    ws = MemoryWorkspace(unrated())
    ws.fail_save = True
    with pytest.raises(ReviewError) as error:
        ReviewService(ws).save_ratings(
            {**request(ws, True), "create_risk_score": creation()}, PRINCIPAL
        )
    assert error.value.code == "save_failure"
    assert ws.current == "r1" and "risk_scores" not in ws.versions["r1"]


def test_existing_assessment_in_another_stakeholder_scope_is_never_replaced():
    ws = MemoryWorkspace()
    before = deepcopy(ws.versions)
    service = ReviewService(ws)
    assert not service.get_review_context(request(ws), PRINCIPAL)["permitted_actions"][
        "create_risk_score"
    ]
    with pytest.raises(ReviewError, match="already has a RiskScore"):
        service.save_ratings(
            {**request(ws, True), "create_risk_score": creation(stakeholder_id="party:other")},
            PRINCIPAL,
        )
    assert ws.versions == before


@pytest.mark.parametrize(
    "verdict,available", [("accepted", True), ("rejected", False), (None, False)]
)
def test_damage_choices_follow_effective_assertions(verdict, available):
    doc = unrated()
    del doc["threat_instances"][0]["realizes_damage"]
    doc["assertions"].append(
        {
            "id": "assertion:damage",
            "subject": "threat:t",
            "predicate": "realizes_damage",
            "object": "damage:d",
            "assertion_status": "accepted",
        }
    )
    if verdict:
        doc["reviews"] = [
            {
                "id": "review:damage",
                "reviews": "assertion:damage",
                "reviewer": PRINCIPAL.party_id,
                "review_status": verdict,
                "justification": "Synthetic input.",
            }
        ]
    ws = MemoryWorkspace(doc)
    context = ReviewService(ws).get_review_context(request(ws), PRINCIPAL)
    assert context["permitted_actions"]["create_risk_score"] is available
    if available:
        ReviewService(ws).save_ratings(
            {**request(ws, True), "create_risk_score": creation()}, PRINCIPAL
        )
        assert ws.versions["r2"]["assertions"] == doc["assertions"]
    else:
        with pytest.raises(ReviewError, match="linked to this threat"):
            ReviewService(ws).save_ratings(
                {**request(ws, True), "create_risk_score": creation()}, PRINCIPAL
            )
        assert ws.current == "r1"


def test_existing_other_threat_score_is_unchanged():
    doc = unrated()
    original = review_model()["risk_scores"][0]
    doc["threat_instances"].append({"id": "threat:other", "realizes_damage": "damage:d"})
    other = {**deepcopy(original), "threat": "threat:other", "attack_paths": []}
    doc["risk_scores"] = [other]
    ws = MemoryWorkspace(doc)
    ReviewService(ws).save_ratings(
        {**request(ws, True), "create_risk_score": creation()}, PRINCIPAL
    )
    assert ws.versions["r2"]["risk_scores"][0] == other
    assert len(ws.versions["r2"]["risk_scores"]) == 2


def test_new_host_reviewer_is_not_implicitly_selected_as_stakeholder():
    doc = unrated()
    doc["parties"] = [p for p in doc["parties"] if p["id"] != PRINCIPAL.party_id]
    ws = MemoryWorkspace(doc)
    actor = replace(PRINCIPAL, allow_party_creation=True)
    service = ReviewService(ws)
    context = service.get_review_context(request(ws), actor)
    assert PRINCIPAL.party_id not in {
        p["id"] for p in context["risk_score_creation"]["stakeholders"]
    }
    with pytest.raises(ReviewError):
        service.save_ratings(
            {**request(ws, True), "create_risk_score": creation(stakeholder_id=PRINCIPAL.party_id)},
            actor,
        )
    assert ws.current == "r1"
    service.save_ratings({**request(ws, True), "create_risk_score": creation()}, actor)
    assert "for_stakeholder" not in ws.versions["r2"]["risk_scores"][0]
    assert any(
        p["id"] == PRINCIPAL.party_id and p["party_kind"] == "person"
        for p in ws.versions["r2"]["parties"]
    )


def test_null_score_collection_and_explicit_null_categories_are_supported():
    doc = unrated()
    doc["risk_scores"] = None
    ws = MemoryWorkspace(doc)
    saved = ReviewService(ws).save_ratings(
        {
            **request(ws, True),
            "create_risk_score": creation(values={"safety": "major", "privacy": None}),
        },
        PRINCIPAL,
    )
    assert saved["risk"]["assessments"][0]["derived_risk"]["privacy"] is None
    assert ws.versions["r2"]["risk_scores"][0]["impact"] == {"safety": "major", "privacy": None}


def test_creation_cannot_be_mixed_with_updates_to_existing_impacts():
    ws = MemoryWorkspace(unrated())
    with pytest.raises(ReviewError, match="creation values"):
        ReviewService(ws).save_model_changes(
            {
                **request(ws, True),
                "create_risk_score": creation(),
                "impacts": [{"risk_score_id": "risk:forged"}],
            },
            PRINCIPAL,
        )
    assert ws.current == "r1"


def threat_selection(ws, saving=False, **overrides):
    return {
        "model_id": "local:one",
        "expected_revision" if saving else "revision": ws.current,
        "matrix": MATRIX_ID,
        "threat_id": "threat:t",
        "route_id": None,
        **overrides,
    }


def threat_only():
    doc = unrated()
    del doc["attack_paths"]
    del doc["attack_steps"]
    del doc["assertions"]
    return doc


def assertion_damage():
    doc = unrated()
    del doc["threat_instances"][0]["realizes_damage"]
    doc["assertions"].append(
        {
            "id": "assertion:damage",
            "subject": "threat:t",
            "predicate": "realizes_damage",
            "object": "damage:d",
            "assertion_status": "accepted",
        }
    )
    doc["reviews"] = [
        {
            "id": "review:damage",
            "reviews": "assertion:damage",
            "reviewer": PRINCIPAL.party_id,
            "review_status": "accepted",
            "justification": "Synthetic input for the original damage scope.",
        }
    ]
    return doc


@pytest.mark.parametrize("direct_link_remains", [False, True])
def test_creation_revalidates_damage_after_combined_review_changes(direct_link_remains):
    doc = assertion_damage()
    if direct_link_remains:
        doc["threat_instances"][0]["realizes_damage"] = "damage:d"
    ws = MemoryWorkspace(doc)
    before = deepcopy(ws.versions)
    payload = {
        **request(ws, True),
        "create_risk_score": creation(),
        "reviews": [review("rejected", assertion_id="assertion:damage", review_id="review:damage")],
        "feasibility": [{"attack_path_id": "path:a", "rating": "high"}],
    }
    if direct_link_remains:
        saved = ReviewService(ws).save_model_changes(payload, PRINCIPAL)
        assert saved["created_risk_score_id"]
        assert saved["risk"]["assessments"][0]["derived_risk"]["safety"] == 5
    else:
        with pytest.raises(ReviewError) as error:
            ReviewService(ws).save_model_changes(payload, PRINCIPAL)
        assert error.value.code == "validation_error"
        assert error.value.field == "damage_scenario_id"
        assert ws.versions == before and ws.current == "r1"


def test_threat_only_target_is_discoverable_and_supports_first_and_exact_id_updates():
    ws = MemoryWorkspace(threat_only())
    service = ReviewService(ws)
    views = service.refresh_model(threat_selection(ws), PRINCIPAL)
    assert views["review_targets"]["routes"] == []
    assert views["review_targets"]["threats"] == [{"threat_id": "threat:t", "route_id": None}]
    context = service.get_review_context(threat_selection(ws), PRINCIPAL)
    assert context["route"] is None
    assert context["assertions"] == context["attack_paths"] == []
    assert context["permitted_actions"]["create_risk_score"]
    assert not context["permitted_actions"]["submit_review"]
    assert not context["permitted_actions"]["save_feasibility"]
    saved = service.save_ratings(
        {**threat_selection(ws, True), "create_risk_score": creation()}, PRINCIPAL
    )
    score_id = saved["created_risk_score_id"]
    assert saved["risk"]["assessments"][0]["derived_risk"] == dict.fromkeys(
        ("safety", "financial", "operational", "privacy")
    )
    assert ws.versions["r2"]["risk_scores"][0]["impact"] == {"safety": "severe"}
    after = service.get_review_context(threat_selection(ws), PRINCIPAL)
    assert after["permitted_actions"]["save_impacts"]
    assert not after["permitted_actions"]["create_risk_score"]
    service.save_ratings(
        {
            **threat_selection(ws, True),
            "impacts": [
                {
                    "risk_score_id": score_id,
                    "damage_scenario_id": "damage:d",
                    "stakeholder_id": None,
                    "values": {"privacy": "major"},
                }
            ],
        },
        PRINCIPAL,
    )
    assert ws.versions["r3"]["risk_scores"][0]["impact"] == {"safety": "severe", "privacy": "major"}


@pytest.mark.parametrize(
    "update",
    [
        {"feasibility": [{"attack_path_id": "path:a", "rating": "high"}]},
        {"reviews": [review()]},
    ],
)
def test_threat_target_never_grants_path_review_or_feasibility_writes(update):
    ws = MemoryWorkspace(unrated())  # Even if a real route exists elsewhere in this model.
    before = deepcopy(ws.versions)
    with pytest.raises(ReviewError):
        ReviewService(ws).save_model_changes(
            {**threat_selection(ws, True), "create_risk_score": creation(), **update}, PRINCIPAL
        )
    assert ws.versions == before


@pytest.mark.parametrize("route_id", ["route:forged", "", False, []])
def test_invalid_route_cannot_fall_back_to_threat_scope(route_id):
    ws = MemoryWorkspace(threat_only())
    with pytest.raises(ReviewError):
        ReviewService(ws).save_ratings(
            {**threat_selection(ws, True, route_id=route_id), "create_risk_score": creation()},
            PRINCIPAL,
        )
    assert ws.current == "r1"


def test_threat_scope_requires_explicit_null_and_an_existing_threat():
    ws = MemoryWorkspace(threat_only())
    payload = {**threat_selection(ws, True), "create_risk_score": creation()}
    del payload["route_id"]
    with pytest.raises(ReviewError):
        ReviewService(ws).save_ratings(payload, PRINCIPAL)
    with pytest.raises(ReviewError):
        ReviewService(ws).save_ratings(
            {**payload, "route_id": None, "threat_id": "threat:missing"}, PRINCIPAL
        )
    assert ws.current == "r1"


@pytest.mark.parametrize(
    "kind,eligible",
    [("person", True), ("organization", True), ("software_agent", False), (None, False)],
)
def test_stakeholder_eligibility_is_engine_owned(kind, eligible):
    doc = unrated()
    party = {"id": "party:candidate", **({"party_kind": kind} if kind else {})}
    doc["parties"].append(party)
    ws = MemoryWorkspace(doc)
    service = ReviewService(ws)
    context = service.get_review_context(request(ws), PRINCIPAL)
    choices = {p["id"] for p in context["risk_score_creation"]["stakeholders"]}
    assert (party["id"] in choices) is eligible
    assert "party:agent" not in choices
    if eligible:
        service.save_ratings(
            {**request(ws, True), "create_risk_score": creation(stakeholder_id=party["id"])},
            PRINCIPAL,
        )
        assert ws.versions["r2"]["risk_scores"][0]["for_stakeholder"] == party["id"]
    else:
        with pytest.raises(ReviewError) as error:
            service.save_ratings(
                {**request(ws, True), "create_risk_score": creation(stakeholder_id=party["id"])},
                PRINCIPAL,
            )
        assert error.value.field == "stakeholder_id" and ws.current == "r1"


def test_legacy_software_stakeholder_score_is_preserved_and_can_be_updated():
    doc = review_model()
    doc["risk_scores"][0]["for_stakeholder"] = "party:agent"
    ws = MemoryWorkspace(doc)
    service = ReviewService(ws)
    context = service.get_review_context(threat_selection(ws), PRINCIPAL)
    assert context["risk_scores"][0]["for_stakeholder"] == "party:agent"
    service.save_ratings(
        {
            **threat_selection(ws, True),
            "impacts": [
                {
                    "risk_score_id": "risk:r",
                    "damage_scenario_id": "damage:d",
                    "stakeholder_id": "party:agent",
                    "values": {"safety": "major"},
                }
            ],
        },
        PRINCIPAL,
    )
    score = ws.versions["r2"]["risk_scores"][0]
    assert score["id"] == "risk:r" and score["for_stakeholder"] == "party:agent"
    assert score["impact"]["safety"] == "major"
