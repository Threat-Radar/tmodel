import { afterEach, describe, expect, it, vi } from "vitest";
import contract from "../../../engine/examples/human-review/contract.json";
import mvp02 from "./fixtures/report-input-mvp-02.json";
import { FakeDocument, target, tick, type FakeElement } from "./fake-dom.test-support";
import { DesktopProjects, PROJECT_NOTICE, ProjectAttackPathView, ProjectReportView, projectBackend } from "./desktop-projects";
import { renderModelReport } from "./report-render";
import { buildModelReport } from "./model-report";
import type { ModelReportInput } from "./model-types";
import { HOST_SESSION_COMMAND, NO_HOST_REASON } from "./project-host";
import { EngineProjectWorkspace } from "./project-workspace";
import { routeKey } from "./review-drafts";
import { MOCK_ENGINE_BASE, MOCK_SESSION, MockProjectBackend, retag } from "./project-mock";
import type { PathViewElements } from "./path-view";
// @ts-expect-error The app deliberately does not install @types/node; Vitest runs this in Node.
import { readFileSync } from "node:fs";

const MAIN: string = readFileSync(new URL("./main.ts", import.meta.url), "utf8");

function pathView(doc: FakeDocument, layout?: { canvas: FakeElement; summary: FakeElement; fit(): void; select?: FakeElement }) {
  const select = layout?.select ?? doc.createElement("select");
  const core = {
    batch: (callback: () => void) => callback(), elements: () => ({ remove: () => {}, length: layout ? 1 : 0 }), add: () => {},
    resize: () => {}, fit: layout?.fit ?? (() => {}), zoom: () => 1, center: () => {}, on: () => {}, style: () => {}, destroy: () => {},
  };
  const elements = { select, banner: doc.createElement("p"), canvas: layout?.canvas ?? {}, summary: layout?.summary ?? doc.createElement("aside") };
  return new ProjectAttackPathView(elements as unknown as PathViewElements, doc.as(), (() => core) as never);
}

const secondRoute = `route:${"b".repeat(64)}`;

function secondPath<T>(value: T): T {
  const ids = {
    [contract.context.response.route.id]: secondRoute,
    "path:a": "path:b",
    "step:a": "step:b",
    "threat:t": "threat:second",
    "assertion:path": "assertion:second",
    "risk:r": "risk:second",
  };
  let encoded = JSON.stringify(value);
  for (const [original, replacement] of Object.entries(ids)) encoded = encoded.split(original).join(replacement);
  return JSON.parse(encoded);
}

async function openTwoPathReview() {
  const doc = new FakeDocument();
  const select = doc.createElement("select");
  const canvas = Object.assign(doc.createElement("div"), { clientWidth: 500, clientHeight: 400 });
  const summary = doc.createElement("aside");
  const view = pathView(doc, { select, canvas, summary, fit: vi.fn() });
  const workspace = doc.createElement("main");
  const header = doc.createElement("header");
  workspace.append(header, summary);
  const backend = new MockProjectBackend();
  const fetchImpl: typeof fetch = async (input, init) => {
    const path = new URL(String(input)).pathname;
    if (path === "/reviews/context") {
      const request = JSON.parse(String(init?.body));
      if (request.threat_id === "threat:second") {
        expect(request.route_id).toBe(secondRoute);
        return Response.json(retag(secondPath(contract.context.response), request.model_id, request.revision));
      }
    }
    const response = await backend.fetch(input, init);
    if (path !== "/reviews/refresh" && path !== "/reviews/changes") return response;
    const views = await response.json();
    const second = secondPath(views);
    for (const key of ["nodes", "edges"] as const) {
      const ids = new Set(views.graph[key].map(({ id }: { id: string }) => id));
      views.graph[key].push(...second.graph[key].filter(({ id }: { id: string }) => !ids.has(id)));
    }
    views.attack_paths.responses.push(...second.attack_paths.responses);
    views.report_data.graph = views.graph;
    views.report_data.attackPaths = views.attack_paths.responses;
    views.review_targets.routes.push(...second.review_targets.routes);
    views.review_targets.threats.push(...second.review_targets.threats);
    views.risk.assessments.push(...second.risk.assessments);
    views.risk.count = views.risk.assessments.length;
    return Response.json(views);
  };
  const projects = new DesktopProjects({
    documentRoot: doc.as(), workspace: workspace.as(), header: header.as(), pathSummary: summary.as(),
    backend: { workspace: backend.workspace, session: MOCK_SESSION, engineBase: MOCK_ENGINE_BASE, fetch: fetchImpl, mock: false, ready: Promise.resolve() },
    appPanels: [], pathView: view, navigation: { activate: vi.fn(), currentView: undefined },
    showModel: async () => {
      view.setReport(undefined, "Loading model…");
      await tick();
      view.setReport(projects.controller.target()?.report);
    },
    reopenExample: vi.fn(),
  });
  const { workbench } = projects;
  expect(await projects.createProject({ kind: "example", file: "workspace-example.yaml", title: "Two paths" })).toBe(true);
  select.value = "path:a";
  select.dispatch("change");
  workbench.handleClick(target({ "data-review-action": "review" }));
  await tick();
  const panel = workbench.element as unknown as FakeElement;
  const choose = (path: string) => {
    select.value = path;
    select.dispatch("change");
  };
  const body = () => panel.querySelector(".review-body")!.innerHTML;
  const save = () => panel.querySelector(".review-save")!;
  const saves = () => backend.requests.filter(({ path }) => path === "/reviews/changes");
  return { projects, workbench, panel, select, choose, summary, view, body, save, saves };
}

describe("desktop projects wiring (#290)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("uses #288's routes, and offers no projects until the desktop host gives its session", async () => {
    const backend = projectBackend(new URLSearchParams());
    expect(backend.nativeSession).toBeUndefined();
    await backend.ready;
    expect(backend.mock).toBe(false);
    expect(backend.workspace).toBeInstanceOf(EngineProjectWorkspace);
    expect(backend.workspace.status()).toEqual({ available: false, reason: NO_HOST_REASON });
    expect(backend.session.current()).toBeUndefined();
  });

  it.each(["verified", "unavailable", "rejected"])("updates welcome when the native probe is %s", async (result) => {
    let resolveProbe!: (verified: boolean) => void;
    let rejectProbe!: (error: Error) => void;
    const probe = new Promise<boolean>((resolve, reject) => {
      resolveProbe = resolve;
      rejectProbe = reject;
    });
    const invoke = vi.fn((command: string) => command === HOST_SESSION_COMMAND ? probe : Promise.resolve([]));
    vi.stubGlobal("isTauri", true);
    vi.stubGlobal("window", { __TAURI_INTERNALS__: { invoke } });
    const backend = projectBackend(new URLSearchParams());
    const doc = new FakeDocument();
    const welcome = doc.createElement("main");
    const workspace = doc.createElement("main");
    const header = doc.createElement("header");
    const summary = doc.createElement("aside");
    workspace.append(header, summary);
    doc.body.append(welcome, workspace);
    const projects = new DesktopProjects({
      documentRoot: doc.as(), backend, workspace: workspace.as(), header: header.as(), pathSummary: summary.as(),
      appPanels: [], pathView: pathView(doc), navigation: { activate: vi.fn(), currentView: undefined },
      showModel: vi.fn(), reopenExample: vi.fn(),
    });
    const home = projects.installHome(welcome.as(), vi.fn(), { importProduct: vi.fn() });
    const entry = home.element as unknown as FakeElement;
    const disabled = () => entry.all().filter((element) => element.getAttribute("aria-disabled") === "true");
    expect(home.statusText).toBe("Connecting to local engine…");
    expect(entry.text).not.toContain(NO_HOST_REASON);
    expect(disabled()).toHaveLength(2);
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith(HOST_SESSION_COMMAND, {}, undefined));

    if (result === "rejected") rejectProbe(new Error("The project session could not be verified."));
    else resolveProbe(result === "verified");
    await backend.ready;

    expect(home.statusText).toBe("");
    if (result === "verified") {
      expect(projects.projectsAvailable()).toBe(true);
      expect(disabled()).toHaveLength(0);
    } else {
      expect(projects.projectsAvailable()).toBe(false);
      expect(entry.text).toContain("The desktop app could not establish a local engine session for projects.");
      expect(disabled()).toHaveLength(2);
      expect(entry.text).not.toContain(NO_HOST_REASON);
    }
  });

  it("uses the shared-example mock only when a development server asks for it", () => {
    // Vitest runs with import.meta.env.DEV true, like `npm run dev`; every build has it false.
    expect(import.meta.env.DEV).toBe(true);
    const backend = projectBackend(new URLSearchParams("projectSource=mock"));
    expect(backend.mock).toBe(true);
    expect(backend.workspace.status()).toEqual({ available: true });
    expect(backend.session.current()).toEqual({ token: "development-mock-session-not-a-credential" });
  });

  it("tells the review panel which path the attack-path view shows", () => {
    const doc = new FakeDocument();
    const view = pathView(doc);
    const shown = vi.fn();
    view.onPathShown = shown;
    const report = buildModelReport(mvp02 as unknown as ModelReportInput);
    view.setReport(report);
    view.showPath(report.attackPaths[1].id);
    expect(shown.mock.calls).toEqual(report.attackPaths.slice(0, 2)
      .map((path, index) => [path.id, path.threat?.id, report.model.file, index === 1]));
  });

  it("switches the diagram and review form together when either picker changes", async () => {
    const h = await openTwoPathReview();
    expect(h.body()).toContain('data-target="assertion:path"');
    h.choose("path:b");
    expect(h.panel.classList.contains("review-without-path")).toBe(false);
    expect(h.view.currentPathId).toBe("path:b");
    expect(h.summary.innerHTML).toContain("path:b");
    expect(h.body()).toContain("Loading the review for this selection");
    expect(h.save().getAttribute("aria-disabled")).toBe("true");
    await tick();
    expect(h.body()).toContain('data-target="assertion:second"');
    expect(h.body()).not.toContain('data-target="assertion:path"');
    expect(h.workbench.unsavedCount).toBe(0);

    const route = h.panel.querySelector(".review-route-select")!;
    route.value = routeKey("threat:t", contract.context.response.route.id);
    h.workbench.handleChange(route.as());
    await tick();
    expect(h.select.value).toBe("path:a");
    expect(h.view.currentPathId).toBe("path:a");
    expect(h.panel.classList.contains("review-without-path")).toBe(false);
    expect(h.body()).toContain('data-target="assertion:path"');
  });

  it("restores drafts on their original paths and saves only the selected route", async () => {
    const h = await openTwoPathReview();
    const edit = (assertion: string, path: string, rationale: string, rating: string) => {
      h.workbench.handleChange(target({ "data-review-field": "verdict", "data-target": assertion }, { value: "accepted", checked: true }));
      h.workbench.handleInput(target({ "data-review-field": "rationale", "data-target": assertion }, { value: rationale }));
      h.workbench.handleChange(target({ "data-review-field": "feasibility", "data-target": path }, { value: rating }));
    };
    edit("assertion:path", "path:a", "Draft for the first path", "high");
    h.choose("path:b");
    await h.workbench.save();
    await tick();
    expect(h.body()).not.toContain("Draft for the first path");
    expect(h.save().getAttribute("aria-disabled")).toBe("true");
    await h.workbench.save();
    expect(h.saves()).toHaveLength(0);

    edit("assertion:second", "path:b", "Draft for the second path", "medium");
    h.choose("path:a");
    await tick();
    expect(h.body()).toContain("Draft for the first path");
    expect(h.body()).toContain('<option value="high" selected>');
    expect(h.body()).not.toContain("Draft for the second path");
    h.choose("path:b");
    await tick();
    expect(h.body()).toContain("Draft for the second path");
    const saving = h.workbench.save();
    h.choose("path:a");
    expect(h.select.value).toBe("path:b");
    await saving;
    await tick();
    expect(h.saves().map(({ body }) => body)).toEqual([expect.objectContaining({
      expected_revision: "v001", threat_id: "threat:second", route_id: secondRoute,
      reviews: [expect.objectContaining({ assertion_id: "assertion:second", rationale: "Draft for the second path" })],
      feasibility: [{ attack_path_id: "path:b", rating: "medium" }],
    })]);
    expect(h.projects.controller.openProjectVersions?.versions.map(({ id }) => id)).toEqual(["v001", "v002"]);
    expect(h.select.value).toBe("path:b");
    expect(h.panel.classList.contains("review-without-path")).toBe(false);
    h.choose("path:a");
    await tick();
    expect(h.body()).toContain("Draft for the first path");
    expect(h.body()).not.toContain("Draft for the second path");
  });

  it("reveals the saved path after review layout and ignores an obsolete handoff frame", () => {
    const doc = new FakeDocument();
    const frame = vi.fn<(callback: FrameRequestCallback) => number>().mockReturnValue(1);
    const workspace = Object.assign(doc.createElement("div"), { className: "path-workspace", scrollTop: 310 });
    const main = Object.assign(doc.createElement("div"), { scrollTop: 200 });
    const side = Object.assign(doc.createElement("div"), { scrollTop: 140 });
    const canvas = Object.assign(doc.createElement("div"), { parentElement: main, clientWidth: 600, clientHeight: 420 });
    const summary = Object.assign(doc.createElement("aside"), { parentElement: side });
    workspace.append(main, side);
    main.append(canvas);
    side.append(summary);
    const fittedHeights: number[] = [];
    const view = pathView(doc, { canvas, summary, fit: () => fittedHeights.push(canvas.clientHeight) });
    const report = buildModelReport(mvp02 as unknown as ModelReportInput);
    view.setReport(report);
    Object.assign(doc, { defaultView: { requestAnimationFrame: frame } });
    view.setVisible(true);
    view.revealSavedPath(report.attackPaths[1].id, () => false);
    frame.mock.calls[0][0](0);
    expect(fittedHeights).toEqual([]);
    expect(workspace.scrollTop).toBe(310);

    view.revealSavedPath(report.attackPaths[1].id, () => true);
    expect(fittedHeights).toEqual([]);
    canvas.clientHeight = 260;
    frame.mock.calls[1][0](0);
    expect(view.currentPathId).toBe(report.attackPaths[1].id);
    expect(fittedHeights).toEqual([260]);
    expect([workspace.scrollTop, main.scrollTop, side.scrollTop]).toEqual([0, 0, 0]);
    expect(doc.activeElement?.tagName).toBe("select");
  });

  it("adds its chrome to the workspace and its review panel under the path summary", () => {
    const doc = new FakeDocument();
    const workspace = doc.createElement("main");
    doc.body.append(workspace);
    const header = doc.createElement("header");
    const side = doc.createElement("section");
    const summary = doc.createElement("aside");
    workspace.append(header, side);
    side.append(summary);
    const projects = new DesktopProjects({
      documentRoot: doc.as(),
      backend: projectBackend(new URLSearchParams()),
      workspace: workspace.as(),
      header: header.as(),
      appPanels: [],
      pathSummary: summary.as(),
      pathView: pathView(doc),
      navigation: { activate: vi.fn(), currentView: undefined },
      showModel: vi.fn(),
      reopenExample: vi.fn(),
    });
    expect(workspace.children.map((child) => child.tagName)).toEqual(["header", "section", "nav", "section", "section"]);
    const column = side.children[0];
    expect(column.className).toBe("path-side");
    expect(column.children.map((child) => child.tagName)).toEqual(["aside", "section"]);
    expect(doc.head.children[0].tagName).toBe("style");
    expect(projects.projectsAvailable()).toBe(false);
    // Read-only by default: the project bar, navigation and review panel all start hidden.
    expect((projects.chrome.bar as unknown as FakeElement).hidden).toBe(true);
    expect((projects.workbench.element as unknown as FakeElement).hidden).toBe(true);
  });

  it("reopens through the workspace after Close and keeps drafts isolated by project", async () => {
    const doc = new FakeDocument();
    const workspace = doc.createElement("main");
    const header = doc.createElement("header");
    const summary = doc.createElement("aside");
    const welcome = doc.createElement("main");
    doc.body.append(welcome, workspace);
    workspace.append(header, summary);
    const backend = new MockProjectBackend();
    const projects = new DesktopProjects({
      documentRoot: doc.as(), workspace: workspace.as(), header: header.as(), pathSummary: summary.as(),
      backend: { workspace: backend.workspace, session: MOCK_SESSION, engineBase: MOCK_ENGINE_BASE, fetch: backend.fetch, mock: false, ready: Promise.resolve() },
      appPanels: [], pathView: pathView(doc), navigation: { activate: vi.fn(), currentView: undefined },
      showModel: vi.fn(), reopenExample: vi.fn(),
    });
    const home = projects.installHome(welcome.as(), () => {
      projects.leaveHome();
      welcome.remove();
    });
    await home.handleClick(target({ "data-home-action": "project" }));
    expect(welcome.isConnected).toBe(false);
    expect(header.querySelector(".ai-detached-recovery")?.isConnected).toBe(true);
    const project = projects.controller.openProjectVersions?.project.id;
    projects.workbench.pathChanged("path:a");
    projects.controller.navigate("review");
    await tick();
    projects.workbench.handleInput(target({ "data-review-field": "rationale", "data-target": "assertion:path" }, { value: "First project draft" }));
    const close = (projects.chrome.bar as unknown as FakeElement).querySelector(".project-close")!;
    close.click();
    const actions = header.querySelector(".workspace-project-actions")!;
    expect(actions.hidden).toBe(false);
    const [open, openFile] = actions.children;
    expect([open.textContent, openFile.textContent]).toEqual(["Open Project", "Open Threat Model"]);
    expect(doc.activeElement).toBe(open);
    expect(actions.text).toContain("1 unsaved change kept until you quit tmodel");
    openFile.click();
    await tick();
    expect(projects.controller.openProjectVersions?.project.kind).toBe("file");
    await projects.createProject({ kind: "example", file: "different.yaml", title: "Different project" });
    projects.controller.navigate("review");
    await tick();
    expect(projects.workbench.unsavedCount).toBe(0);
    expect(projects.workbench.unsavedEverywhere).toBe(1);
    open.click();
    await tick();
    expect(projects.controller.openProjectVersions?.project.id).toBe(project);
    expect(projects.workbench.unsavedCount).toBe(1);
    expect(doc.activeElement?.id).toBe("project-bar-name");
    expect((projects.workbench.element as unknown as FakeElement).text).toContain("First project draft");
  });

  it("says what a project version is in the report header, and leaves an example's header alone", () => {
    const input = mvp02 as unknown as ModelReportInput;
    const project = buildModelReport({ ...input, model: { ...input.model, kind: "project", kind_label: "Project version" } });
    // The shared renderer's header lines that the project report relabels.
    const markup = renderModelReport(project, { interactive: true });
    expect(markup).toContain('<p class="eyebrow">Example threat model · Project version</p>');
    expect(markup).toContain('<p class="example-banner" role="note"><strong>Example data.</strong>');
    const eyebrow = { textContent: "" };
    const banner = { textContent: "" };
    const content = {
      innerHTML: "",
      addEventListener: () => {},
      querySelector: (selector: string) => selector === ".report-header .eyebrow" ? eyebrow
        : selector === ".report-header .example-banner" ? banner : null,
    };
    const view = new ProjectReportView({
      status: { textContent: "", hidden: false, className: "" } as unknown as HTMLElement,
      content: content as unknown as HTMLElement,
      retry: { hidden: true, addEventListener: () => {} } as unknown as HTMLButtonElement,
    }, { openPath: () => {}, retry: () => {} });
    view.show(buildModelReport(input));
    expect(eyebrow.textContent).toBe("");
    view.show(project);
    expect(eyebrow.textContent).toBe("Threat model · Project version");
    expect(banner.textContent).toBe(PROJECT_NOTICE);
  });

  it("keeps every main.ts change for projects outside the browser preview build", () => {
    // render_app.py --check proves the Pages bundle is unchanged; this names the guards.
    expect(MAIN).toContain("const pathView = new (preview ? AttackPathView : ProjectAttackPathView)(");
    expect(MAIN).toContain("const reportView = new (preview ? ModelReportView : ProjectReportView)(");
    expect(MAIN).toContain("source: preview ? exampleSource : (model) => projects?.source(model) ?? exampleSource(model),");
    expect(MAIN).toContain("const projectApi = preview ? undefined : projects?.revisionApi(file);");
    expect(MAIN).toContain("if (!preview) projects?.viewShown(view);");
    expect(MAIN).toMatch(/if \(!preview\) \{\n\s+\/\/ #290: projects, Review & Edit/);
    const uses = MAIN.split("\n").filter((text) => !text.trim().startsWith("//") && /(^|[^\w-])projects\??\.[a-z]/i.test(text));
    expect(uses.length).toBeGreaterThan(10);
    for (const line of uses) {
      expect(line, line).toMatch(/preview|projects\?\.|projects\.(installHome|onEnterWorkspace)|=> projects/);
    }
  });
});
