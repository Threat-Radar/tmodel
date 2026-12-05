// #290 contract tests: the screens' parsing and requests against #289's real
// examples (engine/examples/human-review/contract.json) and the review
// service's own r1 refresh and r2 context (fixtures/human-review-revisions.json).
import { describe, expect, it } from "vitest";
import contract from "../../../engine/examples/human-review/contract.json";
import revisions from "./fixtures/human-review-revisions.json";
import firstScore from "../../../engine/examples/human-review/first-risk-score-contract.json";
import impactOnly from "../../../engine/examples/human-review/first-risk-score-impact-only-contract.json";
import { buildModelReport } from "./model-report";
import {
  parseReviewContext,
  parseRevisionViews,
  REVIEW_MATRIX,
  ReviewApiError,
  reviewErrorFromResponse,
  type ContextRequest,
  type SaveRequest,
} from "./review-contract";
import { confirmedSave, draftChangeCount, editCreation, planSave, RouteDraft, setFeasibility, setImpact, setReviewField, snapshot } from "./review-drafts";

const contextRequest = contract.context.request as ContextRequest;

describe("review contract (#289 examples)", () => {
  it("reads the context example for exactly the requested model, revision, threat and route", () => {
    const context = parseReviewContext(contract.context.response, contextRequest);
    expect(context.revision).toBe("r1");
    expect(context.reviewer_id).toBe("party:reviewer");
    expect(context.route?.id).toBe(contextRequest.route_id);
    expect(context.route?.rating_paths).toEqual(["path:a"]);
    expect(context.assertions.map((assertion) => [assertion.subject, assertion.predicate, assertion.object]))
      .toEqual([["path:a", "realizes_threat", "threat:t"]]);
    const actions = contract.context.response.permitted_actions;
    expect(context.permitted_actions).toEqual({
      create_risk_score: false,
      submit_review: actions.submit_review,
      save_feasibility: actions.save_feasibility,
      save_impacts: actions.save_impacts,
      correct_own_review: actions.correct_own_review,
      accept_proposal: actions.accept_proposal,
    });
    expect(context.risk_scores[0].impact.privacy).toBe("negligible");
    expect(context.calculated_risk.assessments[0].derived_risk).toEqual({ safety: 3, financial: 2, operational: 2, privacy: 1 });
    expect(REVIEW_MATRIX).toBe(contextRequest.matrix);
  });

  it("validates routed first-score context and the exact saved score receipt", () => {
    const before = parseReviewContext(firstScore.context_before.response, firstScore.context_before.request);
    expect(before.risk_scores).toEqual([]);
    expect(before.permitted_actions.save_impacts).toBe(false);
    expect(before.permitted_actions.create_risk_score).toBe(true);
    const create = firstScore.save.request.create_risk_score as SaveRequest["create_risk_score"];
    const expected = { model_id: "local:one", notRevision: "r1", creation: { ...create!, threat_id: before.threat.id } };
    const views = parseRevisionViews(firstScore.save.response, expected);
    expect(views.createdRiskScoreId).toBe(firstScore.save.response.created_risk_score_id);
    expect(() => parseRevisionViews({ ...firstScore.save.response, created_risk_score_id: "risk:other" }, expected)).toThrow(/receipt/);
    expect(views.risk.assessments[0].derived_risk).toEqual({ safety: 4, privacy: 3, financial: null, operational: null });
    const after = parseReviewContext(firstScore.context_after.response, firstScore.context_after.request);
    expect(after.permitted_actions.save_impacts).toBe(true);
    expect(after.risk_scores[0].id).toBe(firstScore.save.response.created_risk_score_id);
  });

  it("refreshes impact-only saved views without inventing a route or calculated risk", () => {
    const request = impactOnly.context_before.request;
    const response = impactOnly.context_before.response;
    const context = parseReviewContext(response, request);
    expect(context.route).toBeNull();
    expect(context.permitted_actions).toMatchObject({ create_risk_score: true, save_feasibility: false,
      submit_review: false, correct_own_review: false });
    expect(context.risk_score_creation?.stakeholders.map(({ id }) => id)).toEqual(["party:reviewer", "party:other"]);
    expect(() => parseReviewContext(response, { ...request, route_id: "" })).toThrow(/another route/);
    expect(() => parseReviewContext({ ...response,
      permitted_actions: { ...response.permitted_actions, submit_review: true },
    }, request)).toThrow(/impact-only/);
    const views = parseRevisionViews(impactOnly.create.response, { model_id: "local:one", notRevision: "r1" });
    expect(views.reviewTargets.routes).toEqual([]);
    expect(views.reviewTargets.threats).toEqual([{ threat_id: request.threat_id, route_id: null }]);
    expect(views.attackPaths).toEqual([]);
    expect(views.risk.assessments[0]).toMatchObject({
      id: impactOnly.create.response.created_risk_score_id,
      impact: { safety: "severe" },
      derived_risk: { safety: null, financial: null, operational: null, privacy: null },
    });
  });

  it("refuses a context for another revision, route or threat, or without permitted actions", () => {
    const response = contract.context.response;
    expect(() => parseReviewContext(response, { ...contextRequest, revision: "r2" })).toThrow(/another model or revision/);
    expect(() => parseReviewContext(response, { ...contextRequest, route_id: "route:other" })).toThrow(/another route/);
    expect(() => parseReviewContext(response, { ...contextRequest, threat_id: "threat:other" })).toThrow(/another threat/);
    const { permitted_actions: _actions, ...withoutActions } = response;
    expect(() => parseReviewContext(withoutActions, contextRequest)).toThrow(/permitted actions/);
  });

  it("reads the r2 context the engine gives after the contract's save, with the reviewer's own review", () => {
    const request = revisions.context_r2.request as ContextRequest;
    const context = parseReviewContext(revisions.context_r2.response, request);
    expect(context.reviews).toEqual([expect.objectContaining({ id: "review:fixture-review", reviewer: "party:reviewer", review_status: "accepted" })]);
    expect(context.history.map((entry) => entry.revision)).toEqual(["r2"]);
    expect(context.permitted_actions.correct_own_review).toBe(true);
    expect(context.permitted_actions.accept_proposal).toBe(false);
  });

  it("reads the save response as one revision's views, all tagged r2", () => {
    const views = parseRevisionViews(revisions.save_r2.response, { model_id: "local:one", notRevision: "r1" });
    expect(views.revision).toBe("r2");
    expect(views.graph.nodes).toHaveLength(10);
    expect(views.attackPaths.map((response) => response.goal)).toEqual(["threat:t"]);
    expect(views.risk.assessments[0].derived_risk).toEqual({ safety: 5, financial: 4, operational: 3, privacy: 4 });
    expect(views.reportInput.model.kind_label).toBe("Editable local model");
    // The existing report builder reads report_data as it is.
    const report = buildModelReport(views.reportInput);
    expect(report.attackPaths.map((row) => row.id)).toEqual(["path:a"]);
  });

  it("refuses views that disagree about their revision, or a save that names its own starting revision", () => {
    const response = revisions.save_r2.response;
    expect(() => parseRevisionViews({ ...response, risk: { ...response.risk, revision: "r1" } }, { model_id: "local:one" }))
      .toThrow(/risk view belongs to another revision/);
    expect(() => parseRevisionViews(response, { model_id: "local:one", notRevision: "r2" })).toThrow(/started from/);
    expect(() => parseRevisionViews(response, { model_id: "local:two" })).toThrow(/another model/);
    expect(() => parseRevisionViews({ ...response, report_data: { ...response.report_data, attackPaths: [] } }, { model_id: "local:one" }))
      .toThrow(/different models/);
  });

  it("reads the engine's r1 refresh: the same model before the save", () => {
    const request = revisions.refresh_r1.request;
    expect(request).toEqual({ ...contract.refresh_request, revision: "r1" });
    const views = parseRevisionViews(revisions.refresh_r1.response, { model_id: request.model_id, revision: request.revision });
    expect(views.risk.assessments[0].derived_risk).toEqual({ safety: 3, financial: 2, operational: 2, privacy: 1 });
  });


  it("validates the exact review inventory and accepts an empty inventory for an empty model", () => {
    const before = parseRevisionViews(revisions.refresh_r1.response, { model_id: "local:one", revision: "r1" });
    expect(before.reviewTargets).toMatchObject({
      model_id: "local:one", revision: "r1",
      routes: [{ threat_id: contextRequest.threat_id, route: { id: contextRequest.route_id }, effective: true, assertion_ids: ["assertion:path"] }],
    });
    const empty = parseRevisionViews(revisions.empty.response, { model_id: "local:one", revision: "r1" });
    expect(empty.reviewTargets.routes).toEqual([]);
    expect(empty.attackPaths).toEqual([]);
  });

  it("rejects missing, malformed, and mixed-scope inventory responses", () => {
    const answer = revisions.refresh_r1.response;
    const inventory = answer.review_targets;
    const [entry] = inventory.routes;
    const bad = [
      undefined, { ...inventory, revision: "r2" }, { ...inventory, model_id: "local:two" },
      { ...inventory, routes: [] }, { ...inventory, routes: [entry, entry] },
      ...[
        { threat_id: "threat:wrong" }, { assertion_ids: ["path:a"] }, { assertion_ids: ["assertion:path", "assertion:path"] },
        { assertion_ids: [" "] }, { effective: "true" }, { effective: false },
        { route: { ...entry.route, id: "" } }, { route: { ...entry.route, rating_paths: [] } },
        { route: { ...entry.route, steps: ["step:wrong"] } }, { route: { ...entry.route, feasibility: undefined } },
      ].map((change) => ({ ...inventory, routes: [{ ...entry, ...change }] })),
    ];
    for (const review_targets of bad) {
      expect(() => parseRevisionViews({ ...answer, review_targets }, { model_id: "local:one", revision: "r1" }))
        .toThrow(ReviewApiError);
    }
    const report_data = { ...answer.report_data, graph: { ...answer.report_data.graph, revision: "r2" } };
    expect(() => parseRevisionViews({ ...answer, report_data }, { model_id: "local:one" }))
      .toThrow(/report graph belongs to another revision/);
  });

  it("retains an inactive Assertion without adding effective paths, graph links or risk", () => {
    const { rejected, corrected } = revisions.assertion_only;
    const views = parseRevisionViews(rejected.views, { model_id: "local:one", revision: "r2" });
    const restored = parseRevisionViews(corrected.views, { model_id: "local:one", revision: "r3" });
    expect(views.reviewTargets.routes).toMatchObject([{
      effective: false, assertion_ids: ["assertion:path"],
      route: { id: contextRequest.route_id, feasibility: null, rating_paths: [] },
    }]);
    expect(views.attackPaths.flatMap((response) => response.paths)).toEqual([]);
    expect(views.risk.assessments[0].routes).toEqual([]);
    expect(views.risk.assessments[0].derived_risk.safety).toBeNull();
    const edge = views.graph.edges.find((edge) => edge.relationship_type === "realizes_threat");
    expect(edge).toMatchObject({ authored: false, assertions: [{ effective_status: "rejected", human_reviewed: false }] });
    expect(restored.reviewTargets.routes[0]).toMatchObject({ effective: true, route: { id: contextRequest.route_id } });
    expect(views.graph.nodes.find((node) => node.id === "path:a")?.properties.attack_feasibility).toBe("high");
    expect(restored.risk.assessments[0].derived_risk.safety).toBe(5);
  });

  it("rejects a context that claims feasibility owners outside the selected route", () => {
    const request = { ...contextRequest, revision: "r2" };
    const response = revisions.assertion_only.rejected.context;
    expect(() => parseReviewContext({ ...response, attack_paths: [{ id: "path:b", attack_feasibility: "low" }] }, request))
      .toThrow(/feasibility owners/);
    expect(() => parseReviewContext({
      ...response, permitted_actions: { ...response.permitted_actions, save_feasibility: true },
    }, request)).toThrow(/feasibility owners/);
    expect(() => parseReviewContext({
      ...response, risk_scores: [{ ...response.risk_scores[0], threat: "threat:other" }],
    }, request)).toThrow(/another target/);
  });

  it("builds exactly the contract's save request from the same review and ratings", () => {
    const context = parseReviewContext(contract.context.response, contextRequest);
    const draft = new RouteDraft(context.threat.id, context.route?.id ?? null, context.revision);
    const review = contract.save.request.reviews[0];
    setReviewField(context, draft, review.assertion_id, "verdict", review.verdict);
    setReviewField(context, draft, review.assertion_id, "rationale", review.rationale);
    setReviewField(context, draft, review.assertion_id, "annotation", review.annotation);
    setFeasibility(context, draft, "path:a", "high");
    setImpact(context, draft, "risk:r", "privacy", "major");
    const plan = planSave(context, draft, REVIEW_MATRIX);
    expect(plan.problems).toEqual([]);
    expect(plan.request).toEqual(contract.save.request);
  });

  it("classifies every error example and keeps its fields and current revision", () => {
    const statuses: Record<string, number> = { validation_error: 422, permission_denied: 403, revision_conflict: 409, save_failure: 503 };
    const errors = contract.errors.map((example) => reviewErrorFromResponse(statuses[example.error.code], example));
    expect(errors.map((error) => error.kind)).toEqual(["validation", "permission", "conflict", "save_failure"]);
    expect(errors[0].details.fields).toEqual([{ field: "rationale", message: "Explain the review decision." }]);
    expect(errors[2].details.currentRevision).toBe("r2");
    expect(errors.every((error) => error instanceof ReviewApiError && error.message.length > 0)).toBe(true);
    expect(reviewErrorFromResponse(503, { error: { code: "workspace_failure", message: "Editable review sessions are not configured." } }).kind)
      .toBe("unavailable");
    expect(reviewErrorFromResponse(500, undefined)).toMatchObject({ kind: "unexpected", message: "The engine answered HTTP 500." });
  });
});

describe("first-assessment draft recovery", () => {
  it.each([false, true])("preserves another principal's matching score (with feasibility: %s)", (withFeasibility) => {
    const request = firstScore.save.request as SaveRequest;
    const before = parseReviewContext(firstScore.context_before.response, firstScore.context_before.request);
    const reader = parseReviewContext(firstScore.context_after.response, firstScore.context_after.request);
    const author = "party:other";
    const after = { ...reader,
      reviews: reader.reviews.map((review) => ({ ...review, reviewer: author })),
      history: reader.history.map((entry) => ({ ...entry, review: { ...entry.review, reviewer: author } })),
    };
    const views = parseRevisionViews(firstScore.save.response, { model_id: request.model_id, notRevision: request.expected_revision });
    const draft = new RouteDraft(request.threat_id, request.route_id, request.expected_revision);
    editCreation(before, draft, "damage", request.create_risk_score!.damage_scenario_id, null);
    editCreation(before, draft, "stakeholder", "null", null);
    editCreation(before, draft, "initial-impact", "severe", "safety");
    editCreation(before, draft, "initial-impact", "major", "privacy");
    if (withFeasibility) setFeasibility(before, draft, "path:a", "medium");
    const plan = planSave(before, draft, REVIEW_MATRIX);
    expect(plan.problems).toEqual([]);
    expect(confirmedSave(snapshot(draft, plan.request), plan.request, after.revision,
      before.reviewer_id, after, views).empty).toBe(true);
  });

  it("matches all combined changes in the immediate successor before clearing any first-assessment input", () => {
    const request = firstScore.save.request as SaveRequest;
    const before = parseReviewContext(firstScore.context_before.response, firstScore.context_before.request);
    const after = parseReviewContext(firstScore.context_after.response, firstScore.context_after.request);
    const views = parseRevisionViews(firstScore.save.response, { model_id: request.model_id, notRevision: request.expected_revision });
    const draft = new RouteDraft(request.threat_id, request.route_id, request.expected_revision);
    editCreation(before, draft, "damage", request.create_risk_score!.damage_scenario_id, null);
    editCreation(before, draft, "stakeholder", "null", null);
    editCreation(before, draft, "initial-impact", "severe", "safety");
    editCreation(before, draft, "initial-impact", "major", "privacy");
    for (const review of request.reviews ?? []) {
      setReviewField(before, draft, review.assertion_id, "verdict", review.verdict);
      setReviewField(before, draft, review.assertion_id, "rationale", review.rationale);
    }
    for (const rating of request.feasibility ?? []) setFeasibility(before, draft, rating.attack_path_id, rating.rating);
    const plan = planSave(before, draft, REVIEW_MATRIX);
    expect(plan.problems).toEqual([]);
    expect(plan.request).toMatchObject(request);
    expect(plan.request).not.toHaveProperty("impacts");
    const submitted = snapshot(draft, plan.request);
    expect(draftChangeCount(confirmedSave(submitted, plan.request, after.revision, before.reviewer_id, after, views)))
      .toBe(draftChangeCount(submitted));
    expect(confirmedSave(submitted, plan.request, after.revision, before.reviewer_id, { ...after, reviews: [] }, views).empty)
      .toBe(true);
    expect(confirmedSave(submitted, plan.request, after.revision, before.reviewer_id, { ...after,
      risk_scores: after.risk_scores.map((score) => ({ ...score, for_stakeholder: "party:other" })),
    }, views).empty).toBe(true);
  });
});
