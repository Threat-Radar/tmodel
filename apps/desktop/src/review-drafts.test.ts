import { describe, expect, it } from "vitest";
import contract from "../../../engine/examples/human-review/contract.json";
import revisions from "./fixtures/human-review-revisions.json";
import { parseReviewContext, parseRevisionViews, REVIEW_MATRIX, TEXT_LIMIT, type ContextRequest, type ReviewContext } from "./review-contract";
import {
  clearSaved,
  confirmedSave,
  draftChangeCount,
  planSave,
  reviewValues,
  RouteDraft,
  setFeasibility,
  setImpact,
  setReviewField,
  snapshot,
} from "./review-drafts";

const r1 = () => parseReviewContext(contract.context.response, contract.context.request as ContextRequest);
const r2 = () => parseReviewContext(revisions.context_r2.response, revisions.context_r2.request as ContextRequest);
const draftFor = (context: ReviewContext) => new RouteDraft(context.threat.id, context.route?.id ?? null, context.revision);

describe("review drafts", () => {
  it("keeps only what differs from the recorded values", () => {
    const context = r1();
    const draft = draftFor(context);
    setFeasibility(context, draft, "path:a", "high");
    setImpact(context, draft, "risk:r", "privacy", "major");
    expect(draftChangeCount(draft)).toBe(2);
    setFeasibility(context, draft, "path:a", "low");
    setImpact(context, draft, "risk:r", "privacy", "negligible");
    expect(draft.empty).toBe(true);
  });

  it("sends only the changed impact categories, with the score's own damage and stakeholder", () => {
    const context = r1();
    const draft = draftFor(context);
    setImpact(context, draft, "risk:r", "safety", null);
    const plan = planSave(context, draft, REVIEW_MATRIX);
    expect(plan.request.impacts).toEqual([{ risk_score_id: "risk:r", damage_scenario_id: "damage:d", stakeholder_id: "party:reviewer", values: { safety: null } }]);
    expect(plan.request.reviews).toBeUndefined();
    expect(plan.request.feasibility).toBeUndefined();
  });

  it("refuses a decision without a verdict or rationale, or a text over the limit, and sends nothing", () => {
    const context = r1();
    const draft = draftFor(context);
    setReviewField(context, draft, "assertion:path", "rationale", "   ");
    setReviewField(context, draft, "assertion:path", "annotation", "a".repeat(TEXT_LIMIT + 1));
    const plan = planSave(context, draft, REVIEW_MATRIX);
    expect(plan.problems.map((problem) => problem.field)).toEqual(["verdict", "rationale", "annotation"]);
    expect(plan.request.reviews).toBeUndefined();
  });

  it("corrects the reviewer's own review by its id, keeping or clearing the annotation as asked", () => {
    const context = r2();
    expect(reviewValues(context, undefined, "assertion:path")).toMatchObject({
      verdict: "accepted",
      rationale: "Test-only human input supplied by the test client.",
      annotation: "Synthetic contract example",
    });
    const draft = draftFor(context);
    setReviewField(context, draft, "assertion:path", "verdict", "rejected");
    let plan = planSave(context, draft, REVIEW_MATRIX);
    // Omitting the annotation keeps the recorded note.
    expect(plan.request.reviews).toEqual([{
      assertion_id: "assertion:path",
      verdict: "rejected",
      rationale: "Test-only human input supplied by the test client.",
      review_id: "review:fixture-review",
    }]);
    setReviewField(context, draft, "assertion:path", "annotation", "");
    plan = planSave(context, draft, REVIEW_MATRIX);
    expect(plan.request.reviews?.[0].annotation).toBe("");
  });

  it("does not offer what the session may not do", () => {
    const context = { ...r1(), permitted_actions: { ...r1().permitted_actions, submit_review: false, save_feasibility: false } };
    const draft = draftFor(context);
    setReviewField(context, draft, "assertion:path", "verdict", "accepted");
    setFeasibility(context, draft, "path:a", "high");
    expect(draft.feasibility.size).toBe(0);
    setFeasibility(r1(), draft, "path:a", "high");
    const plan = planSave(context, draft, REVIEW_MATRIX);
    expect(plan.problems.map((problem) => problem.message)).toEqual([
      "This session cannot record this review.",
      "This session cannot change feasibility ratings.",
    ]);
  });

  it("keeps but does not send changes for targets the version no longer has", () => {
    const context = r1();
    const draft = draftFor(context);
    draft.feasibility.set("path:gone", "high");
    draft.impacts.set("risk:gone", new Map([["safety", "major"]]));
    const plan = planSave(context, draft, REVIEW_MATRIX);
    expect(plan.stale).toEqual(["path:gone", "risk:gone"]);
    expect(plan.changes).toBe(0);
    expect(draftChangeCount(draft)).toBe(2);
  });


  it("keeps an invalidated feasibility draft while planning permitted review and impact changes", () => {
    const original = r1();
    const draft = draftFor(original);
    setFeasibility(original, draft, "path:a", "high");
    const request = { ...contract.context.request, revision: "r2" };
    const context = parseReviewContext(revisions.assertion_only.rejected.context, request);
    setFeasibility(context, draft, "path:unrelated", "medium");
    setReviewField(context, draft, "assertion:path", "verdict", "accepted");
    setImpact(context, draft, "risk:r", "privacy", "major");
    const plan = planSave(context, draft, REVIEW_MATRIX);
    expect(plan.problems).toEqual([]);
    expect(plan.stale).toEqual(["path:a"]);
    expect(plan.request).toMatchObject({
      expected_revision: "r2",
      reviews: [{ review_id: "review:initial", verdict: "accepted" }],
      impacts: [{ risk_score_id: "risk:r", values: { privacy: "major" } }],
    });
    expect(plan.request).not.toHaveProperty("feasibility");
    clearSaved(draft, snapshot(draft, plan.request));
    expect(draft.feasibility).toEqual(new Map([["path:a", "high"]]));
  });

  it("reconciles exact successor evidence and preserves ratings edited since submission", () => {
    const context = r1();
    const successor = r2();
    const draft = draftFor(context);
    setFeasibility(context, draft, "path:a", "high");
    setImpact(context, draft, "risk:r", "privacy", "major");
    setImpact(context, draft, "risk:r", "safety", "moderate");
    const ratingsOnly = planSave(context, draft, REVIEW_MATRIX).request;
    const review = successor.reviews[0];
    setReviewField(context, draft, "assertion:path", "verdict", "accepted");
    setReviewField(context, draft, "assertion:path", "rationale", review.justification!);
    setReviewField(context, draft, "assertion:path", "annotation", review.description!);
    const { request } = planSave(context, draft, REVIEW_MATRIX);
    const submitted = snapshot(draft, request);
    const views = parseRevisionViews(revisions.save_r2.response, { model_id: request.model_id, revision: "r2" });
    expect(confirmedSave(submitted, request, "r3", context.reviewer_id, successor, views).empty).toBe(true);
    expect(confirmedSave(submitted, request, "r2", context.reviewer_id, undefined, {
      ...views, reviewTargets: { ...views.reviewTargets, routes: [] },
    }).empty).toBe(true);
    expect(confirmedSave(snapshot(draft, ratingsOnly), ratingsOnly, "r2", context.reviewer_id, successor, views).empty).toBe(true);
    const inherited = { ...successor, history: successor.history.map((entry) => ({ ...entry, revision: "r1" })) };
    expect(confirmedSave(submitted, request, "r2", context.reviewer_id, inherited, views).empty).toBe(true);
    setFeasibility(context, draft, "path:a", "medium");
    const confirmed = confirmedSave(submitted, request, "r2", context.reviewer_id, successor, views);
    expect(confirmed.feasibility.get("path:a")).toBe("high");
    expect(confirmed.impacts.get("risk:r")).toEqual(new Map([["privacy", "major"]]));
    clearSaved(draft, confirmed);
    expect(draft.feasibility.get("path:a")).toBe("medium");
    expect(draft.impacts.get("risk:r")).toEqual(new Map([["safety", "moderate"]]));
  });

  it("clears only what a save stored, keeping anything changed after the save began", () => {
    const context = r1();
    const draft = draftFor(context);
    setFeasibility(context, draft, "path:a", "high");
    setImpact(context, draft, "risk:r", "privacy", "major");
    const saved = snapshot(draft, planSave(context, draft, REVIEW_MATRIX).request);
    setImpact(context, draft, "risk:r", "privacy", "severe");
    clearSaved(draft, saved);
    expect(draft.feasibility.size).toBe(0);
    expect(draft.impacts.get("risk:r")?.get("privacy")).toBe("severe");
  });
});
