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
} from "./review-contract";
import { planSave, RouteDraft, setFeasibility, setImpact, setReviewField } from "./review-drafts";

const contextRequest = contract.context.request as ContextRequest;

describe("review contract (#289 examples)", () => {
  it("reads the context example for exactly the requested model, revision, threat and route", () => {
    const context = parseReviewContext(contract.context.response, contextRequest);
    expect(context.revision).toBe("r1");
    expect(context.reviewer_id).toBe("party:reviewer");
    expect(context.route.id).toBe(contextRequest.route_id);
    expect(context.route.rating_paths).toEqual(["path:a"]);
    expect(context.assertions.map((assertion) => [assertion.subject, assertion.predicate, assertion.object]))
      .toEqual([["path:a", "realizes_threat", "threat:t"]]);
    const actions = contract.context.response.permitted_actions;
    // The backend may add capabilities before their forms ship. Verify all
    // existing permissions without requiring this client to adopt a new one.
    expect(context.permitted_actions).toEqual({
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

  it("keeps the existing client compatible with first-score context and saved views", () => {
    const before = parseReviewContext(firstScore.context_before.response, firstScore.context_before.request);
    expect(before.risk_scores).toEqual([]);
    expect(before.permitted_actions.save_impacts).toBe(false);
    expect(firstScore.context_before.response.permitted_actions.create_risk_score).toBe(true);
    const views = parseRevisionViews(firstScore.save.response, { model_id: "local:one", notRevision: "r1" });
    expect(views.risk.assessments[0].derived_risk).toEqual({ safety: 4, privacy: 3, financial: null, operational: null });
    const after = parseReviewContext(firstScore.context_after.response, firstScore.context_after.request);
    expect(after.permitted_actions.save_impacts).toBe(true);
    expect(after.risk_scores[0].id).toBe(firstScore.save.response.created_risk_score_id);
  });

  it("refreshes impact-only saved views without inventing a route or calculated risk", () => {
    // The old route context parser is unchanged; #305 adopts the new null
    // selection separately. Its existing view parser can still render the save.
    const views = parseRevisionViews(impactOnly.create.response, { model_id: "local:one", notRevision: "r1" });
    expect(views.reviewTargets.routes).toEqual([]);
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
    const draft = new RouteDraft(context.threat.id, context.route.id, context.revision);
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
