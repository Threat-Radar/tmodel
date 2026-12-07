// #290: one open project at a time. Opening a project, or choosing a version,
// reads that exact version's views with #289's refreshModel, and the existing
// views (report, attack paths, Explore graph, requirements, risk) all switch to
// it together through ModelSession, so none can show another version's data.
// A save hands back the new version's views, which replace every view the same
// way; the workspace (#288) supplies the version list.

import { sameProposalSource, type ProposalSource } from "./ai-client";
import type { AiPath } from "./ai-contract";
import type { ProposalTarget } from "./ai-controller";
import type { AppView } from "./app-navigation";
import { EngineGraphDataProvider } from "./engine-graph-provider";
import { buildModelReport, type ModelReport } from "./model-report";
import type { ModelDataSource } from "./model-session";
import type { ModelSummary } from "./model-types";
import type { ProjectChrome, ProjectPage } from "./project-view";
import {
  checkProjectVersions,
  currentVersion,
  findVersion,
  riskSummaryOf,
  versionLabel,
  type ProjectSource,
  type ProjectVersion,
  type ProjectVersions,
  type ProjectWorkspaceProvider,
  type VersionRiskSummary,
} from "./project-workspace";
import { LatestRequestGuard } from "./request-guard";
import { isAbort, type ReviewApiClient } from "./review-client";
import { REVIEW_MATRIX, type RevisionViews } from "./review-contract";
import { CLOSED_VERSION_API, isProjectVersionLabel, projectVersionLabel, RevisionApi, type VersionApi } from "./revision-api";
import type { RiskCalculation } from "./risk-calculation";
import type { ReviewTarget, ReviewWorkbench, ReviewWorkbenchHost } from "./review-workbench";

/** The ModelSummary kind of a project version (desktop-projects.ts relabels its report). */
export const PROJECT_KIND = "project";

export interface ProjectAppHooks {
  /** Shows a model in every view (ModelSession.open). */
  showModel(model: ModelSummary): Promise<void>;
  activate(view: AppView): void;
  currentView(): AppView | undefined;
  /** Back to the example models after a project closes. */
  reopenExample(): void;
  /** Leaves the home screen, if it is still shown. */
  enterWorkspace(): void;
  focusOpenProject?(): void;
}

interface ShownVersion {
  version: ProjectVersion;
  views: RevisionViews;
  label: string;
  api: RevisionApi;
  report: ModelReport;
}

export class ProjectController implements ReviewWorkbenchHost {
  private versions?: ProjectVersions;
  private shown?: ShownVersion;
  private loading?: string;
  private error?: string;
  private notice?: string;
  private retryVersion?: string;
  private retryProject?: { versions: ProjectVersions; versionId: string; error: string };
  private shownExample?: ModelSummary;
  private readonly loads = new LatestRequestGuard();
  private readonly versionLists = new LatestRequestGuard();
  private readonly opens = new LatestRequestGuard();
  private readonly riskSummaries = new Map<string, Map<string, VersionRiskSummary>>();
  private workbench?: ReviewWorkbench;
  private busy = false;
  private opening?: number;
  private proposals?: { update(target: ProposalTarget | undefined): void; isSaving(): boolean };

  constructor(
    private readonly workspace: ProjectWorkspaceProvider,
    private readonly client: ReviewApiClient,
    private readonly chrome: ProjectChrome,
    private readonly hooks: ProjectAppHooks,
  ) {}

  attach(workbench: ReviewWorkbench): void {
    this.workbench = workbench;
  }

  attachProposals(proposals: NonNullable<ProjectController["proposals"]>): void {
    this.proposals = proposals;
  }

  private get isSaving(): boolean {
    return !!(this.workbench?.isSaving || this.proposals?.isSaving());
  }

  /** Projects need both the workspace (#288) and a verified review session (#289). */
  projectsAvailable(): boolean {
    return this.workspace.status().available && this.client.hasSession;
  }

  unavailableReason(): string {
    const status = this.workspace.status();
    if (!status.available) return status.reason;
    return this.client.hasSession ? "" : "This app has no verified review session, so projects stay closed.";
  }

  get isOpen(): boolean {
    return this.versions !== undefined;
  }

  get openProjectVersions(): ProjectVersions | undefined {
    return this.versions;
  }

  // --- opening -------------------------------------------------------------

  createProject(source: ProjectSource): Promise<boolean> {
    return this.fromWorkspace(() => this.workspace.createProject(source), "create the project");
  }

  openProject(): Promise<boolean> {
    return this.fromWorkspace(() => this.workspace.openProject(), "open the project");
  }

  /** A saved YAML file, opened read-only; a project can be started from it. */
  openThreatModel(): Promise<boolean> {
    return this.fromWorkspace(() => this.workspace.openThreatModel(), "open the threat model file");
  }

  /** Starts a project from the read-only file being shown. */
  startProjectFromFile(): void {
    const versions = this.versions;
    if (!versions || versions.project.kind !== "file") return;
    this.chrome.announce(`Starting a project from ${versions.project.name}…`);
    void this.createProject({ kind: "file", modelId: versions.project.id }).then(
      (opened) => { if (!opened) this.chrome.announce("No project was started."); },
      (error: unknown) => this.chrome.announce(message(error)),
    );
  }

  private async fromWorkspace(run: () => Promise<ProjectVersions | null>, what: string): Promise<boolean> {
    if (!this.projectsAvailable()) throw new Error(this.unavailableReason());
    if (this.busy || this.isSaving) throw new Error("Wait for the current project action to finish.");
    this.busy = true;
    try {
      const versions = await run().catch((error: unknown) => {
        throw new Error(`Could not ${what}: ${message(error)}`);
      });
      if (!versions) return false;
      const opened = await this.open(versions);
      if (!opened && this.retryProject?.versions === versions) {
        const retry = this.versions
          ? "Select Retry in the project bar."
          : "Use Open Project or Open Threat Model to try again.";
        throw new Error(`${this.retryProject.error} ${retry}`);
      }
      return opened;
    } finally {
      this.busy = false;
    }
  }

  /** Shows a project at its current version (or `versionId`). */
  async open(versions: ProjectVersions, versionId?: string): Promise<boolean> {
    if (this.isSaving) return false;
    const checked = checkProjectVersions(versions);
    const wanted = versionId ?? currentVersion(checked).id;
    const version = findVersion(checked, wanted);
    if (!version) throw new Error(`This project has no version ${wanted}.`);
    const request = this.opens.begin();
    this.opening = request.token;
    this.retryProject = undefined;
    this.error = undefined;
    this.chrome.announce(`Opening ${checked.project.name}…`);
    this.renderChrome();
    try {
      const views = await this.client.refreshModel(
        { model_id: checked.project.id, revision: wanted, matrix: REVIEW_MATRIX },
        request.signal,
      );
      if (!this.opens.isCurrent(request)) return false;
      if (this.isSaving) throw new Error("Wait for the current save to finish, then retry.");
      const previous = this.versions?.project;
      const unsaved = previous ? this.workbench?.unsavedForProject(previous.id) ?? 0 : 0;
      await this.show(checked, version, views, true);
      if (!this.opens.isCurrent(request)) return false;
      this.chrome.focusProject();
      this.chrome.announce(previous && previous.id !== checked.project.id && unsaved ? keptDrafts(previous.name, unsaved) : "");
      return true;
    } catch (error) {
      if (!this.opens.isCurrent(request)) return false;
      this.retryProject = { versions, versionId: wanted, error: `Could not open ${checked.project.name}: ${message(error)}` };
      this.chrome.announce("");
      this.renderChrome();
      return false;
    } finally {
      if (this.opening === request.token) {
        this.opening = undefined;
        this.renderChrome();
      }
      this.opens.complete(request);
    }
  }

  /** Version selector and history table. Never while a save is in flight. */
  viewVersion(versionId: string): Promise<boolean> {
    if (this.isSaving) {
      this.renderChrome();
      this.chrome.announce("Wait for the save to finish before changing the version.");
      return Promise.resolve(false);
    }
    if (versionId === this.shown?.version.id && !this.loading) return Promise.resolve(true);
    return this.load(versionId);
  }

  retry(): void {
    if (this.busy || this.isSaving) return;
    if (this.error && this.retryVersion) void this.load(this.retryVersion);
    else if (this.retryProject) void this.open(this.retryProject.versions, this.retryProject.versionId);
    else if (this.error) void this.refreshVersions();
  }

  close(): void {
    if (!this.versions) return;
    if (this.busy || this.isSaving) {
      this.chrome.announce("Wait for the current action to finish before closing the project.");
      return;
    }
    const unsaved = this.workbench?.unsavedForProject(this.versions.project.id) ?? 0;
    const name = this.versions.project.name;
    this.opens.cancel();
    this.versionLists.cancel();
    this.opening = undefined;
    this.loads.cancel();
    this.versions = undefined;
    this.shown = undefined;
    this.loading = undefined;
    this.retryProject = undefined;
    this.proposals?.update(undefined);
    this.chrome.exit();
    this.hooks.activate(this.hooks.currentView() ?? "report");
    this.workbench?.setMode("view");
    this.workbench?.targetChanged();
    this.hooks.reopenExample();
    this.chrome.announce(unsaved ? keptDrafts(name, unsaved) : `Closed ${name}.`);
    this.hooks.focusOpenProject?.();
  }

  private async load(versionId: string): Promise<boolean> {
    const versions = this.versions;
    const version = findVersion(versions, versionId);
    if (!versions || !version) {
      this.error = `This project has no version ${versionId}.`;
      this.renderChrome();
      return false;
    }
    const request = this.loads.begin();
    this.loading = versionId;
    this.error = undefined;
    this.retryVersion = undefined;
    this.renderChrome();
    this.workbench?.targetChanged();
    try {
      const views = await this.client.refreshModel(
        { model_id: versions.project.id, revision: versionId, matrix: REVIEW_MATRIX },
        request.signal,
      );
      if (!this.loads.isCurrent(request) || this.versions?.project.id !== versions.project.id) return false;
      await this.show(this.versions, findVersion(this.versions, versionId) ?? version, views);
      return this.loads.isCurrent(request);
    } catch (error) {
      if (isAbort(error) || !this.loads.isCurrent(request)) return false;
      this.loading = undefined;
      this.error = `Could not open ${versionLabel(version)}: ${message(error)}${this.shown ? ` ${versionLabel(this.shown.version)} is still shown.` : ""}`;
      this.retryVersion = versionId;
      this.renderChrome();
      this.workbench?.targetChanged();
      return false;
    } finally {
      this.loads.complete(request);
    }
  }

  /** Every view switches to `views`, which all belong to `version`. */
  private async show(versions: ProjectVersions, version: ProjectVersion, views: RevisionViews, opening = false): Promise<void> {
    if (views.model_id !== versions.project.id || views.revision !== version.id) {
      throw new Error("The engine returned another project's or version's views.");
    }
    const label = projectVersionLabel(versions.project.id, version.id);
    const model = views.reportInput.model;
    const summary: ModelSummary = {
      id: versions.project.id,
      file: label,
      title: versions.project.name,
      description: model.description,
      kind: PROJECT_KIND,
      kind_label: versions.project.kind === "file" ? "Threat model file, read-only" : "Project version",
      counts: model.counts,
      reviewed_threats: model.reviewed_threats,
    };
    const report = buildModelReport({ model: summary, graph: views.graph, attackPaths: views.attackPaths });
    const riskSummary = riskSummaryOf(views.risk);
    // Publish the new header and views in the same turn, after all revision data is ready.
    if (opening) {
      this.loads.cancel();
      this.versionLists.cancel();
      this.notice = undefined;
      this.retryVersion = undefined;
    }
    this.versions = versions;
    this.shown = { version, views, label, api: new RevisionApi(label, views), report };
    this.summaries(versions.project.id).set(version.id, riskSummary);
    this.loading = undefined;
    this.error = undefined;
    this.renderChrome();
    this.chrome.renderRisk(views, report, version, riskSummary);
    const display = this.hooks.showModel(summary);
    this.workbench?.targetChanged();
    if (opening) {
      this.chrome.enter();
      this.hooks.enterWorkspace();
      this.navigate(this.chrome.currentPage);
    }
    await display;
  }

  // --- the review workbench's host --------------------------------------------

  target(): ReviewTarget | undefined {
    const { versions, shown } = this;
    if (!versions || !shown) return undefined;
    return {
      projectId: versions.project.id,
      projectName: versions.project.name,
      kind: versions.project.kind,
      versions,
      version: shown.version,
      editable: versions.project.editable && shown.version.current && !this.loading && !this.proposals?.isSaving(),
      loading: this.loading !== undefined,
      views: shown.views,
      report: shown.report,
    };
  }

  private proposalTarget(): ProposalTarget | undefined {
    const target = this.target();
    if (!target) return undefined;
    const blocked = this.opening !== undefined ? "Wait for the selected project to open."
      : target.loading ? "Wait for the selected version to load."
      : target.kind !== "project" || !target.versions.project.editable ? "Open an editable project to generate proposals."
      : !target.version.current ? "Switch to the current version to generate proposals."
      : undefined;
    const saveBlocked = this.workbench?.isSaving ? "Wait for the review save to finish."
      : this.workbench?.unsavedForProject(target.projectId) ? "Save or discard your review changes before saving proposals."
      : undefined;
    return { projectId: target.projectId, revision: target.version.id,
      projectName: target.projectName, versionLabel: versionLabel(target.version), blocked, saveBlocked };
  }

  async reopenPendingProposal(source: ProposalSource): Promise<boolean> {
    if (this.isOpen || this.busy || this.opening !== undefined || !this.projectsAvailable()) return false;
    const versions = await this.workspace.listVersions(source.projectId);
    if (this.isOpen || this.busy || this.opening !== undefined || versions.project.id !== source.projectId) return false;
    return this.open(versions, source.revision);
  }

  /** A confirmed proposal save uses the same revision loader and providers as review. */
  async openProposalVersion(source: ProposalSource, revision: string): Promise<boolean> {
    const versions = this.versions;
    const original = this.shown;
    if (!versions || this.loading || versions.project.id !== source.projectId) return false;
    if (original?.version.id === revision) return true;
    const next = checkProjectVersions(await this.workspace.listVersions(source.projectId));
    const version = findVersion(next, revision);
    const parentIndex = next.versions.findIndex((candidate) => candidate.id === source.revision);
    if (next.project.id !== source.projectId || !version || parentIndex < 0
      || next.versions[parentIndex + 1] !== version) return false;
    const views = await this.client.refreshModel({ model_id: source.projectId, revision, matrix: REVIEW_MATRIX });
    if (this.versions !== versions || this.shown !== original || this.loading) return false;
    this.loads.cancel();
    await this.show(next, version, views);
    return sameProposalSource(this.proposalTarget(), { projectId: source.projectId, revision });
  }

  /** Use the saved revision's route ID for the generated relationship and ordered steps. */
  selectSavedProposal(source: ProposalSource, paths: readonly AiPath[], previousPaths?: ReadonlySet<string>): string | undefined {
    const target = this.target();
    if (!target || target.loading || target.projectId !== source.projectId
      || target.version.id !== source.revision) return undefined;
    for (const path of paths) {
      const shown = target.report.attackPaths.some((row) => row.id === path.id && row.threat?.id === path.threat);
      if (!shown) continue;
      const entry = target.views.reviewTargets.routes.find(({ threat_id, route, effective }) =>
        effective && threat_id === path.threat
        && (route.authored_path === path.id || route.rating_paths.includes(path.id))
        && route.steps.length === path.steps.length
        && route.steps.every((step, index) => step === path.steps[index].id));
      if (entry && this.workbench?.selectTarget({
        model_id: source.projectId, revision: source.revision, threat_id: path.threat, route_id: entry.route.id,
      })) return path.id;
    }
    // After reopening, the confirmed successor and its source identify the newly appended paths.
    if (previousPaths) {
      for (const { threat_id, route, effective } of target.views.reviewTargets.routes) {
        const pathId = route.authored_path;
        if (!effective || !pathId || previousPaths.has(pathId)
          || !target.report.attackPaths.some((row) => row.id === pathId && row.threat?.id === threat_id)) continue;
        if (this.workbench?.selectTarget({ model_id: source.projectId, revision: source.revision,
          threat_id, route_id: route.id })) return pathId;
      }
    }
    return undefined;
  }

  showProposalSaveNotice(message: string): void {
    this.notice = message;
    this.renderChrome();
  }

  exampleShown(model: ModelSummary): void {
    this.shownExample = model;
    if (!this.versions) this.workbench?.targetChanged();
  }

  example(): { title: string } | undefined {
    return this.versions ? undefined : this.shownExample;
  }

  async saved(views: RevisionViews): Promise<void> {
    const versions = this.versions;
    if (!versions || views.model_id !== versions.project.id) return;
    let next: ProjectVersions;
    this.notice = undefined;
    try {
      next = checkProjectVersions(await this.workspace.listVersions(versions.project.id));
      if (next.project.id !== views.model_id || !findVersion(next, views.revision)) {
        throw new Error("the saved model or version is missing from the list");
      }
    } catch {
      next = withSavedVersion(versions, views.revision);
      this.notice = "The version list could not be refreshed, so the new version is shown without its description or date.";
    }
    if (this.versions !== versions) return;
    // A version load that started before the save is older than it: drop it.
    this.loads.cancel();
    await this.show(next, findVersion(next, views.revision)!, views);
  }

  async loadVersion(versionId: string): Promise<boolean> {
    const projectId = this.versions?.project.id;
    if (!findVersion(this.versions, versionId)) await this.refreshVersions();
    if (this.versions?.project.id !== projectId) return false;
    return this.viewVersion(versionId);
  }

  async refreshVersions(openLatest = false, reloadContents = false, forPendingProposal = false): Promise<ProjectVersions | undefined> {
    const versions = this.versions;
    const blocked = () => forPendingProposal ? this.workbench?.isSaving : this.isSaving;
    if (!versions || blocked()) return undefined;
    const request = this.versionLists.begin();
    try {
      const next = checkProjectVersions(await this.workspace.listVersions(versions.project.id, request.signal));
      if (!this.versionLists.isCurrent(request) || this.versions !== versions || blocked()) return undefined;
      if (next.project.id !== versions.project.id) throw new Error("The workspace returned another project's versions.");
      this.versions = next;
      const shown = this.shown && findVersion(next, this.shown.version.id);
      if (this.shown && shown) this.shown = { ...this.shown, version: shown };
      this.notice = `The version list was reloaded. ${versionLabel(currentVersion(next))} is the current version.`;
      this.error = undefined;
      this.renderChrome();
      this.workbench?.targetChanged();
      if (openLatest) {
        const revision = currentVersion(next).id;
        const loaded = await (reloadContents ? this.load(revision) : this.viewVersion(revision));
        if (!loaded || !this.versionLists.isCurrent(request)) return undefined;
      }
      return next;
    } catch (error) {
      if (isAbort(error) || !this.versionLists.isCurrent(request) || this.versions !== versions) return undefined;
      this.error = `Could not reload the version list: ${message(error)}`;
      this.renderChrome();
      return undefined;
    } finally {
      this.versionLists.complete(request);
    }
  }

  startProjectFromExample(): void {
    const example = this.shownExample;
    if (!example || this.versions) return;
    this.chrome.announce(`Starting a project from ${example.title}…`);
    void this.createProject({ kind: "example", file: example.file, title: example.title }).then(
      (opened) => { if (!opened) this.chrome.announce("No project was started."); },
      (error: unknown) => this.chrome.announce(message(error)),
    );
  }

  showReview(): void {
    this.navigate("review");
  }

  showPaths(): void {
    this.navigate("paths");
  }

  unsavedChanged(): void {
    if (this.versions) this.renderChrome();
  }

  // --- navigation -----------------------------------------------------------------

  navigate(page: ProjectPage, { focusReview = true } = {}): void {
    this.chrome.setPage(page);
    this.workbench?.setMode(page === "review" ? "review" : "view");
    if (page === "risk") {
      this.chrome.focusRisk();
      return;
    }
    this.hooks.activate(page === "review" ? "paths" : page);
    if (page === "review" && focusReview) this.workbench?.focus();
  }

  /** The app activated a view on its own (such as "Open in path view"). */
  viewShown(view: AppView): void {
    if (!this.versions) return;
    const page: ProjectPage = view === "paths" && this.chrome.currentPage === "review" ? "review"
      : view === "graph" ? "graph" : view === "paths" ? "paths" : view === "help" ? "help" : "report";
    if (page === this.chrome.currentPage) return;
    this.chrome.setPage(page);
    this.workbench?.setMode(page === "review" ? "review" : "view");
  }

  // --- ModelSession and provider integration ---------------------------------------

  isProjectFile(file: string | undefined): boolean {
    return isProjectVersionLabel(file);
  }

  /** The shown version's in-memory views; another project label gets nothing, not the engine. */
  source(model: ModelSummary): ModelDataSource | undefined {
    if (!isProjectVersionLabel(model.file)) return undefined;
    const shown = this.shown;
    if (!shown || shown.label !== model.file) {
      const closed = () => Promise.reject(new Error("This project version is no longer open."));
      return { getModelGraph: closed, getAttackPathResults: closed };
    }
    return {
      getModelGraph: () => Promise.resolve(shown.views.graph),
      getAttackPathResults: () => Promise.resolve({ responses: [...shown.views.attackPaths], failures: [] }),
    };
  }

  revisionApi(file: string | undefined): VersionApi | undefined {
    if (!isProjectVersionLabel(file)) return undefined;
    const shown = this.shown;
    return shown && shown.label === file ? shown.api : CLOSED_VERSION_API;
  }

  calculateRisk(file: string, matrix: string): Promise<RiskCalculation> | undefined {
    const api = this.revisionApi(file);
    return api ? new EngineGraphDataProvider(file, api.engineBase, api.fetch).getRiskCalculation(matrix) : undefined;
  }

  private summaries(projectId: string): Map<string, VersionRiskSummary> {
    let summaries = this.riskSummaries.get(projectId);
    if (!summaries) {
      summaries = new Map();
      this.riskSummaries.set(projectId, summaries);
    }
    return summaries;
  }

  private renderChrome(): void {
    const versions = this.versions;
    if (!versions) return;
    this.proposals?.update(this.proposalTarget());
    this.chrome.render({
      versions,
      shown: this.shown?.version,
      loading: this.loading,
      error: this.error ?? this.retryProject?.error,
      notice: this.notice,
      riskSummaries: this.summaries(versions.project.id),
      unsaved: this.workbench?.unsavedForProject(versions.project.id) ?? 0,
      saving: this.isSaving,
    });
  }
}

function keptDrafts(name: string, count: number): string {
  return `${name} has ${count} unsaved ${count === 1 ? "change" : "changes"} kept until you quit tmodel. Reopen the project to recover them.`;
}

/** The version list after a save when the workspace cannot list it: the saved version is current. */
export function withSavedVersion(versions: ProjectVersions, revision: string): ProjectVersions {
  if (findVersion(versions, revision)) {
    return { ...versions, versions: versions.versions.map((version) => ({ ...version, current: version.id === revision })) };
  }
  return {
    ...versions,
    versions: [
      ...versions.versions.map((version) => ({ ...version, current: false })),
      { id: revision, number: null, description: null, date: null, riskSummary: null, current: true },
    ],
  };
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
