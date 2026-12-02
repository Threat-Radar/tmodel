"""Evidence rules shared by derived model consumers, without approving objects."""

import pytest

from engine.review import assertion_review_state


@pytest.mark.parametrize(
    ("verdict", "expected"),
    [("rejected", "rejected"), (" Changes-Requested ", "changes_requested"), (None, "unreviewed")],
)
def test_incomplete_contrary_human_evidence_cannot_be_hidden_by_valid_acceptance(verdict, expected):
    assertion = {"id": "assertion:a", "assertion_status": " Accepted "}
    reviews = [
        {
            "id": "review:yes",
            "reviews": "assertion:a",
            "reviewer": "party:human",
            "review_status": " ACCEPTED ",
            "justification": "Checked source and scope.",
        },
        {
            "id": "review:contrary",
            "reviews": "assertion:a",
            "reviewer": "party:human",
            "review_status": verdict,
        },
    ]
    parties = {"party:human": {"party_kind": "person"}}
    forward = assertion_review_state(assertion, reviews, parties)
    assert forward == assertion_review_state(assertion, reversed(reviews), parties)
    assert forward["status"] == expected
    assert not forward["reviewed"]
    assert forward["assertion_status"] == " Accepted "
    assert forward["review_ids"] == ["review:contrary", "review:yes"]


def test_another_assertions_review_cannot_approve_this_assertion():
    state = assertion_review_state(
        {"id": "assertion:a", "assertion_status": "accepted"},
        [
            {
                "id": "review:other",
                "reviews": "assertion:b",
                "reviewer": "party:human",
                "review_status": "accepted",
                "justification": "Checked a different claim.",
            }
        ],
        {"party:human": {"party_kind": "person"}},
    )
    assert state["status"] == "unreviewed"
    assert not state["reviewed"]
    assert state["review_ids"] == []


# The review of #303's fixes: each Review is looked up under the Assertion it reviews,
# not found again by scanning every Review for every statement and Assertion.


def _scanning_states(doc):
    """relationship_review_states as it was before the lookup: every Review scanned for
    every statement, and handed whole to assertion_review_state for every Assertion."""
    from engine.review import normalize_status

    reviews = doc.get("reviews") or []
    parties = {party["id"]: party for party in doc.get("parties") or []}
    groups = {}
    for assertion in doc.get("assertions") or []:
        key = tuple(assertion.get(name) for name in ("subject", "predicate", "object"))
        if all(isinstance(value, str) for value in key):
            groups.setdefault(key, []).append(assertion)
    result = {}
    for key, assertions in groups.items():
        ids = {assertion["id"] for assertion in assertions}
        matching = [
            review
            for review in reviews
            if isinstance(review.get("reviews"), str)
            and review.get("reviews") in ids
            and isinstance(review.get("reviewer"), str)
            and parties.get(review.get("reviewer"), {}).get("party_kind") == "person"
        ]
        verdicts = {normalize_status(review.get("review_status")) for review in matching}
        if "rejected" in verdicts:
            verdict = "rejected"
        elif "changes_requested" in verdicts:
            verdict = "changes_requested"
        else:
            verdict = next(iter(verdicts)) if len(verdicts) == 1 else "mixed" if verdicts else None
        recorded = {normalize_status(assertion.get("assertion_status")) for assertion in assertions}
        status = (
            "accepted"
            if "accepted" in recorded
            else next(iter(recorded))
            if len(recorded) == 1
            else "mixed"
        )
        accepted = any(assertion_review_state(a, reviews, parties)["reviewed"] for a in assertions)
        justified = all(
            isinstance(review.get("justification"), str) and bool(review["justification"].strip())
            for review in matching
        )
        result[key] = {
            "assertion_status": status or None,
            "review_status": verdict or None,
            "reviewed": accepted and verdicts == {"accepted"} and justified,
        }
    return result


def test_relationship_states_are_the_same_as_scanning_every_review():
    import random

    from engine.review import relationship_review_states

    rng = random.Random(303)
    statuses = ["accepted", "rejected", "proposed", "changes_requested", "Accepted", None]
    for _ in range(300):
        parties = [
            {
                "id": f"party:{n}",
                "name": f"P{n}",
                "party_kind": rng.choice(["person", "software_agent"]),
            }
            for n in range(3)
        ]
        assertions = [
            {
                "id": f"assertion:a{n}",
                "subject": rng.choice(["s1", "s2"]),
                "predicate": "mitigates",
                "object": rng.choice(["o1", "o2", 3]),
                "assertion_status": rng.choice(statuses[:4]),
            }
            for n in range(rng.randint(0, 6))
        ]
        reviews = [
            {
                "id": f"review:r{n}",
                "reviews": rng.choice([f"assertion:a{k}" for k in range(7)] + [None, ["x"]]),
                "reviewer": rng.choice(["party:0", "party:1", "party:2", "party:none", None]),
                "review_status": rng.choice(statuses),
                "justification": rng.choice(["Checked.", "", "  ", None]),
            }
            for n in range(rng.randint(0, 8))
        ]
        doc = {"parties": parties, "assertions": assertions, "reviews": reviews}
        assert relationship_review_states(doc) == _scanning_states(doc)


def test_each_assertion_is_handed_only_its_own_reviews(monkeypatch):
    from engine import review

    real = review.assertion_review_state
    handed = []

    def recording(assertion, reviews, parties):
        reviews = list(reviews)
        handed.append({r["reviews"] for r in reviews} <= {assertion["id"]})
        return real(assertion, reviews, parties)

    monkeypatch.setattr(review, "assertion_review_state", recording)
    doc = {
        "parties": [{"id": "party:p", "name": "P", "party_kind": "person"}],
        "assertions": [
            {"id": f"assertion:a{n}", "subject": "s", "predicate": "p", "object": f"o{n}"}
            for n in range(20)
        ],
        "reviews": [
            {
                "id": f"review:r{n}",
                "reviews": f"assertion:a{n % 20}",
                "reviewer": "party:p",
                "review_status": "accepted",
                "justification": "Checked.",
            }
            for n in range(60)
        ],
    }
    review.relationship_review_states(doc)
    assert handed and all(handed)
