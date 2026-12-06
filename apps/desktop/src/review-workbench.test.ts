// #290's review flow, end to end through the real controller, workbench and
// client, against the shared-example backend (project-mock.ts): open a project,
// select a path, review, rate, save, see every view refresh from the saved
// version, and each failure keep the unsaved input.
import { describe, expect, it, vi } from "vitest";
import contract from "../../../engine/examples/human-review/contract.json";
import impactOnly from "../../../engine/examples/human-review/first-risk-score-impact-only-contract.json";
import revisions from "./fixtures/human-review-revisions.json";
import sharedPath from "./fixtures/shared-attack-path.json";
import type { AppView } from "./app-navigation";
import { FakeDocument, target, tick, type FakeElement } from "./fake-dom.test-support";
import type { ModelSummary } from "./model-types";
import { ProjectController } from "./project-controller";
import { MOCK_ENGINE_BASE, MOCK_SESSION, MockProjectBackend, retag } from "./project-mock";
import { ProjectChrome } from "./project-view";
import { NO_REVIEW_SESSION, ReviewApiClient, type ReviewSessionSource } from "./review-client";
import { ReviewWorkbench } from "./review-workbench";
import { routeKey } from "./review-drafts";
import { projectVersionLabel } from "./revision-api";

/** The mock host's first project, as #288 names projects: project: and 32 hex digits. */
const ID = `project:${"1".padStart(32, "0")}`;
const SECOND_ID = `project:${"2".padStart(32, "0")}`;
const label = (version: string) => projectVersionLabel(ID, version);

const EXAMPLE: ModelSummary = {
  id: "mvp-01", file: "mvp-01.yaml", title: "Example model", description: null,
  kind: "mvp", kind_label: "Example", counts: {}, reviewed_threats: 0,
};
const SECOND_SOURCE = { kind: "example", file: "project-b.yaml", title: "Project B" } as const;

function harness({ session = MOCK_SESSION, backend = new MockProjectBackend(), fetchImpl }: {
  session?: ReviewSessionSource;
  backend?: MockProjectBackend;
  fetchImpl?: typeof fetch;
} = {}) {
  const doc = new FakeDocument();
  const workspace = doc.createElement("main");
  const panels = ["report", "paths", "library", "graph"].map(() => doc.createElement("section"));
  const client = new ReviewApiClient(session, MOCK_ENGINE_BASE, fetchImpl ?? backend.fetch);
  const shown: ModelSummary[] = [];
  const activated: AppView[] = [];
  let controller!: ProjectController;
  const chrome = new ProjectChrome(workspace.as(), panels.map((panel) => panel.as()), {
    selectVersion: (id) => void controller.viewVersion(id),
    navigate: (page) => controller.navigate(page),
    close: () => controller.close(),
    retry: () => controller.retry(),
    startProject: () => controller.startProjectFromFile(),
  }, doc.as());
  const reopenExample = vi.fn();
  controller = new ProjectController(backend.workspace, client, chrome, {
    showModel: async (model) => { shown.push(model); },
    activate: (view) => activated.push(view),
    currentView: () => activated[activated.length - 1],
    reopenExample,
    enterWorkspace: vi.fn(),
  });
  const workbench = new ReviewWorkbench(client, controller, doc.as());
  controller.attach(workbench);
  const panel = workbench.element as unknown as FakeElement;
  const region = (className: string) => panel.children.find((child) => child.classList.contains(className))!;
  return {
    doc, backend, controller, workbench, chrome, shown, activated, reopenExample,
    body: () => region("review-body").innerHTML,
    changes: () => region("review-changes").innerHTML,
    alert: () => region("review-alert"),
    recovery: () => region("review-notice"),
    route: () => region("review-route").children[1],
    status: () => region("review-status").textContent,
    save: () => region("review-actions").children[0],
    risk: () => (chrome.riskPanel as unknown as FakeElement).text,
    bar: () => (chrome.bar as unknown as FakeElement).text,
  };
}

type Harness = ReturnType<typeof harness>;

async function openForReview(h: Harness) {
  expect(await h.controller.createProject({ kind: "example", file: EXAMPLE.file, title: EXAMPLE.title })).toBe(true);
  h.workbench.pathChanged("path:a", "threat:t", label("v001"));
  h.controller.navigate("review");
  await tick();
}

function review(h: Harness) {
  h.workbench.handleChange(target({ "data-review-field": "verdict", "data-target": "assertion:path" }, { value: "accepted", checked: true }));
  h.workbench.handleInput(target({ "data-review-field": "rationale", "data-target": "assertion:path" }, { value: "Test-only human input supplied by the test client." }));
  h.workbench.handleInput(target({ "data-review-field": "annotation", "data-target": "assertion:path" }, { value: "Synthetic contract example" }));
}

function rate(h: Harness) {
  h.workbench.handleChange(target({ "data-review-field": "feasibility", "data-target": "path:a" }, { value: "high" }));
  h.workbench.handleChange(target({ "data-review-field": "impact", "data-target": "risk:r", "data-category": "privacy" }, { value: "major" }));
}

const saves = (h: Harness) => h.backend.requests.filter((request) => request.path === "/reviews/changes");
const reviewCalls = (h: Harness) => h.backend.requests.filter((request) => request.path.startsWith("/reviews/"));

describe("Review & Edit (#290)", () => {
  it("opens a project at its current version and shows it in every view through one model", async () => {
    const h = harness();
    await h.controller.createProject({ kind: "example", file: EXAMPLE.file, title: EXAMPLE.title });
    // The host step starts the project from the example's file; the app then reads it by id.
    expect(h.backend.steps).toEqual([{ kind: "create-project", from: { source_file: "mvp-01.yaml" } }]);
    expect(h.backend.requests.map((request) => request.path)).toEqual(["/workspace/models", "/workspace/versions", "/reviews/refresh"]);
    expect(reviewCalls(h)[0].body).toEqual({ model_id: ID, revision: "v001", matrix: "annex-h-table-h8" });
    expect(h.shown.map((model) => [model.file, model.title])).toEqual([[label("v001"), "mvp-01 (mock project)"]]);
    expect(h.bar()).toContain("Version 1 (Current)");
    expect(h.bar()).toContain("Current version");
  });

  it.each(["opening", "creating"])("keeps A's complete Risk Score view when %s B returns HTTP 503, then retries B", async (action) => {
    const backend = new MockProjectBackend();
    let fail = true;
    const fetchImpl: typeof fetch = async (input, init) => {
      const request = JSON.parse(String(init?.body ?? "{}"));
      if (new URL(String(input)).pathname !== "/reviews/refresh" || request.model_id !== SECOND_ID) {
        return backend.fetch(input, init);
      }
      if (fail) {
        return Response.json({ error: { code: "workspace_failure", message: "The workspace is unavailable." } }, { status: 503 });
      }
      const response = await backend.fetch(input, init);
      const answer = await response.json();
      answer.risk.assessments[0].derived_risk.safety = 5;
      return Response.json(answer);
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    review(h);
    h.controller.navigate("risk");
    const riskA = h.risk();
    if (action === "opening") {
      await backend.workspace.createProject(SECOND_SOURCE);
      vi.spyOn(backend.host, "hostProjectStep").mockResolvedValueOnce(SECOND_ID);
    }

    const switched = action === "opening" ? h.controller.openProject() : h.controller.createProject(SECOND_SOURCE);
    const failure = await switched.catch((error: Error) => error.message);
    expect(h.controller.openProjectVersions?.project.id).toBe(ID);
    expect(h.controller.target()).toMatchObject({ projectId: ID, editable: true });
    expect(h.shown.map((model) => model.id)).toEqual([ID]);
    expect(h.chrome.currentPage).toBe("risk");
    expect(h.chrome.riskPanel.hidden).toBe(false);
    expect(h.risk()).toBe(riskA);
    expect(h.bar()).toContain("Versions of mvp-01 (mock project)");
    expect(h.bar()).toContain("Could not open project-b (mock project): The workspace is unavailable.");
    expect(failure).toContain("Select Retry in the project bar.");
    expect(h.workbench.unsavedCount).toBe(1);

    fail = false;
    const stepCount = backend.steps.length;
    const retry = (h.chrome.bar as unknown as FakeElement).querySelector(".retry-button")!;
    expect(retry.hidden).toBe(false);
    retry.click();
    await tick();
    expect(backend.steps).toHaveLength(stepCount);
    expect(backend.models.size).toBe(2);
    expect(h.controller.target()?.projectId).toBe(SECOND_ID);
    expect(h.shown.map((model) => model.id)).toEqual([ID, SECOND_ID]);
    expect(h.bar()).toContain("Versions of project-b (mock project)");
    expect(h.chrome.riskPanel.hidden).toBe(false);
    expect(h.risk()).toContain("Safety 5");
    expect(h.risk()).not.toBe(riskA);
    expect(h.workbench.unsavedCount).toBe(0);

    expect(await h.controller.openProject()).toBe(true);
    h.controller.navigate("review");
    await tick();
    expect(h.controller.target()?.projectId).toBe(ID);
    expect(h.risk()).toBe(riskA);
    expect(h.body()).toContain("Synthetic contract example");
  });

  it("opens Help from the project menu and keeps the menu on Help when the app shows it", async () => {
    const h = harness();
    expect(await h.controller.createProject({ kind: "example", file: EXAMPLE.file, title: EXAMPLE.title })).toBe(true);
    h.controller.navigate("help");
    expect(h.activated[h.activated.length - 1]).toBe("help");
    expect(h.chrome.currentPage).toBe("help");
    h.controller.navigate("risk");
    expect(h.chrome.riskPanel.hidden).toBe(false);
    // The tour and the Help tab open Help through the app's navigation.
    h.controller.viewShown("help");
    expect(h.chrome.currentPage).toBe("help");
    expect(h.chrome.riskPanel.hidden).toBe(true);
  });

  it("drops delayed project and version responses after a newer project switch succeeds", async () => {
    const backend = new MockProjectBackend();
    const release = new Map<string, () => void>();
    const fetchImpl: typeof fetch = async (input, init) => {
      const request = JSON.parse(String(init?.body ?? "{}"));
      if (new URL(String(input)).pathname === "/reviews/refresh"
        && (request.model_id === SECOND_ID || request.revision === "v002")) {
        // Simulate transport that still delivers a response after abort.
        await new Promise<void>((resolve) => release.set(request.model_id, resolve));
      }
      return backend.fetch(input, init);
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    h.controller.navigate("risk");
    backend.addVersionElsewhere(ID);
    await h.controller.refreshVersions();
    const second = await backend.workspace.createProject(SECOND_SOURCE);
    const third = await backend.workspace.createProject({ ...SECOND_SOURCE, file: "project-c.yaml" });
    const olderVersion = h.controller.viewVersion("v002");
    const olderSwitch = h.controller.open(second!);
    expect([...release.keys()]).toEqual([ID, SECOND_ID]);
    expect(h.controller.target()?.projectId).toBe(ID);
    expect(await h.controller.open(third!)).toBe(true);
    const active = third!.project.id;
    const shownRisk = h.risk();

    release.get(SECOND_ID)!();
    release.get(ID)!();
    expect(await olderSwitch).toBe(false);
    expect(await olderVersion).toBe(false);
    expect(h.controller.target()?.projectId).toBe(active);
    expect(h.controller.openProjectVersions?.project.id).toBe(active);
    expect(h.shown.map((model) => model.id)).toEqual([ID, active]);
    expect(h.bar()).toContain("Versions of project-c (mock project)");
    expect(h.risk()).toBe(shownRisk);
    h.controller.navigate("review");
    await tick();
    expect(reviewCalls(h).filter((request) => request.path === "/reviews/context").pop()?.body)
      .toMatchObject({ model_id: active, revision: "v001" });
  });


  it("browses a rejected relationship without an effective path and corrects it after reopening", async () => {
    const h = harness({ backend: new MockProjectBackend({ startWith: "accepted" }) });
    await openForReview(h);
    const { route } = revisions.assertion_only.accepted.context;
    const selected = routeKey("threat:t", route.id);
    expect(h.route().value).toBe(selected);
    h.workbench.handleChange(target({ "data-review-field": "verdict", "data-target": "assertion:path" }, { value: "rejected", checked: true }));
    h.workbench.handleInput(target({ "data-review-field": "rationale", "data-target": "assertion:path" }, { value: "Synthetic rejection for the review workflow." }));
    h.workbench.handleChange(target({ "data-review-field": "feasibility", "data-target": "path:a" }, { value: "high" }));
    await h.workbench.save();
    h.workbench.pathChanged(undefined);
    await tick();
    expect(h.controller.target()?.views.attackPaths.flatMap((response) => response.paths)).toEqual([]);
    expect(h.route().value).toBe(selected);
    expect(h.body()).toContain("excluded from effective attack paths and risk");
    expect(h.body()).toContain("Correct your review");
    expect(h.body()).toContain('data-review-field="impact"');
    expect(h.body()).not.toContain('data-review-field="feasibility"');
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(true);

    h.controller.close();
    expect(await h.controller.openProject()).toBe(true);
    h.controller.navigate("review");
    await tick();
    expect(h.route().value).toBe(selected);
    expect(h.body()).toContain("Synthetic rejection for the review workflow.");
    h.workbench.handleChange(target({ "data-review-field": "verdict", "data-target": "assertion:path" }, { value: "accepted", checked: true }));
    h.workbench.handleInput(target({ "data-review-field": "rationale", "data-target": "assertion:path" }, { value: "Synthetic acceptance for the review workflow." }));
    await h.workbench.save();
    await tick();
    expect(saves(h).map((entry) => entry.body)).toMatchObject([
      {
        expected_revision: "v001",
        reviews: [{ assertion_id: "assertion:path", review_id: "review:initial", verdict: "rejected" }],
        feasibility: [{ attack_path_id: "path:a", rating: "high" }],
      },
      { expected_revision: "v002", reviews: [{ assertion_id: "assertion:path", review_id: "review:initial", verdict: "accepted" }] },
    ]);
    expect(h.route().value).toBe(selected);
    expect(h.controller.target()?.views.risk.assessments[0].derived_risk.safety).toBe(5);
    expect(h.body()).toContain("Review history (3)");
    expect(h.body()).toMatch(/Version 1.*?Accepted.*?Version 2.*?Rejected.*?Version 3.*?Accepted/s);
    expect(h.workbench.unsavedCount).toBe(0);
  });

  it("offers an empty state without requesting a review context for a new model", async () => {
    const h = harness({ backend: new MockProjectBackend({ startWith: "empty" }) });
    expect(await h.controller.openProject()).toBe(true);
    h.controller.navigate("review");
    await tick();
    expect(h.body()).toContain("This version has no review targets.");
    expect(h.route().value).toBe("");
    expect(reviewCalls(h).map((entry) => entry.path)).toEqual(["/reviews/refresh"]);
  });

  it("keeps an invalidated rating visible after loading a newer inactive route", async () => {
    const backend = new MockProjectBackend({ startWith: "accepted" });
    const h = harness({ backend });
    await openForReview(h);
    h.workbench.handleChange(target({ "data-review-field": "feasibility", "data-target": "path:a" }, { value: "high" }));
    const latest = backend.addVersionElsewhere(ID);
    await h.controller.refreshVersions();
    expect(await h.controller.viewVersion(latest)).toBe(true);
    await tick();
    expect(h.changes()).toContain("this rating will be omitted from the save");
    expect(h.workbench.unsavedCount).toBe(1);
    await h.workbench.save();
    expect(saves(h)).toHaveLength(0);
    expect(h.workbench.unsavedCount).toBe(1);
  });

  it("reviews, annotates and rates a route, then saves everything in one request", async () => {
    const h = harness();
    await openForReview(h);
    const form = h.body();
    expect(form).toContain('data-review-field="verdict"');
    expect(form).toContain("Rationale (required)");
    expect(form).toContain('id="review-p0-feasibility"');
    expect(form).toContain('data-category="privacy"');
    expect(form).toContain("Route feasibility");
    expect(form).toContain("Threats that share the path also share this rating.");
    expect(form).toContain("Scenario impact");
    expect(form).toContain("applies to every route of this threat");
    review(h);
    rate(h);
    expect(h.changes()).toContain("3 unsaved changes");
    expect(h.save().getAttribute("aria-disabled")).toBe("false");
    expect(h.bar()).toContain("3 unsaved changes");
    await h.workbench.save();
    await tick();
    expect(saves(h)).toHaveLength(1);
    expect(saves(h)[0].body).toEqual({ ...contract.save.request, model_id: ID, expected_revision: "v001" });
  });

  it("lists both threat contexts for a shared attack path and isolates their drafts and risks", async () => {
    const [primary, secondary] = sharedPath.contexts;
    const backend = new MockProjectBackend();
    const secondaryContext = retag(contract.context.response, ID, "v001");
    let releaseStale: (() => void) | undefined;
    let delaySecondary = false;
    let staleSignal: AbortSignal | undefined;
    secondaryContext.threat.id = secondary.threat;
    secondaryContext.assertions[0].id = secondary.assertion;
    secondaryContext.assertions[0].object = secondary.threat;
    secondaryContext.review_states[0].id = secondary.assertion;
    secondaryContext.risk_scores[0].id = secondary.riskScore;
    secondaryContext.risk_scores[0].threat = secondary.threat;
    const secondaryAssessment = secondaryContext.calculated_risk.assessments[0];
    secondaryAssessment.id = secondary.riskScore;
    secondaryAssessment.threat = secondary.threat;
    secondaryAssessment.routes[0].derived_risk.safety = secondary.safety;
    const fetchImpl: typeof fetch = async (input, init) => {
      const path = new URL(String(input)).pathname;
      const request = JSON.parse(String(init?.body ?? "{}"));
      if (path === "/reviews/context" && request.threat_id === secondary.threat) {
        if (delaySecondary) {
          staleSignal = init?.signal ?? undefined;
          await new Promise<void>((resolve) => { releaseStale = resolve; });
        }
        return Response.json(retag(secondaryContext, ID, request.revision, ID));
      }
      const response = await backend.fetch(input, init);
      if (path !== "/reviews/refresh" && path !== "/reviews/changes") return response;
      const answer = await response.json();
      answer.risk.assessments.push(secondaryAssessment);
      answer.review_targets.routes.push({
        threat_id: secondary.threat, route: secondaryContext.route, effective: true, assertion_ids: [secondary.assertion],
      });
      answer.risk.count = answer.risk.assessments.length;
      for (const graph of [answer.graph, answer.report_data.graph]) {
        graph.nodes.find((node: { id: string }) => node.id === primary.threat).label = primary.label;
        graph.nodes.push(
          { id: secondary.threat, label: secondary.label, domain_type: "ThreatInstance", properties: {} },
          { id: secondary.assertion, label: secondary.assertion, domain_type: "Assertion", properties: { predicate: "realizes_threat" } },
        );
        graph.edges.push(
          { id: "edge:secondary-subject", source: secondary.assertion, target: "path:a", relationship_type: "subject", properties: {} },
          { id: "edge:secondary-object", source: secondary.assertion, target: secondary.threat, relationship_type: "object", properties: {} },
        );
      }
      return Response.json(answer);
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    const selector = h.route();
    expect(selector.innerHTML.match(/<option/g)).toHaveLength(2);
    expect(selector.innerHTML).toContain(primary.label);
    expect(selector.innerHTML).toContain(secondary.label);
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(false);
    review(h);
    selector.value = routeKey(secondary.threat, secondary.route);
    h.workbench.handleChange(selector.as());
    await tick();
    expect(h.body()).toContain(secondary.assertion);
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(true);
    expect(h.body()).toContain(`Safety ${secondary.safety}`);
    expect(h.body()).not.toContain(primary.assertion);
    expect(h.body()).not.toContain("Synthetic contract example");
    h.workbench.handleInput(target({ "data-review-field": "rationale", "data-target": secondary.assertion }, { value: "Secondary draft" }));
    selector.value = routeKey(primary.threat, primary.route);
    h.workbench.handleChange(selector.as());
    await tick();
    expect(h.body()).toContain("Synthetic contract example");
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(false);
    expect(h.body()).toContain(`Safety ${primary.safety}`);
    await h.workbench.save();
    await tick();
    expect(saves(h)[0].body).toMatchObject({
      threat_id: primary.threat, route_id: primary.route, reviews: [{ assertion_id: primary.assertion }],
    });
    expect(h.workbench.unsavedCount).toBe(1);
    selector.value = routeKey(secondary.threat, secondary.route);
    h.workbench.handleChange(selector.as());
    await tick();
    expect(h.body()).toContain("Secondary draft");
    expect(h.body()).not.toContain("Correct your review");

    h.controller.navigate("paths");
    h.workbench.pathChanged("path:a", primary.threat, label("v002"));
    h.workbench.handleClick(target({ "data-review-action": "review" }));
    await tick();
    expect(h.route().value).toBe(routeKey(primary.threat, primary.route));
    const handoff = { model_id: ID, revision: "v002", threat_id: secondary.threat, route_id: secondary.route };
    expect(h.workbench.selectTarget({ ...handoff, revision: "v001" })).toBe(false);
    delaySecondary = true;
    expect(h.workbench.selectTarget(handoff)).toBe(true);
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(true);
    h.workbench.pathChanged("path:a", secondary.threat, label("v001"));
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(true);
    h.workbench.pathChanged("path:a", secondary.threat, projectVersionLabel(SECOND_ID, "v002"));
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(true);
    h.workbench.pathChanged("path:a", secondary.threat, label("v002"));
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(false);
    expect(h.workbench.selectTarget({ ...handoff, threat_id: primary.threat, route_id: primary.route })).toBe(true);
    expect(staleSignal?.aborted).toBe(true);
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(true);
    h.workbench.pathChanged("path:a", primary.threat, label("v002"));
    expect(h.workbench.element.classList.contains("review-without-path")).toBe(false);
    releaseStale?.();
    await tick();
    expect(h.route().value).toBe(routeKey(primary.threat, primary.route));
    expect(h.body()).not.toContain("Secondary draft");
  });

  it("refreshes every view from the saved version and shows the recalculated risk", async () => {
    const h = harness();
    await openForReview(h);
    review(h);
    rate(h);
    await h.workbench.save();
    await tick();
    expect(h.shown.map((model) => model.file)).toEqual([label("v001"), label("v002")]);
    expect(h.status()).toBe("Saved as Version 2. The report, attack paths, graph and risk now show Version 2. Recalculated risk for this route: Safety 5 (was 3) · Financial 4 (was 2) · Operational 3 (was 2) · Privacy 4 (was 1).");
    // The context reloads at the saved version: the review is now the reviewer's own, to correct.
    const context = h.backend.requests.filter((request) => request.path === "/reviews/context").pop();
    expect(context?.body).toMatchObject({ model_id: ID, revision: "v002" });
    expect(h.body()).toContain("Correct your review");
    expect(h.body()).toContain("(you)");
    expect(h.workbench.unsavedCount).toBe(0);
    expect(h.bar()).toContain("Version 2 (Current)");
    expect(h.bar()).toContain("Safety 5 · Financial 4 · Operational 3 · Privacy 4");
    // The project's views read the saved version in memory, never the approved-vector routes.
    const risk = await h.controller.calculateRisk(label("v002"), "annex-h-table-h8");
    expect(risk?.assessments[0].derived_risk.safety).toBe(5);
  });

  it("checks the input before sending: a decision needs a verdict and a rationale", async () => {
    const h = harness();
    await openForReview(h);
    h.workbench.handleChange(target({ "data-review-field": "verdict", "data-target": "assertion:path" }, { value: "rejected", checked: true }));
    await h.workbench.save();
    expect(saves(h)).toHaveLength(0);
    expect(h.alert().innerHTML).toContain("Explain the decision: a rationale is required.");
    expect(h.alert().innerHTML).toContain('data-review-action="focus-field" data-field="review-a0-rationale"');
    expect(h.doc.activeElement).toBe(h.alert());
    expect(h.body()).toContain('aria-invalid="true"');
    expect(h.workbench.unsavedCount).toBe(1);
  });

  it.each([
    ["validation_error", 422, "The engine refused the save: Explain the review decision."],
    ["permission_denied", 403, "This session cannot make this change: This session cannot submit reviews."],
    ["save_failure", 503, "The model could not be saved. Retry your changes. Nothing was saved."],
    ["workspace_failure", 503, "Saving is not available"],
  ] as const)("keeps the unsaved input when a save fails with %s", async (code, status, text) => {
    const h = harness();
    await openForReview(h);
    review(h);
    rate(h);
    h.backend.failWith(code, status);
    await h.workbench.save();
    expect(h.alert().innerHTML).toContain(text);
    expect(h.alert().innerHTML).toContain("Your changes are kept.");
    expect(h.workbench.unsavedCount).toBe(3);
    expect(h.shown).toHaveLength(1);
    expect(h.body()).toContain("Test-only human input supplied by the test client.");
    // Permission and workspace failures stop saving until the review reloads; the others allow a retry.
    const retryable = code === "validation_error" || code === "save_failure";
    expect(h.save().getAttribute("aria-disabled")).toBe(String(!retryable));
    if (retryable) {
      await h.workbench.save();
      await tick();
      expect(h.shown.map((model) => model.file)).toContain(label("v002"));
    }
  });

  it("refuses to overwrite a newer version, keeps the input, and saves on top of it once loaded", async () => {
    const h = harness();
    await openForReview(h);
    review(h);
    rate(h);
    h.backend.addVersionElsewhere(ID);
    await h.workbench.save();
    expect(h.alert().innerHTML).toContain("so nothing was saved and no version was overwritten");
    expect(h.alert().innerHTML).toContain('data-review-action="load-version" data-version="v002"');
    expect(h.workbench.unsavedCount).toBe(3);
    h.workbench.handleClick(target({ "data-review-action": "load-version", "data-version": "v002" }));
    await tick();
    await tick();
    expect(h.shown.map((model) => model.file).pop()).toBe(label("v002"));
    expect(h.body()).toContain("These unsaved changes were made on Version 1. This is Version 2");
    expect(h.workbench.unsavedCount).toBe(3);
    await h.workbench.save();
    expect(saves(h).pop()?.body).toMatchObject({ expected_revision: "v002" });
    await tick();
    expect(h.bar()).toContain("Version 3 (Current)");
  });

  it.each(["network", "garbage"])("reconciles a committed save when the frontend gets %s instead of the response", async (mode) => {
    const backend = new MockProjectBackend();
    const fetchImpl: typeof fetch = async (input, init) => {
      const response = await backend.fetch(input, init);
      if (new URL(String(input)).pathname !== "/reviews/changes") return response;
      if (mode === "network") throw new TypeError("Failed to fetch");
      return new Response(JSON.stringify({ model_id: ID }), { status: 200 });
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    review(h);
    rate(h);
    await h.workbench.save();
    expect(h.recovery().text).toContain("could not confirm whether a new version was saved");
    expect(h.recovery().text).not.toContain("Nothing was saved");
    expect(h.workbench.unsavedCount).toBe(3);
    expect(backend.models.get(ID)?.versions).toHaveLength(2);
    expect(h.controller.target()?.version.id).toBe("v001");
    expect(h.save().getAttribute("aria-disabled")).toBe("true");
    await h.workbench.save();
    expect(saves(h)).toHaveLength(1);
    h.controller.close();
    expect(await h.controller.openProject()).toBe(true);
    h.controller.navigate("review");
    await tick();
    expect(h.workbench.unsavedCount).toBe(3);
    h.workbench.handleClick(target({ "data-review-action": "reconcile-save" }));
    await tick();
    expect(h.status()).toContain("Version history contains your submitted changes");
    expect(h.controller.target()?.version.id).toBe("v002");
    expect(h.workbench.unsavedCount).toBe(0);
    await h.workbench.save();
    expect(saves(h)).toHaveLength(1);
  });

  it.each([false, true])("recovers a committed rejection and path rating even with an inactive route (unconfirmed impact: %s)", async (partial) => {
    const backend = new MockProjectBackend({ startWith: "accepted" });
    let loseResponse = true;
    const fetchImpl: typeof fetch = async (input, init) => {
      const response = await backend.fetch(input, init);
      if (loseResponse && new URL(String(input)).pathname === "/reviews/changes") throw new TypeError("Failed to fetch");
      return response;
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    h.workbench.handleChange(target({ "data-review-field": "verdict", "data-target": "assertion:path" }, { value: "rejected", checked: true }));
    h.workbench.handleInput(target({ "data-review-field": "rationale", "data-target": "assertion:path" }, {
      value: "Synthetic rejection for the review workflow.",
    }));
    h.workbench.handleChange(target({ "data-review-field": "feasibility", "data-target": "path:a" }, { value: "high" }));
    if (partial) {
      h.workbench.handleChange(target({ "data-review-field": "impact", "data-target": "risk:r", "data-category": "privacy" }, { value: "major" }));
    }
    await h.workbench.save();
    loseResponse = false;
    expect(h.workbench.unsavedCount).toBe(partial ? 3 : 2);
    expect(saves(h)[0].body).toMatchObject({
      expected_revision: "v001", threat_id: "threat:t",
      reviews: [{ assertion_id: "assertion:path", review_id: "review:initial", verdict: "rejected" }],
      feasibility: [{ attack_path_id: "path:a", rating: "high" }],
    });
    h.workbench.handleClick(target({ "data-review-action": "reconcile-save" }));
    await tick();
    expect(h.controller.target()?.version.id).toBe("v002");
    expect(h.controller.target()?.views.reviewTargets.routes[0].effective).toBe(false);
    expect(h.workbench.unsavedCount).toBe(partial ? 1 : 0);
    await h.workbench.save();
    expect(saves(h)).toHaveLength(1);
    if (partial) {
      expect(h.recovery().text).toContain("remaining edits could not be confirmed");
      h.workbench.handleClick(target({ "data-review-action": "reconcile-save" }));
      await h.workbench.save();
      expect(saves(h)).toHaveLength(2);
      expect(saves(h)[1].body).toMatchObject({ expected_revision: "v002", impacts: [{ values: { privacy: "major" } }] });
      expect(saves(h)[1].body).not.toHaveProperty("reviews");
      expect(saves(h)[1].body).not.toHaveProperty("feasibility");
    } else {
      expect(h.recovery().hidden).toBe(true);
    }
  });

  it("requires a history check before retrying when the original revision is still current", async () => {
    const backend = new MockProjectBackend();
    let loseResponse = true;
    const fetchImpl: typeof fetch = async (input, init) => {
      if (loseResponse && new URL(String(input)).pathname === "/reviews/changes") throw new TypeError("Failed to fetch");
      return backend.fetch(input, init);
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    review(h);
    await h.workbench.save();
    loseResponse = false;
    await h.workbench.save();
    expect(saves(h)).toHaveLength(0);
    h.workbench.handleClick(target({ "data-review-action": "reconcile-save" }));
    await tick();
    expect(h.status()).toContain("ready to retry against that same version");
    expect(h.workbench.unsavedCount).toBe(1);
    await h.workbench.save();
    expect(saves(h)[0].body).toMatchObject({ expected_revision: "v001" });
  });

  it("keeps an unmatched draft without reapplying it over a newer revision", async () => {
    const backend = new MockProjectBackend();
    const fetchImpl: typeof fetch = async (input, init) => {
      if (new URL(String(input)).pathname === "/reviews/changes") throw new TypeError("Failed to fetch");
      return backend.fetch(input, init);
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    review(h);
    h.workbench.handleInput(target({ "data-review-field": "rationale", "data-target": "assertion:path" }, { value: "Different rationale" }));
    await h.workbench.save();
    backend.addVersionElsewhere(ID);
    h.workbench.handleClick(target({ "data-review-action": "reconcile-save" }));
    await tick();
    expect(h.recovery().text).toContain("could not match the attempted save");
    expect(h.workbench.unsavedCount).toBe(1);
    expect(h.controller.target()?.version.id).toBe("v002");
    expect(h.save().getAttribute("aria-disabled")).toBe("true");
    h.workbench.handleClick(target({ "data-review-action": "reconcile-save" }));
    expect(h.body()).toContain("Different rationale");
    expect(h.save().getAttribute("aria-disabled")).toBe("false");
    expect(saves(h)).toHaveLength(0);
  });

  it("sends one save for a double click and takes no input while saving", async () => {
    let release!: () => void;
    const backend = new MockProjectBackend();
    const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (new URL(String(input)).pathname === "/reviews/changes") await new Promise<void>((resolve) => { release = resolve; });
      return backend.fetch(input, init);
    }) as typeof fetch;
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    rate(h);
    const first = h.workbench.save();
    const second = h.workbench.save();
    expect(h.workbench.isSaving).toBe(true);
    expect(h.body()).toContain(" disabled");
    h.workbench.handleChange(target({ "data-review-field": "impact", "data-target": "risk:r", "data-category": "safety" }, { value: "major" }));
    // Neither a version change nor closing the project interrupts a save.
    expect(await h.controller.viewVersion("v001")).toBe(false);
    expect((h.chrome.announcer as unknown as FakeElement).textContent).toBe("Wait for the save to finish before changing the version.");
    h.controller.close();
    expect(h.controller.isOpen).toBe(true);
    release();
    await Promise.all([first, second]);
    await tick();
    expect(saves(h)).toHaveLength(1);
    expect(saves(h)[0].body).not.toHaveProperty("impacts.0.values.safety");
    expect(h.workbench.unsavedCount).toBe(0);
  });

  it("drops a review context that arrives after another version was chosen", async () => {
    const backend = new MockProjectBackend();
    const gates: (() => void)[] = [];
    const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (new URL(String(input)).pathname === "/reviews/context") await new Promise<void>((resolve) => gates.push(resolve));
      return backend.fetch(input, init);
    }) as typeof fetch;
    const h = harness({ backend, fetchImpl });
    await h.controller.createProject({ kind: "example", file: EXAMPLE.file, title: EXAMPLE.title });
    backend.addVersionElsewhere(ID);
    await h.controller.refreshVersions();
    h.workbench.pathChanged("path:a");
    h.controller.navigate("review");
    expect(h.body()).toContain("Loading the review");
    await h.controller.viewVersion("v002");
    gates.forEach((open) => open());
    await tick();
    gates.forEach((open) => open());
    await tick();
    const contexts = backend.requests.filter((request) => request.path === "/reviews/context").map((request) => request.body);
    expect(contexts).toEqual([expect.objectContaining({ revision: "v001" }), expect.objectContaining({ revision: "v002" })]);
    expect(h.body()).toContain("Correct your review");
  });

  it("completes a version load when the version list refreshes while its views are pending", async () => {
    const backend = new MockProjectBackend();
    let release!: () => void;
    const fetchImpl: typeof fetch = async (input, init) => {
      if (new URL(String(input)).pathname === "/reviews/refresh" && JSON.parse(String(init?.body)).revision === "v002") {
        await new Promise<void>((resolve) => { release = resolve; });
      }
      return backend.fetch(input, init);
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    backend.addVersionElsewhere(ID);
    await h.controller.refreshVersions();
    const loading = h.controller.viewVersion("v002");
    expect(h.body()).toContain("Loading the selected version");
    expect(h.body()).not.toContain("older version");
    await h.controller.refreshVersions();
    release();
    expect(await loading).toBe(true);
    expect(h.chrome.bar.getAttribute("aria-busy")).toBe("false");
    expect(h.controller.target()).toMatchObject({ version: { id: "v002", current: true }, editable: true });
  });

  it("keeps an omitted assertion draft after saving a rating from the same draft", async () => {
    const backend = new MockProjectBackend();
    const fetchImpl: typeof fetch = async (input, init) => {
      const response = await backend.fetch(input, init);
      const path = new URL(String(input)).pathname;
      if (!path.startsWith("/reviews/") || JSON.parse(String(init?.body)).revision === "v001") return response;
      const body = await response.json();
      if (path === "/reviews/context") {
        return Response.json({ ...body, assertions: [], reviews: [], review_states: [], history: [] });
      }
      for (const target of body.review_targets.routes) target.assertion_ids = [];
      return Response.json(body);
    };
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    review(h);
    backend.addVersionElsewhere(ID);
    await h.controller.refreshVersions();
    await h.controller.viewVersion("v002");
    await tick();
    h.workbench.handleChange(target({ "data-review-field": "feasibility", "data-target": "path:a" }, { value: "medium" }));
    await h.workbench.save();
    await tick();
    expect(saves(h)[0].body).not.toHaveProperty("reviews");
    expect(h.workbench.unsavedCount).toBe(1);
    expect(h.changes()).toContain("assertion:path");
    expect(h.status()).toContain("Draft changes for unavailable items were kept");
  });
});

describe("review controls stay out of read-only views", () => {
  it("shows no review controls on an older version", async () => {
    const h = harness();
    await openForReview(h);
    rate(h);
    await h.workbench.save();
    await tick();
    await h.controller.viewVersion("v001");
    await tick();
    expect(h.bar()).toContain("Older version: read-only");
    expect(h.body()).toContain("You are viewing Version 1, an older version");
    expect(h.body()).toContain('data-review-action="load-version" data-version="v002"');
    expect(h.body()).not.toContain("data-review-field");
    expect((h.workbench.element as unknown as FakeElement).children.find((child) => child.classList.contains("review-actions"))?.hidden).toBe(true);
  });

  it("shows no review controls when the engine has no review workspace", async () => {
    const h = harness();
    await h.controller.createProject({ kind: "example", file: EXAMPLE.file, title: EXAMPLE.title });
    h.backend.failWith("workspace_failure", 503);
    h.workbench.pathChanged("path:a");
    h.controller.navigate("review");
    await tick();
    expect(h.body()).toContain("Reviewing is not available");
    expect(h.body()).not.toContain("data-review-field");
  });

  it("shows no review controls when the session may only read", async () => {
    const backend = new MockProjectBackend();
    const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const response = await backend.fetch(input, init);
      if (new URL(String(input)).pathname !== "/reviews/context") return response;
      const body = await response.json();
      body.permitted_actions = { submit_review: false, save_feasibility: false, save_impacts: false, correct_own_review: false, accept_proposal: false };
      return new Response(JSON.stringify(body), { status: 200 });
    }) as typeof fetch;
    const h = harness({ backend, fetchImpl });
    await openForReview(h);
    expect(h.body()).toContain("This session can read this version but cannot review or rate it.");
    expect(h.body()).not.toContain("data-review-field");
    expect(h.body()).toContain("Feasibility of");
  });

  it("offers nothing without a verified session, even for an example", () => {
    const h = harness({ session: NO_REVIEW_SESSION });
    expect(h.controller.projectsAvailable()).toBe(false);
    h.controller.exampleShown(EXAMPLE);
    expect(h.workbench.element.hidden).toBe(true);
    return expect(h.controller.openProject()).rejects.toThrow("no verified review session");
  });

  it("offers to start a project from an example only when projects are available", async () => {
    const h = harness();
    h.controller.exampleShown(EXAMPLE);
    expect(h.workbench.element.hidden).toBe(false);
    expect(h.body()).toContain('data-review-action="start-project"');
    expect(h.body()).not.toContain("data-review-field");
    h.workbench.handleClick(target({ "data-review-action": "start-project" }));
    await tick();
    await tick();
    expect(h.shown.map((model) => model.title)).toEqual(["mvp-01 (mock project)"]);
  });

  it("keeps Attack Paths read-only and points to Review & Edit", async () => {
    const h = harness();
    await h.controller.createProject({ kind: "example", file: EXAMPLE.file, title: EXAMPLE.title });
    h.workbench.pathChanged("path:a", "threat:t", label("v001"));
    h.controller.navigate("paths");
    expect(h.body()).toContain('data-review-action="review"');
    expect(h.body()).not.toContain("data-review-field");
    expect(h.backend.requests.filter((request) => request.path === "/reviews/context")).toHaveLength(0);
    expect(h.activated.pop()).toBe("paths");
  });

  it("opens a saved threat model file read-only, and starts a project from it", async () => {
    const h = harness();
    expect(await h.controller.openThreatModel()).toBe(true);
    expect(h.backend.steps).toEqual([{ kind: "open-file" }]);
    expect(h.bar()).toContain("Threat model file");
    expect(h.bar()).toContain("Opened file");
    expect(h.bar()).toContain("Read-only file");
    h.workbench.pathChanged("path:a");
    h.controller.navigate("review");
    await tick();
    expect(h.body()).toContain("This threat model file is open read-only.");
    expect(h.body()).not.toContain("data-review-field");
    h.controller.startProjectFromFile();
    await tick();
    await tick();
    expect(h.backend.steps[1]).toEqual({ kind: "create-project", from: { model_id: `file:${"1".padStart(32, "0")}` } });
    expect(h.bar()).toContain("Version 1 (Current)");
    await tick();
    expect(h.body()).toContain('data-review-field="verdict"');
  });

  it("opens nothing when the user cancels the host's picker", async () => {
    const h = harness({ backend: new MockProjectBackend({ cancelPickers: true }) });
    expect(await h.controller.openProject()).toBe(false);
    expect(await h.controller.openThreatModel()).toBe(false);
    expect(h.controller.isOpen).toBe(false);
    expect(h.backend.requests).toEqual([]);
  });

  it("keeps unsaved input when the project closes, and offers it again on reopening", async () => {
    const h = harness();
    await openForReview(h);
    rate(h);
    h.controller.close();
    expect(h.controller.isOpen).toBe(false);
    expect((h.chrome.announcer as unknown as FakeElement).textContent).toContain("2 unsaved changes kept until you quit tmodel");
    expect(h.reopenExample).toHaveBeenCalled();
    expect(await h.controller.openProject()).toBe(true);
    h.controller.navigate("review");
    await tick();
    expect(h.workbench.unsavedCount).toBe(2);
  });

  it("requires confirmation before discarding a route draft", async () => {
    const h = harness();
    await openForReview(h);
    review(h);
    const discard = target({ "data-review-action": "discard" });
    h.workbench.handleClick(discard);
    expect(h.status()).toContain("Press Confirm discard");
    expect(h.workbench.unsavedCount).toBe(1);
    h.controller.navigate("paths");
    h.controller.navigate("review");
    await tick();
    h.workbench.handleClick(discard);
    expect(h.workbench.unsavedCount).toBe(1);
    h.workbench.handleClick(discard);
    expect(h.workbench.unsavedCount).toBe(0);
  });
});

describe("first assessment for a threat without a route", () => {
  function impactHarness(
    loseReceipt = false,
    refusal?: { status: number; response: object; advance?: boolean },
  ) {
    const backend = new MockProjectBackend();
    const submitted: Record<string, unknown>[] = [];
    const contexts: Record<string, unknown>[] = [];
    const fetchImpl: typeof fetch = async (input, init) => {
      const path = new URL(String(input)).pathname;
      if (!path.startsWith("/reviews/")) return backend.fetch(input, init);
      const payload = JSON.parse(String(init?.body));
      if (payload.model_id !== ID) return backend.fetch(input, init);
      const prior = payload.revision === "v001";
      if (path === "/reviews/context") {
        contexts.push(payload);
        return Response.json(retag(prior ? impactOnly.context_before.response : impactOnly.context_after.response, ID, payload.revision));
      }
      if (path === "/reviews/refresh") {
        return Response.json(retag(prior ? impactOnly.refresh_before.response : impactOnly.create.response, ID, payload.revision));
      }
      submitted.push(payload);
      if (refusal) {
        if (refusal.advance) backend.addVersionElsewhere(ID);
        return Response.json(refusal.response, { status: refusal.status });
      }
      const revision = backend.addVersionElsewhere(ID);
      if (loseReceipt && revision === "v002") throw new TypeError("Connection closed after commit");
      const answer = revision === "v002" ? impactOnly.create.response : impactOnly.exact_id_update.response;
      return Response.json(retag(answer, ID, revision));
    };
    return { ...harness({ backend, fetchImpl }), submitted, contexts };
  }

  function creationInput(h: Harness, field: string, value: string, category?: string) {
    h.workbench.handleChange(target({ "data-review-field": field, "data-target": "threat:t",
      ...(category ? { "data-category": category } : {}) }, { value }));
  }

  it("uses an explicit null route and stakeholder, saves partial impact and then updates the returned score ID", async () => {
    const h = impactHarness();
    await openForReview(h);
    expect(h.route().innerHTML).toContain("Scenario impact only");
    expect(h.contexts).toEqual([expect.objectContaining({ revision: "v001", threat_id: "threat:t", route_id: null })]);
    expect(h.body()).toContain("Choose damage scenario");
    expect(h.body()).toContain("No stakeholder");
    expect(h.body()).not.toContain("Route feasibility");
    expect(h.body()).not.toContain("Proposals and reviews");
    expect(h.body()).not.toContain("party:agent");
    creationInput(h, "damage", "damage:d");
    creationInput(h, "stakeholder", "null");
    expect(h.save().getAttribute("aria-disabled")).toBe("true");
    await h.workbench.save();
    expect(h.submitted).toHaveLength(0);
    expect(h.alert().innerHTML).toContain("Rate at least one impact category.");
    creationInput(h, "initial-impact", "severe", "safety");
    expect(h.save().getAttribute("aria-disabled")).toBe("false");
    await h.workbench.save();
    await tick();
    expect(h.submitted).toEqual([expect.objectContaining({ route_id: null, expected_revision: "v001",
      create_risk_score: { damage_scenario_id: "damage:d", stakeholder_id: null, values: { safety: "severe" } } })]);
    expect(h.submitted[0]).not.toHaveProperty("impacts");
    expect(h.submitted[0]).not.toHaveProperty("feasibility");
    expect(h.workbench.unsavedCount).toBe(0);
    expect(h.body()).toContain("Not rated");
    expect(h.status()).toContain("not calculated");
    expect(h.body()).not.toContain("First impact assessment");
    const scoreId = impactOnly.create.response.created_risk_score_id;
    h.workbench.handleChange(target({ "data-review-field": "impact", "data-target": scoreId,
      "data-category": "privacy" }, { value: "major" }));
    await h.workbench.save();
    await tick();
    expect(h.submitted[1]).toMatchObject({ expected_revision: "v002", route_id: null,
      impacts: [{ risk_score_id: scoreId, damage_scenario_id: "damage:d", stakeholder_id: null, values: { privacy: "major" } }] });
    expect(h.submitted[1]).not.toHaveProperty("create_risk_score");
    expect(h.controller.target()?.views.revision).toBe("v003");
  });

  it("keeps the exact failed creation inputs after the engine refuses final damage scope", async () => {
    const h = impactHarness(false, impactOnly.blocked.final_candidate_scope);
    await openForReview(h);
    creationInput(h, "damage", "damage:d");
    creationInput(h, "stakeholder", "null");
    creationInput(h, "initial-impact", "severe", "safety");
    await h.workbench.save();
    expect(h.alert().innerHTML).toContain("The damage scenario must remain linked");
    expect(h.workbench.unsavedCount).toBe(3);
    expect(h.controller.target()?.version.id).toBe("v001");
  });

  it("keeps a stale first-assessment draft without converting it into an update", async () => {
    const h = impactHarness(false, { status: 409, advance: true, response: {
      error: { code: "revision_conflict", message: "A newer version exists.", current_revision: "v002" },
    } });
    await openForReview(h);
    creationInput(h, "damage", "damage:d");
    creationInput(h, "stakeholder", "null");
    creationInput(h, "initial-impact", "severe", "safety");
    await h.workbench.save();
    expect(h.alert().innerHTML).toContain("no version was overwritten");
    h.workbench.handleClick(target({ "data-review-action": "load-version", "data-version": "v002" }));
    await tick();
    expect(h.workbench.unsavedCount).toBe(3);
    expect(h.body()).toContain("discard it to edit this version's review or existing assessments");
    expect(h.body()).not.toContain('data-review-field="impact"');
    expect(h.body()).not.toContain("Use draft on this version");
    expect(h.save().getAttribute("aria-disabled")).toBe("true");
    await h.workbench.save();
    expect(h.submitted).toHaveLength(1);
    expect(h.submitted[0]).not.toHaveProperty("impacts");
    await h.controller.viewVersion("v001");
    await tick();
    expect(h.body()).not.toContain('data-review-field="initial-impact"');
    expect(h.workbench.unsavedCount).toBe(3);
    await h.controller.viewVersion("v002");
    await tick();
    expect(h.workbench.unsavedCount).toBe(3);
    h.workbench.handleClick(target({ "data-review-action": "discard" }));
    h.workbench.handleClick(target({ "data-review-action": "discard" }));
    expect(h.body()).toContain('data-review-field="impact"');
    const scoreId = impactOnly.create.response.created_risk_score_id;
    h.workbench.handleChange(target({ "data-review-field": "impact", "data-target": scoreId,
      "data-category": "privacy" }, { value: "major" }));
    expect(h.workbench.unsavedCount).toBe(1);
    const original = h.controller.openProjectVersions!;
    expect(await h.controller.createProject(SECOND_SOURCE)).toBe(true);
    await tick();
    expect(h.controller.target()?.projectId).toBe(SECOND_ID);
    expect(h.workbench.unsavedCount).toBe(0);
    expect(h.workbench.unsavedForProject(ID)).toBe(1);
    expect(await h.controller.open(original)).toBe(true);
    await tick();
    expect(h.workbench.unsavedCount).toBe(1);
  });

  it("keeps the creation outcome uncertain when the successor only matches ratings", async () => {
    const h = impactHarness(true);
    await openForReview(h);
    creationInput(h, "damage", "damage:d");
    creationInput(h, "stakeholder", "null");
    creationInput(h, "initial-impact", "severe", "safety");
    await h.workbench.save();
    expect(h.recovery().text).toContain("could not confirm");
    expect(h.workbench.unsavedCount).toBe(3);
    h.backend.addVersionElsewhere(ID);
    h.workbench.handleClick(target({ "data-review-action": "reconcile-save" }));
    await tick();
    await tick();
    expect(h.recovery().text).toContain("could not confirm your assessment save from Version 2");
    expect(h.workbench.unsavedCount).toBe(3);
    expect(h.controller.target()?.version.id).toBe("v003");
    h.workbench.handleClick(target({ "data-review-action": "reconcile-save" }));
    await tick();
    expect(h.controller.target()?.version.id).toBe("v002");
    expect(h.recovery().hidden).toBe(false);
    expect(h.save().getAttribute("aria-disabled")).toBe("true");
    await h.workbench.save();
    expect(h.submitted).toHaveLength(1);
    h.workbench.handleClick(target({ "data-review-action": "discard" }));
    expect(h.workbench.unsavedCount).toBe(3);
    h.workbench.handleClick(target({ "data-review-action": "discard" }));
    expect(h.workbench.unsavedCount).toBe(0);
    expect(h.recovery().hidden).toBe(true);
  });
});
