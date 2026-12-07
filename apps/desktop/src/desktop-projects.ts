// #290: the desktop app's projects, review and home entry points, wired into
// the existing shell. main.ts calls this only outside the browser preview
// build, so none of it (markup, styles or requests) reaches GitHub Pages.
//
// What is available follows what the engine and host provide: without the
// host's session (project-host.ts) the app stays exactly as read-only as
// before, apart from the home page saying so. A Vite development server can use
// the shared-example mock (?projectSource=mock) to try the screens.

import { AiClient, sameProposalSource } from "./ai-client";
import { nativeProposalRecovery, productionAiAdapters } from "./ai-native";
import { AiProposalController, type ProposalState } from "./ai-controller";
import { AiProposalPanel } from "./ai-panel";
import { aiMockRequested, createAiMock, mockProposalReplay } from "./ai-mock";
import { FORGET_PROPOSAL_WARNING, PendingRecoveryError, type PendingProposalSave, type ProposalPersistence } from "./ai-persistence";
import { html } from "./safe-html";
import aiStyles from "./ai-panel.css?inline";
import type { AppNavigation, AppView } from "./app-navigation";
import { HomeEntryPoints, type HomeActions } from "./home-entry";
import type { ModelListResponse, ModelSummary } from "./model-types";
import { AttackPathView } from "./path-view";
import { ModelReportView, type ReportViewElements } from "./report-view";
import { PROJECT_KIND, ProjectController } from "./project-controller";
import { connectProjectHost, isNativeProjectHost, nativeProjectRequest, ProjectHostHolder } from "./project-host";
import { MOCK_ENGINE_BASE, MOCK_SESSION, MockProjectBackend } from "./project-mock";
import { ProjectChrome } from "./project-view";
import { EngineProjectWorkspace, WorkspaceClient, type ProjectSource, type ProjectWorkspaceProvider } from "./project-workspace";
import { REVIEW_MATRIX, type ReviewTargetRoute } from "./review-contract";
import { ReviewApiClient, type ReviewSessionSource } from "./review-client";
import { ReviewWorkbench } from "./review-workbench";
import type { ModelReport } from "./model-report";
import projectStyles from "./project-screens.css?inline";

/**
 * The model report, saying what a project version is. The shared renderer
 * calls every model an example (true of the bundled models and the browser
 * preview); a project starts from a model the user chose, so its header says
 * so instead. Only the header's two lines change.
 */
export class ProjectReportView extends ModelReportView {
  private readonly content: HTMLElement;

  constructor(elements: ReportViewElements, callbacks: ConstructorParameters<typeof ModelReportView>[1]) {
    super(elements, callbacks);
    this.content = elements.content;
  }

  override show(report: ModelReport): void {
    super.show(report);
    if (report.model.kind !== PROJECT_KIND) return;
    const root = this.content as HTMLElement & ParentNode;
    const eyebrow = root.querySelector?.(".report-header .eyebrow");
    if (eyebrow) eyebrow.textContent = `Threat model · ${report.model.kindLabel}`;
    const banner = root.querySelector?.(".report-header .example-banner");
    if (banner) banner.textContent = PROJECT_NOTICE;
  }
}

export const PROJECT_NOTICE = "Project version. A project starts from a model you chose and keeps every saved version. "
  + "AI-proposed threats and attack paths stay hypotheses until a human reviewer accepts them, and a review saved "
  + "here is recorded in the project, not the sponsor's acceptance of a proposal.";

/** The attack-path view, telling the review panel which path it shows. */
export class ProjectAttackPathView extends AttackPathView {
  onPathShown?: (pathId: string | undefined, threatId?: string, modelFile?: string, selected?: boolean) => void;
  canSelectPath = () => true;
  private pathReport?: ModelReport;

  override setReport(report: ModelReport | undefined, message?: string): void {
    this.pathReport = report;
    this.updatePath(() => super.setReport(report, message));
  }

  override showPath(pathId: string): void {
    if (!this.canSelectPath()) {
      this.elements.select.value = this.currentPathId ?? "";
      return;
    }
    this.updatePath(() => super.showPath(pathId), true);
  }

  /** Show an effective route's authored path (or one of its rating paths) in the same revision. */
  showReviewPath(entry: ReviewTargetRoute, modelFile: string): void {
    if (this.pathReport?.model.file !== modelFile) return;
    const paths = this.pathReport.attackPaths.filter((path) => path.threat?.id === entry.threat_id);
    const path = paths.find(({ id }) => id === entry.route.authored_path)
      ?? paths.find(({ id }) => entry.route.rating_paths.includes(id));
    if (path) this.updatePath(() => super.showPath(path.id));
  }

  override resize(): void {
    if (this.elements.canvas.clientWidth > 0 && this.elements.canvas.clientHeight > 0) super.resize();
  }

  private updatePath(update: () => void, selected = false): void {
    // The workbench decides whether this path can be shown. Let it update the
    // panel before measuring the canvas, keeping the pending fit if hidden.
    const visible = this.visible;
    this.visible = false;
    try {
      update();
      const path = this.pathReport?.attackPaths.find((row) => row.id === this.currentPathId);
      this.onPathShown?.(path?.id, path?.threat?.id, this.pathReport?.model.file, selected);
    } finally {
      this.visible = visible;
    }
    this.resize();
  }

  /** Review mode changes the canvas dimensions. Fit once the destination layout is active. */
  revealSavedPath(pathId: string, isCurrent: () => boolean): void {
    const { canvas, select, summary } = this.elements;
    canvas.ownerDocument.defaultView?.requestAnimationFrame(() => {
      if (!isCurrent()) return;
      this.showPath(pathId);
      select.focus({ preventScroll: true });
      // The workspace scrolls in stacked layouts. Wide layouts scroll its columns.
      for (const container of [canvas.closest<HTMLElement>(".path-workspace"), canvas.parentElement, summary.parentElement]) {
        if (container) container.scrollTop = 0;
      }
    });
  }
}

export interface ProjectBackend {
  workspace: ProjectWorkspaceProvider;
  /** The native host session for workspace and review operations. */
  session: ReviewSessionSource;
  engineBase?: string;
  fetch?: typeof fetch;
  mock: boolean;
  ai?: { client: AiClient; persistence?: ProposalPersistence };
  /** Settles once the host has said whether it offers projects. */
  ready: Promise<void>;
  /** Present only in the native app. */
  nativeSession?: () => "connecting" | "available" | "unavailable";
}

/**
 * The local engine's #288 and #289 routes, with the token and pickers of the
 * desktop host (project-host.ts), which offers none until its commands exist:
 * then projects stay unavailable. `?projectSource=mock` selects the mock only
 * in a Vite development server: import.meta.env.DEV is false in every build,
 * so the mock and its examples are left out of the app.
 */
export function projectBackend(parameters: URLSearchParams): ProjectBackend {
  if (import.meta.env.DEV && parameters.get("projectSource") === "mock") {
    const aiDemo = aiMockRequested(parameters);
    const mock = new MockProjectBackend({ proposals: aiDemo ? mockProposalReplay : undefined });
    return { workspace: mock.workspace, session: MOCK_SESSION, engineBase: MOCK_ENGINE_BASE, fetch: mock.fetch,
      mock: true, ready: Promise.resolve(), ai: aiDemo ? createAiMock(mock) : undefined };
  }
  const host = new ProjectHostHolder();
  const session: ReviewSessionSource = { current: () => host.session() ? { request: nativeProjectRequest } : undefined };
  let connecting = true;
  const ready = connectProjectHost()
    .then((connected) => host.set(connected), () => undefined)
    .finally(() => { connecting = false; });
  const nativeSession = (): "connecting" | "available" | "unavailable" => {
    if (connecting) return "connecting";
    return host.session() ? "available" : "unavailable";
  };
  const ai = productionAiAdapters();
  return { workspace: new EngineProjectWorkspace(host, new WorkspaceClient(session)), session, mock: false, ready,
    nativeSession: isNativeProjectHost() ? nativeSession : undefined,
    ai: { client: new AiClient(ai.transport), persistence: ai.persistence } };
}

export interface DesktopProjectsOptions {
  documentRoot: Document;
  backend: ProjectBackend;
  workspace: HTMLElement;
  header: HTMLElement;
  appPanels: readonly HTMLElement[];
  pathSummary: HTMLElement;
  pathView: ProjectAttackPathView;
  navigation: Pick<AppNavigation, "activate" | "currentView">;
  showModel(model: ModelSummary): Promise<void>;
  reopenExample(model: ModelSummary | undefined): void;
}

export class DesktopProjects {
  readonly controller: ProjectController;
  readonly workbench: ReviewWorkbench;
  readonly chrome: ProjectChrome;
  private examples: readonly ModelSummary[] = [];
  private lastExample?: ModelSummary;
  private enterWorkspace: () => void = () => {};
  private readonly beforeEnter: (() => void)[] = [];
  private readonly pendingRecovery: HTMLElement;

  constructor(private readonly options: DesktopProjectsOptions) {
    const { documentRoot, backend } = options;
    const style = documentRoot.createElement("style");
    style.textContent = projectStyles + aiStyles;
    documentRoot.head.append(style);
    const client = new ReviewApiClient(backend.session, backend.engineBase, backend.fetch);
    const projectActions = documentRoot.createElement("div");
    projectActions.className = "workspace-project-actions";
    projectActions.hidden = !backend.workspace.status().available || !client.hasSession;
    const openProject = documentRoot.createElement("button");
    const openThreatModel = documentRoot.createElement("button");
    this.chrome = new ProjectChrome(options.workspace, options.appPanels, {
      selectVersion: (id) => void this.controller.viewVersion(id),
      navigate: (page) => this.controller.navigate(page),
      close: () => this.controller.close(),
      retry: () => this.controller.retry(),
      startProject: () => this.controller.startProjectFromFile(),
    }, documentRoot);
    this.controller = new ProjectController(backend.workspace, client, this.chrome, {
      showModel: (model) => options.showModel(model),
      activate: (view) => options.navigation.activate(view),
      currentView: () => options.navigation.currentView,
      reopenExample: () => options.reopenExample(this.lastExample ?? this.examples[0]),
      focusOpenProject: () => openProject.focus(),
      enterWorkspace: () => {
        for (const callback of this.beforeEnter) callback();
        this.enterWorkspace();
      },
    });
    this.workbench = new ReviewWorkbench(client, this.controller, documentRoot, {
      reveal: () => options.pathView.resize(),
      show: (entry, file) => options.pathView.showReviewPath(entry, file),
    });
    this.controller.attach(this.workbench);
    options.pathView.onPathShown = (...path) => this.workbench.pathChanged(...path);
    options.pathView.canSelectPath = () => !this.workbench.isSaving;

    let opening = false;
    const addOpenAction = (button: HTMLButtonElement, label: string, open: () => Promise<boolean>) => {
      button.type = "button";
      button.className = "review-secondary";
      button.textContent = label;
      button.addEventListener("click", async () => {
        if (opening) return;
        opening = true;
        this.chrome.announce("");
        try {
          await open();
        } catch (error) {
          this.chrome.announce(error instanceof Error ? error.message : String(error));
        } finally {
          opening = false;
        }
      });
      projectActions.append(button);
    };
    addOpenAction(openProject, "Open Project", () => this.controller.openProject());
    addOpenAction(openThreatModel, "Open Threat Model", () => this.controller.openThreatModel());
    this.chrome.announcer.className = "workspace-project-status";
    projectActions.append(this.chrome.announcer);
    options.header.append(projectActions);
    this.pendingRecovery = documentRoot.createElement("section");
    this.pendingRecovery.className = "ai-detached-recovery";
    this.pendingRecovery.setAttribute("aria-label", "Pending proposal saves");
    this.pendingRecovery.hidden = true;
    projectActions.after(this.pendingRecovery);
    void backend.ready.then(() => {
      projectActions.hidden = !this.controller.projectsAvailable();
      this.workbench.targetChanged();
    });

    // The project bar and side navigation follow the header; the Risk Score panel joins the views.
    options.header.after(this.chrome.bar, this.chrome.navigation);
    options.workspace.append(this.chrome.riskPanel);
    // The review panel sits under the path summary in the attack-path view's side column.
    const side = documentRoot.createElement("div");
    side.className = "path-side";
    options.pathSummary.replaceWith(side);
    side.append(options.pathSummary, this.workbench.element);
    const toolbar = options.workspace.querySelector(".path-view-toolbar");
    if (toolbar) {
      let saving = false;
      const ai = new AiProposalController({
        changed: (state) => {
          panel.render(state);
          renderRecovery(state);
          if (saving === ai.isSaving) return;
          saving = ai.isSaving;
          this.controller.unsavedChanged();
          this.workbench.targetChanged();
        },
        reloadCurrent: async (source) => {
          const target = this.controller.target();
          if (!target || !sameProposalSource({ projectId: target.projectId, revision: target.version.id }, source)) return false;
          return !!await this.controller.refreshVersions(true, true, ai.state.working === "forget");
        },
        showSaved: async (source, revision, paths) => {
          const before = this.controller.target();
          const previousPaths = paths.length ? undefined : new Set((before?.version.id === source.revision
            ? before.views : await client.refreshModel({
              model_id: source.projectId, revision: source.revision, matrix: REVIEW_MATRIX,
            })).graph.nodes.filter((node) => node.domain_type === "AttackPath").map(({ id }) => id));
          if (!await this.controller.openProposalVersion(source, revision)) return false;
          const saved = this.controller.target();
          const pathId = this.controller.selectSavedProposal({ projectId: source.projectId, revision }, paths, previousPaths);
          const message = import.meta.env.DEV && backend.mock ? "Mock version saved in memory." : "Proposal version saved.";
          this.controller.showProposalSaveNotice(pathId ? message : `${message} The generated review targets are unavailable.`);
          if (pathId) {
            this.controller.navigate("review", { focusReview: false });
            options.pathView.revealSavedPath(pathId, () =>
              this.chrome.currentPage === "review" && this.controller.target()?.views === saved?.views);
          }
          return true;
        },
      }, backend.ai?.client, backend.ai?.persistence, import.meta.env.DEV && backend.mock && !!backend.ai);
      const panel = new AiProposalPanel(documentRoot, ai);
      const fit = toolbar.querySelector("#path-view-fit");
      if (fit) {
        const controls = documentRoot.createElement("div");
        controls.className = "ai-toolbar-controls";
        fit.before(controls);
        controls.append(fit, panel.entry);
      } else {
        toolbar.append(panel.entry);
      }
      toolbar.after(panel.element);
      this.controller.attachProposals({ update: (target) => ai.setTarget(target), isSaving: () => ai.isSaving });
      let checking: string | undefined;
      let confirming: string | undefined;
      let recoveryMarkup = "";
      const renderRecovery = (state: ProposalState) => {
        const detached = state.pendingSaves.filter(({ pending }) => pending.projectId !== state.target?.projectId);
        if (!detached.some(({ pending }) => pending.operationId === confirming)) confirming = undefined;
        this.pendingRecovery.hidden = detached.length === 0;
        const markup = html`${detached.map(({ pending, problem }) => html`<div class="review-notice">
<p role="status"><strong>Pending proposal save from Version ${Number(pending.revision.slice(1))}</strong>${detached.length > 1 ? html` · Project ${pending.projectId.slice(-8)}` : ""}</p>
<p>${checking === pending.operationId ? "Checking the original project…" : problem?.message ?? "Check the original project to learn whether this save committed."}</p>
${confirming === pending.operationId ? html`<p>${FORGET_PROPOSAL_WARNING}</p>
<button type="button" class="review-secondary" data-recovery-action="cancel" data-operation="${pending.operationId}">Keep Tracking</button>
<button type="button" class="review-secondary" data-recovery-action="confirm" data-operation="${pending.operationId}">Forget Pending Save</button>`
          : html`<button type="button" class="review-secondary" data-recovery-action="check" data-operation="${pending.operationId}"${checking || state.working ? " disabled" : ""}>Check Save Outcome</button>
${problem?.canForget ? html`<button type="button" class="review-secondary" data-recovery-action="forget" data-operation="${pending.operationId}"${checking || state.working ? " disabled" : ""}>Forget Pending Save…</button>` : ""}`}
</div>`)}`.value;
        if (markup === recoveryMarkup) return;
        const hadFocus = this.pendingRecovery.contains(documentRoot.activeElement);
        recoveryMarkup = markup;
        this.pendingRecovery.innerHTML = markup;
        if (hadFocus) this.pendingRecovery.querySelector<HTMLElement>("button:enabled")?.focus();
      };
      const checkPending = async (pending: PendingProposalSave) => {
        checking = pending.operationId;
        try {
          renderRecovery(ai.state);
          if (this.controller.isOpen && this.controller.target()?.projectId !== pending.projectId) {
            throw new PendingRecoveryError("close_other_project");
          }
          const projectId = await nativeProposalRecovery.reopen(pending);
          if (projectId !== pending.projectId || !await this.controller.reopenPendingProposal(pending)) {
            throw new PendingRecoveryError("temporary");
          }
          this.controller.navigate("paths");
          ai.openPanel();
          await ai.checkSave();
          return true;
        } catch (error) {
          ai.reportPendingFailure(pending, error);
          return false;
        } finally {
          checking = undefined;
          renderRecovery(ai.state);
        }
      };
      this.pendingRecovery.addEventListener("click", (event) => {
        const button = (event.target as Element).closest<HTMLButtonElement>("[data-recovery-action]");
        const entry = ai.state.pendingSaves.find(({ pending }) => pending.operationId === button?.dataset.operation);
        if (!button || !entry || checking || ai.state.working) return;
        const { pending } = entry;
        if (button.dataset.recoveryAction === "check") void checkPending(pending);
        else if (button.dataset.recoveryAction === "confirm" && confirming === pending.operationId) {
          confirming = undefined;
          void ai.forgetPending(pending);
        } else {
          confirming = button.dataset.recoveryAction === "forget" && entry.problem?.canForget ? pending.operationId : undefined;
          renderRecovery(ai.state);
        }
      });
      if (!backend.mock) {
        void backend.ready.then(async () => {
          const pendingSaves = await nativeProposalRecovery.pending();
          for (const { projectId, revision, operationId } of pendingSaves) ai.restorePending({ projectId, revision }, operationId);
          for (const pending of pendingSaves) {
            if (this.controller.isOpen || checking || await checkPending(pending)) break;
          }
        }).catch(() => this.chrome.announce("Pending proposal saves could not be read."));
      }
    }
    // Unsaved review input lives in memory: ask before the window unloads with some.
    documentRoot.defaultView?.addEventListener("beforeunload", (event) => {
      if (this.workbench.unsavedEverywhere > 0) event.preventDefault();
    });
    // A development server's mock only: builds leave the banner out with the mock.
    if (import.meta.env.DEV && backend.mock) {
      const banner = documentRoot.createElement("p");
      banner.className = "project-mock-banner";
      banner.setAttribute("role", "note");
      banner.textContent = "Development mock: projects, versions and reviews use the shared contract examples in memory. Nothing is saved, and the values after a save are the example's, not your input's.";
      options.header.before(banner);
    }
  }

  // --- main.ts hooks -------------------------------------------------------------

  get isOpen(): boolean {
    return this.controller.isOpen;
  }

  isProjectFile(file: string | undefined): boolean {
    return this.controller.isProjectFile(file);
  }

  source(model: ModelSummary) {
    return this.controller.source(model);
  }

  revisionApi(file: string | undefined) {
    return this.controller.revisionApi(file);
  }

  calculateRisk(file: string, matrix: string) {
    return this.controller.calculateRisk(file, matrix);
  }

  /** The picker shows an example: remember it, for "Start a project" and closing a project. */
  exampleShown(model: ModelSummary): void {
    this.lastExample = model;
    this.controller.exampleShown(model);
  }

  examplesListed(response: ModelListResponse): void {
    this.examples = response.models;
  }

  viewShown(view: AppView): void {
    this.controller.viewShown(view);
  }

  createProject(source: ProjectSource): Promise<boolean> {
    return this.controller.createProject(source);
  }

  projectsAvailable(): boolean {
    return this.controller.projectsAvailable();
  }

  /** Runs before a project takes over the window, such as closing a screen opened from home. */
  onEnterWorkspace(callback: () => void): void {
    this.beforeEnter.push(callback);
  }

  unavailableReason(): string {
    return this.controller.unavailableReason();
  }

  /** Returns pending recovery controls to the workspace when the welcome screen closes. */
  leaveHome(): void {
    this.options.header.append(this.pendingRecovery);
  }

  installHome(content: HTMLElement, enter: () => void, extra: Pick<HomeActions, "importProduct"> = {}): HomeEntryPoints {
    const home = new HomeEntryPoints({
      ...extra,
      openThreatModel: () => this.controller.openThreatModel(),
      openProject: () => this.controller.openProject(),
      exploreExamples: enter,
    }, () => {
      const nativeSession = this.options.backend.nativeSession?.();
      if (nativeSession === "connecting") return { kind: "connecting" };
      if (this.controller.projectsAvailable()) return { kind: "available" };
      return {
        kind: "unavailable",
        reason: nativeSession === "unavailable"
          ? "The desktop app could not establish a local engine session for projects."
          : this.controller.unavailableReason(),
      };
    }, this.options.documentRoot);
    content.append(home.element, this.pendingRecovery);
    // The host answers after start-up: show what it offers once it has.
    void this.options.backend.ready.then(() => {
      if (content.isConnected) home.render();
    });
    this.enterWorkspace = enter;
    return home;
  }
}
