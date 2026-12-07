import { afterEach, describe, expect, it, vi } from "vitest";
import mvp02 from "./fixtures/report-input-mvp-02.json";
import { FakeDocument, target, tick, type FakeElement } from "./fake-dom.test-support";
import { DesktopProjects, PROJECT_NOTICE, ProjectAttackPathView, ProjectReportView, projectBackend } from "./desktop-projects";
import { renderModelReport } from "./report-render";
import { buildModelReport } from "./model-report";
import type { ModelReportInput } from "./model-types";
import { HOST_SESSION_COMMAND, NO_HOST_REASON } from "./project-host";
import { EngineProjectWorkspace } from "./project-workspace";
import { MOCK_ENGINE_BASE, MOCK_SESSION, MockProjectBackend } from "./project-mock";
import type { PathViewElements } from "./path-view";
// @ts-expect-error The app deliberately does not install @types/node; Vitest runs this in Node.
import { readFileSync } from "node:fs";

const MAIN: string = readFileSync(new URL("./main.ts", import.meta.url), "utf8");

function pathView(doc: FakeDocument, layout?: { canvas: FakeElement; summary: FakeElement; fit(): void }) {
  const select = Object.assign(doc.createElement("select"), { replaceChildren: () => {} });
  const core = {
    batch: (callback: () => void) => callback(), elements: () => ({ remove: () => {}, length: layout ? 1 : 0 }), add: () => {},
    resize: () => {}, fit: layout?.fit ?? (() => {}), zoom: () => 1, center: () => {}, on: () => {}, style: () => {}, destroy: () => {},
  };
  const elements = { select, banner: doc.createElement("p"), canvas: layout?.canvas ?? {}, summary: layout?.summary ?? doc.createElement("aside") };
  return new ProjectAttackPathView(elements as unknown as PathViewElements, doc.as(), (() => core) as never);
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
      .map((path) => [path.id, path.threat?.id, report.model.file]));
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
