// #290: Review & Edit uses the saved revision's review-target inventory.
// Each route has its own draft. Save New Version sends a single request
// against the version the review context was read from.
//
// Input is never lost: a draft is cleared only after the engine confirms the
// save, and a conflict, refusal or failure keeps it. Saves work only on the
// current version and only for actions the engine's permitted_actions allow;
// every other case renders read-only.

import { LatestRequestGuard } from "./request-guard";
import type { ModelReport } from "./model-report";
import { currentVersion, versionLabel, type ProjectVersion, type ProjectVersions } from "./project-workspace";
import type { ReviewApiClient } from "./review-client";
import { isAbort } from "./review-client";
import {
  FEASIBILITY_VALUES,
  IMPACT_CATEGORIES,
  REVIEW_MATRIX,
  ReviewApiError,
  SEVERITY_VALUES,
  checkReviewTargetContext,
  malformed,
  matchesCreatedScore,
  selectedRouteId,
  type ContextRequest,
  type FeasibilityValue,
  type ImpactCategory,
  type ReviewContext,
  type ReviewTargetRoute,
  type ReviewSelection,
  type RiskScoreCreation,
  type RevisionViews,
  type SaveRequest,
  type SeverityValue,
} from "./review-contract";
import {
  clearSaved,
  draftChangeCount,
  editCreation,
  planSave,
  confirmedSave,
  routeKey,
  RouteDraft,
  setFeasibility,
  setImpact,
  setReviewField,
  snapshot,
  type DraftProblem,
} from "./review-drafts";
import {
  changeLines,
  renderReviewContext,
  revisionName,
  ReviewNames,
  riskValues,
  routeRisk,
} from "./review-render";
import { projectVersionLabel } from "./revision-api";
import { html } from "./safe-html";

export type ReviewMode = "view" | "review";

/** The project version the app shows, with the views it was built from. */
export interface ReviewTarget {
  projectId: string;
  projectName: string;
  /** A project, or a threat model file opened read-only. */
  kind: "project" | "file";
  versions: ProjectVersions;
  version: ProjectVersion;
  /** Only a project's current version can be reviewed and saved. */
  editable: boolean;
  loading: boolean;
  views: RevisionViews;
  report: ModelReport;
}

export interface ReviewWorkbenchHost {
  target(): ReviewTarget | undefined;
  /** The read-only example shown when no project is open. */
  example(): { title: string } | undefined;
  projectsAvailable(): boolean;
  /** A save was confirmed: show its views, from its revision, everywhere. */
  saved(views: RevisionViews): Promise<void>;
  /** Shows another version (after a conflict, or to return to the current one). */
  loadVersion(versionId: string): Promise<boolean>;
  /** Re-reads the version list, for when a save's outcome is unknown. */
  refreshVersions(openLatest?: boolean): Promise<ProjectVersions | undefined>;
  startProjectFromExample(): void;
  showReview(): void;
  showPaths(): void;
  unsavedChanged(count: number): void;
}

type ContextState =
  | { status: "idle" }
  | { status: "loading"; key: string }
  | { status: "ready"; key: string; context: ReviewContext }
  | { status: "failed"; key: string; error: unknown };

interface SaveOutcome {
  revision: string;
  text: string;
}

interface PendingSave {
  request: SaveRequest;
  reviewerId: string;
  draft: RouteDraft;
  submitted: RouteDraft;
  status: "pending" | "checking" | "different";
  unconfirmedRevision?: string;
  message: string;
}

export class ReviewWorkbench {
  readonly element: HTMLElement;
  private readonly heading: HTMLElement;
  private readonly targetLine: HTMLElement;
  private readonly routeRow: HTMLElement;
  private readonly routeSelect: HTMLSelectElement;
  private readonly body: HTMLElement;
  private readonly changes: HTMLElement;
  private readonly actions: HTMLElement;
  private readonly recovery: HTMLElement;
  private readonly recoveryText: HTMLElement;
  private readonly recoveryButton: HTMLButtonElement;
  private readonly saveButton: HTMLButtonElement;
  private readonly discardButton: HTMLButtonElement;
  private readonly status: HTMLElement;
  private readonly alert: HTMLElement;

  private mode: ReviewMode = "view";
  private pathId?: string;
  private pathThreatId?: string;
  private pathModelFile?: string;
  private readonly routeChoices = new Map<string, string>();
  private readonly projectRouteChoices = new Map<string, string>();
  private created?: { modelId: string; revision: string; selection: string; scoreId: string; input: RiskScoreCreation };
  private context: ContextState = { status: "idle" };
  private readonly contextRequests = new LatestRequestGuard();
  /** Unsaved input, per project and route, kept until saved or discarded. */
  private readonly drafts = new Map<string, Map<string, RouteDraft>>();
  private readonly pendingSaves = new Map<string, PendingSave>();
  private saving = false;
  private blocked?: string;
  private problems: DraftProblem[] = [];
  private confirmingDiscard = false;
  private outcome?: SaveOutcome;
  private names = new ReviewNames(undefined, undefined);
  private targetKey = "";

  constructor(
    private readonly client: ReviewApiClient,
    private readonly host: ReviewWorkbenchHost,
    documentRoot: Pick<Document, "createElement"> = document,
    private readonly pathPreview?: {
      show(entry: ReviewTargetRoute, modelFile: string): void;
      reveal(): void;
    },
  ) {
    const make = <K extends keyof HTMLElementTagNameMap>(tag: K, className: string): HTMLElementTagNameMap[K] => {
      const element = documentRoot.createElement(tag);
      element.className = className;
      return element;
    };
    this.element = make("section", "review-panel");
    this.element.setAttribute("aria-labelledby", "review-panel-heading");
    this.element.hidden = true;
    const header = make("div", "review-panel-header");
    this.heading = make("h2", "review-panel-heading");
    this.heading.id = "review-panel-heading";
    this.heading.tabIndex = -1;
    this.heading.textContent = "Review & Edit";
    this.targetLine = make("p", "review-target");
    header.append(this.heading, this.targetLine);
    this.routeRow = make("div", "review-route");
    const routeLabel = make("label", "review-label");
    routeLabel.htmlFor = "review-route-select";
    routeLabel.textContent = "Threat and route";
    this.routeSelect = make("select", "review-route-select");
    this.routeSelect.id = "review-route-select";
    this.routeRow.append(routeLabel, this.routeSelect);
    this.body = make("div", "review-body");
    this.body.setAttribute("aria-busy", "false");
    this.changes = make("div", "review-changes");
    this.actions = make("div", "review-actions");
    this.saveButton = make("button", "primary-button review-save");
    this.saveButton.type = "button";
    this.saveButton.textContent = "Save New Version";
    this.saveButton.setAttribute("data-review-action", "save");
    this.discardButton = make("button", "review-secondary");
    this.discardButton.type = "button";
    this.discardButton.textContent = "Discard changes";
    this.discardButton.setAttribute("data-review-action", "discard");
    this.actions.append(this.saveButton, this.discardButton);
    this.recovery = make("div", "review-notice");
    this.recovery.hidden = true;
    this.recoveryText = make("p", "review-recovery-status");
    this.recoveryText.setAttribute("role", "status");
    this.recoveryButton = make("button", "review-secondary");
    this.recoveryButton.type = "button";
    this.recoveryButton.setAttribute("data-review-action", "reconcile-save");
    this.recovery.append(this.recoveryText, this.recoveryButton);
    this.status = make("p", "review-status");
    this.status.setAttribute("role", "status");
    this.status.setAttribute("aria-live", "polite");
    this.alert = make("div", "review-alert");
    this.alert.setAttribute("role", "alert");
    this.alert.tabIndex = -1;
    this.element.append(header, this.routeRow, this.recovery, this.body, this.changes, this.actions, this.status, this.alert);

    this.element.addEventListener("change", (event) => this.handleChange(event.target as Element | null));
    this.element.addEventListener("input", (event) => this.handleInput(event.target as Element | null));
    this.element.addEventListener("click", (event) => this.handleClick(event.target as Element | null));
  }

  /** "review" for the Review & Edit view, "view" for Attack Paths. */
  setMode(mode: ReviewMode): void {
    if (this.mode !== mode) this.confirmingDiscard = false;
    this.mode = mode;
    this.render();
    this.ensureContext();
  }

  focus(): void {
    // Under 1500px the form sits below the diagram: scroll no further than the heading
    // needs, so the diagram stays in view above it.
    this.heading.focus({ preventScroll: true });
    this.heading.scrollIntoView?.({ block: "nearest" });
  }

  /** An explicit path choice drives review. A refreshed diagram follows the remembered route. */
  pathChanged(pathId: string | undefined, threatId?: string, modelFile?: string, selected = false): void {
    if (pathId === this.pathId && threatId === this.pathThreatId && modelFile === this.pathModelFile) return;
    this.pathId = pathId;
    this.pathThreatId = threatId;
    this.pathModelFile = modelFile;
    if (this.mode === "view") {
      this.render();
      return;
    }
    const target = this.host.target();
    if (selected && target && !target.loading && modelFile === projectVersionLabel(target.projectId, target.version.id)) {
      const current = this.selectedTarget(target);
      if (!current || !("route" in current) || !this.matchesPath(target, current)) {
        const [match] = this.pathTargets(target);
        if (match) this.selectRoute(keyOf(match));
        else this.host.showPaths();
        return;
      }
    }
    this.renderPathPreview(target);
  }

  /** Another project, version or example is shown. */
  targetChanged(): void {
    const target = this.host.target();
    const key = target ? routeKey(target.projectId, target.version.id) : "";
    this.names = new ReviewNames(target?.report, target?.views.graph);
    if (key !== this.targetKey) {
      this.targetKey = key;
      this.resetContext();
      this.problems = [];
      this.blocked = undefined;
      this.confirmingDiscard = false;
      this.outcome = undefined;
      this.clearAlert();
      this.announce("");
    }
    if (target?.loading) this.resetContext();
    this.render();
    this.ensureContext();
  }

  /** All unsaved changes in the open project. */
  get unsavedCount(): number {
    const target = this.host.target();
    return target ? this.unsavedForProject(target.projectId) : 0;
  }

  unsavedForProject(projectId: string): number {
    let count = 0;
    for (const draft of this.drafts.get(projectId)?.values() ?? []) count += draftChangeCount(draft);
    return count;
  }

  /** Unsaved changes in every project opened since the app started, kept in memory only. */
  get unsavedEverywhere(): number {
    let count = 0;
    for (const project of this.drafts.values()) for (const draft of project.values()) count += draftChangeCount(draft);
    return count;
  }

  get isSaving(): boolean {
    return this.saving;
  }

  handleChange(target: Element | null): void {
    if (!target) return;
    if (target === this.routeSelect) {
      this.selectRoute(this.routeSelect.value);
      return;
    }
    const field = target.getAttribute("data-review-field");
    const id = target.getAttribute("data-target");
    if (!field || !id) return;
    const value = (target as HTMLInputElement).value;
    if (field === "verdict" && !(target as HTMLInputElement).checked) return;
    this.edit(field, id, value, target.getAttribute("data-category"));
  }

  handleInput(target: Element | null): void {
    const field = target?.getAttribute("data-review-field");
    const id = target?.getAttribute("data-target");
    if (!target || !id || (field !== "rationale" && field !== "annotation")) return;
    this.edit(field, id, (target as HTMLTextAreaElement).value, null);
  }

  handleClick(target: Element | null): void {
    const button = target?.closest?.("[data-review-action]");
    const action = button?.getAttribute("data-review-action");
    if (!button || !action) return;
    if (action === "save") void this.save();
    else if (action === "discard") this.discard();
    else if (action === "carry-draft") this.carryDraft();
    else if (action === "load-version") void this.loadVersion(button.getAttribute("data-version"));
    else if (action === "refresh-versions") void this.host.refreshVersions();
    else if (action === "reconcile-save") void this.reconcileSave();
    else if (action === "retry") this.reload();
    else if (action === "review") this.reviewPath();
    else if (action === "start-project") this.host.startProjectFromExample();
    else if (action === "focus-field") {
      const field = button.getAttribute("data-field");
      const element = field ? (this.body as HTMLElement & ParentNode).querySelector?.<HTMLElement>(`#${field}`) : null;
      element?.focus();
    }
  }

  async save(): Promise<void> {
    if (this.saving) return;
    const target = this.host.target();
    const state = this.context;
    if (!target || !target.editable || target.loading || !this.client.hasSession || state.status !== "ready"
      || state.context.model_id !== target.projectId || state.context.revision !== target.version.id) {
      this.announce("Saving works only on the current version, once its review has loaded.");
      return;
    }
    if (this.pendingSaves.has(target.projectId)) {
      this.recoveryButton.focus();
      return;
    }
    if (this.blocked) {
      this.announce(this.blocked);
      return;
    }
    let draft = this.currentDraft(false);
    if (!draft || draft.empty) {
      this.announce("There are no unsaved changes to save.");
      return;
    }
    const context = state.context;
    if (draft.baseRevision !== context.revision) {
      if (draft.creation) {
        this.announce("Review the first-assessment draft against this version before saving.");
        return;
      }
      draft = this.moveDraft(target.projectId, draft, context.revision);
    }
    const plan = planSave(context, draft, REVIEW_MATRIX);
    if (plan.problems.length > 0) {
      this.problems = plan.problems;
      this.renderBody();
      this.showProblems(plan.problems);
      return;
    }
    if (plan.changes === 0) {
      this.announce("Nothing here can be saved: the unsaved changes are for items this version no longer has.");
      return;
    }
    const submitted = snapshot(draft, plan.request);
    this.saving = true;
    this.problems = [];
    this.outcome = undefined;
    this.confirmingDiscard = false;
    this.clearAlert();
    this.announce(`Saving a new version from ${versionLabel(target.version)}…`);
    this.renderBody();
    this.renderActions();
    // The project bar disables the version selector and Close while a save runs.
    this.host.unsavedChanged(this.unsavedCount);
    let views: RevisionViews;
    try {
      views = await this.client.saveModelChanges(plan.request);
    } catch (error) {
      this.saving = false;
      if (!(error instanceof ReviewApiError) || (error.details.dispatched !== false
        && ["network", "malformed", "unexpected"].includes(error.kind))) {
        this.pendingSaves.set(target.projectId, {
          request: plan.request, reviewerId: context.reviewer_id, draft, submitted, status: "pending",
          message: `The app could not confirm whether a new version was saved. ${message(error)} Your draft is kept. Reload version history to check before saving again.`,
        });
        this.renderRecovery();
        this.recoveryButton.focus();
      } else {
        this.saveFailed(error, target);
      }
      this.renderBody();
      this.renderActions();
      this.host.unsavedChanged(this.unsavedCount);
      return;
    }
    this.finishDraft(target.projectId, draft, submitted);
    const routeId = context.route?.id ?? null;
    const before = routeRisk(context.calculated_risk, context.threat.id, routeId);
    const after = routeRisk(views.risk, context.threat.id, routeId);
    const risk = after.map(({ assessment, route }) => {
      const previous = before.find((entry) => entry.assessment.id === assessment.id
        && entry.assessment.damage_scenario === assessment.damage_scenario
        && entry.assessment.for_stakeholder === assessment.for_stakeholder);
      return routeId ? riskValues(route?.derived_risk, previous?.route?.derived_risk)
        : riskValues(assessment.derived_risk, previous?.assessment.derived_risk);
    }).join("; ");
    const selection = routeKey(context.threat.id, routeId);
    this.rememberRoute(views.model_id, views.revision, selection);
    if (views.createdRiskScoreId && plan.request.create_risk_score) {
      this.created = { modelId: views.model_id, revision: views.revision, selection,
        scoreId: views.createdRiskScoreId, input: plan.request.create_risk_score };
    }
    try {
      await this.host.saved(views);
    } catch (error) {
      this.showAlert(html`<p>The new version ${views.revision} was saved, but the app could not show it: ${message(error)}. Reload the version list to see it.</p>
<button type="button" class="review-secondary" data-review-action="refresh-versions">Reload the version list</button>`);
      return;
    } finally {
      this.saving = false;
      this.host.unsavedChanged(this.unsavedCount);
      this.render();
    }
    const shown = this.host.target();
    const name = shown && shown.version.id === views.revision ? versionLabel(shown.version) : `version ${views.revision}`;
    this.outcome = {
      revision: views.revision,
      text: `Saved as ${name}. The report, attack paths, graph and risk now show ${name}. Recalculated risk for this ${routeId ? "route" : "threat"}: ${risk || "not calculated"}.`
        + (plan.stale.length ? " Draft changes for unavailable items were kept." : ""),
    };
    this.render();
    this.announce(this.outcome.text);
  }

  private finishDraft(projectId: string, draft: RouteDraft, submitted: RouteDraft): void {
    clearSaved(draft, submitted);
    const drafts = this.drafts.get(projectId);
    const key = draftKey(draft.threatId, draft.routeId, draft.baseRevision);
    if (draft.empty && drafts?.get(key) === draft) drafts.delete(key);
  }

  private async reconcileSave(): Promise<void> {
    const target = this.host.target();
    if (!target) return;
    const pending = this.pendingSaves.get(target.projectId);
    if (!pending || pending.status === "checking") return;
    if (pending.unconfirmedRevision) {
      await this.loadVersion(pending.unconfirmedRevision);
      return;
    }
    if (pending.status === "different" && target.editable) {
      this.pendingSaves.delete(target.projectId);
      const state = this.context;
      if (!pending.draft.creation && pending.draft.baseRevision !== target.version.id
        && state.status === "ready" && pending.draft.threatId === state.context.threat.id
        && pending.draft.routeId === (state.context.route?.id ?? null)) {
        this.moveDraft(target.projectId, pending.draft, target.version.id);
      }
      this.render();
      this.focus();
      this.announce("Your draft is ready to check against the current version. Use Save New Version when ready.");
      return;
    }
    pending.status = "checking";
    this.renderRecovery();
    const { request } = pending;
    let result: string;
    let confirmedCount = 0;
    try {
      const versions = await this.host.refreshVersions(true);
      if (!versions || versions.project.id !== request.model_id) throw new Error("The current version could not be opened.");
      const latest = currentVersion(versions);
      if (latest.id === request.expected_revision) {
        if (request.create_risk_score) {
          pending.status = "different";
          pending.message = `${versionLabel(latest)} is still current. No saved assessment has appeared in history. Review your draft before deciding to save again.`;
          return;
        }
        result = `${versionLabel(latest)} is still current. Your draft is ready to retry against that same version.`;
      } else {
        // The backend compares revisions at commit. This save could only be the first successor,
        // even if another writer has since made further changes.
        const base = versions.versions.findIndex((version) => version.id === request.expected_revision);
        const successor = base < 0 ? undefined : versions.versions[base + 1];
        if (successor) {
          const scope = { model_id: request.model_id, revision: successor.id, matrix: request.matrix };
          const shown = this.host.target()?.views;
          const [context, views] = await Promise.allSettled([
            request.reviews?.length || request.impacts?.length || request.create_risk_score
              ? this.client.getReviewContext({
                ...scope, threat_id: request.threat_id, route_id: request.route_id,
              }).catch((error: unknown) => {
                // A later change can remove the route altogether.
                if (error instanceof ReviewApiError && (error.kind === "validation" || error.kind === "not_found")) return undefined;
                throw error;
              })
              : undefined,
            request.feasibility?.length
              ? shown?.model_id === scope.model_id && shown.revision === scope.revision
                ? shown
                : this.client.refreshModel(scope)
              : undefined,
          ]);
          const confirmed = confirmedSave(
            pending.submitted, request, successor.id, pending.reviewerId,
            context.status === "fulfilled" ? context.value : undefined,
            views.status === "fulfilled" ? views.value : undefined,
          );
          this.finishDraft(target.projectId, pending.draft, confirmed);
          confirmedCount = draftChangeCount(confirmed);
          if (context.status === "rejected") throw context.reason;
          if (views.status === "rejected") throw views.reason;
        }
        if (confirmedCount !== draftChangeCount(pending.submitted)) {
          pending.status = "different";
          if (request.create_risk_score && successor) {
            pending.unconfirmedRevision = successor.id;
            pending.message = `The app could not confirm your assessment save from ${versionLabel(successor)}. Inspect that version. Your draft is kept until you discard it.`;
            return;
          }
          pending.message = confirmedCount > 0
            ? `Version history contains some submitted changes. The remaining edits could not be confirmed and are kept. ${versionLabel(latest)} is current. Check the remaining draft against the recorded values before deciding to save again.`
            : `The app could not match the attempted save to version history. ${versionLabel(latest)} is current. Your draft is kept. Check it against the recorded values before deciding to save again.`;
          return;
        }
        result = `Version history contains your submitted changes. ${versionLabel(latest)} is current.`;
      }
      this.pendingSaves.delete(target.projectId);
    } catch (error) {
      pending.status = "pending";
      const kept = confirmedCount > 0
        ? "Version history confirms some submitted changes. The remaining edits are still uncertain and are kept."
        : "The save outcome is still uncertain. Your draft is kept.";
      pending.message = `${kept} ${message(error)} Reload version history to check again.`;
      return;
    } finally {
      if (this.host.target()?.projectId === target.projectId) {
        const hadFocus = this.recoveryButton.ownerDocument.activeElement === this.recoveryButton;
        this.host.unsavedChanged(this.unsavedCount);
        this.render();
        if (hadFocus && this.recovery.hidden) this.focus();
      }
    }
    if (this.host.target()?.projectId === target.projectId) this.announce(result);
  }

  private saveFailed(error: ReviewApiError, target: ReviewTarget): void {
    const kept = "Your changes are kept.";
    switch (error.kind) {
      case "conflict": {
        const newer = error.details.currentRevision;
        const name = newer ? revisionName(target.versions, newer) : "a newer version";
        this.showAlert(html`<p>${name} was saved after ${versionLabel(target.version)}, the version you are editing, so nothing was saved and no version was overwritten. ${kept} Load the newer version, check your changes against it, then save again.</p>
${newer ? html`<button type="button" class="review-secondary" data-review-action="load-version" data-version="${newer}">Load ${name}</button>`
    : html`<button type="button" class="review-secondary" data-review-action="refresh-versions">Reload the version list</button>`}`);
        return;
      }
      case "validation": {
        const fields = error.details.fields ?? [];
        this.showAlert(html`<p>The engine refused the save: ${error.message} ${kept}</p>${fields.length ? html`<ul>${fields.map((item) => html`<li>${fieldName(item.field)}: ${item.message}</li>`)}</ul>` : ""}`);
        this.alert.focus();
        return;
      }
      case "permission":
        this.blocked = `This session cannot make this change: ${error.message}`;
        this.showAlert(html`<p>${this.blocked} Nothing was saved. ${kept} The app does not retry as another reviewer.</p>
<button type="button" class="review-secondary" data-review-action="retry">Reload the review and its permissions</button>`);
        return;
      case "not_found":
        this.showAlert(html`<p>This project version is no longer available: ${error.message} ${kept}</p>
<button type="button" class="review-secondary" data-review-action="refresh-versions">Reload the version list</button>`);
        return;
      case "unavailable":
        this.blocked = `Saving is not available: ${error.message}`;
        this.showAlert(html`<p>${this.blocked} ${kept}</p>
<button type="button" class="review-secondary" data-review-action="retry">Reload the review</button>`);
        return;
      case "network":
      case "malformed":
      case "unexpected":
        this.showAlert(html`<p>The save could not be sent. ${error.message} ${kept}</p>`);
        return;
      case "save_failure":
        this.showAlert(html`<p>${error.message} Nothing was saved. ${kept} Try Save New Version again.</p>`);
        return;
    }
  }

  private async loadVersion(versionId: string | null): Promise<void> {
    if (!versionId || this.saving) return;
    this.clearAlert();
    this.announce(`Loading ${revisionName(this.host.target()?.versions, versionId)}…`);
    const loaded = await this.host.loadVersion(versionId);
    if (loaded) this.announce(`${revisionName(this.host.target()?.versions, versionId)} is shown. Your unsaved changes are kept; check them before saving.`);
  }

  private discard(): void {
    const draft = this.discardDraft();
    if (!draft || draft.empty || this.saving || this.discardBlocked(draft)) return;
    if (!this.confirmingDiscard) {
      this.confirmingDiscard = true;
      this.discardButton.textContent = "Confirm discard";
      this.announce(`Press Confirm discard to discard ${draftChangeCount(draft)} unsaved ${draftChangeCount(draft) === 1 ? "change" : "changes"} on this route.`);
      return;
    }
    const target = this.host.target();
    if (target) {
      if (this.pendingDraft(draft)) this.pendingSaves.delete(target.projectId);
      this.drafts.get(target.projectId)?.delete(draftKey(draft.threatId, draft.routeId, draft.baseRevision));
    }
    this.confirmingDiscard = false;
    this.problems = [];
    this.clearAlert();
    this.host.unsavedChanged(this.unsavedCount);
    this.render();
    this.announce("Unsaved changes on this route were discarded.");
  }

  private reload(): void {
    this.blocked = undefined;
    this.context = { status: "idle" };
    this.clearAlert();
    this.render();
    this.ensureContext();
  }

  /** Select a route from an exact revision, such as a handoff after showing a saved version. */
  selectTarget(selection: Omit<ContextRequest, "matrix">): boolean {
    const target = this.host.target();
    return Boolean(target && target.projectId === selection.model_id && target.version.id === selection.revision
      && this.selectRoute(routeKey(selection.threat_id, selection.route_id)));
  }

  private selectRoute(key: string): boolean {
    const target = this.host.target();
    if (this.saving || !target || target.loading || !reviewSelections(target).some((route) => keyOf(route) === key)) return false;
    const selected = this.selectedTarget(target);
    if (!selected || key !== keyOf(selected)) {
      this.resetContext();
      this.problems = [];
      this.blocked = undefined;
      this.confirmingDiscard = false;
      this.outcome = undefined;
      this.clearAlert();
      this.announce("");
    }
    this.rememberRoute(target.projectId, target.version.id, key);
    this.render();
    this.ensureContext();
    return true;
  }

  private rememberRoute(modelId: string, revision: string, key: string): void {
    this.routeChoices.set(routeKey(modelId, revision), key);
    this.projectRouteChoices.set(modelId, key);
  }

  private selectedTarget(target: ReviewTarget | undefined): ReviewSelection | undefined {
    if (!target) return undefined;
    const routes = reviewSelections(target);
    const exact = this.routeChoices.get(routeKey(target.projectId, target.version.id));
    const remembered = this.projectRouteChoices.get(target.projectId);
    return routes.find((route) => keyOf(route) === exact)
      ?? routes.find((route) => keyOf(route) === remembered)
      ?? routes[0];
  }

  private pathTargets(target: ReviewTarget | undefined): ReviewTargetRoute[] {
    if (!target) return [];
    return target.views.reviewTargets.routes.filter((route) => this.matchesPath(target, route));
  }

  private matchesPath(target: ReviewTarget, entry: ReviewTargetRoute): boolean {
    return !target.loading && entry.effective && this.pathId !== undefined && entry.threat_id === this.pathThreatId
      && this.pathModelFile === projectVersionLabel(target.projectId, target.version.id)
      && (entry.route.authored_path === this.pathId || entry.route.rating_paths.includes(this.pathId));
  }

  private reviewPath(): void {
    const target = this.host.target();
    const [match] = this.pathTargets(target);
    if (!target || target.loading || !match || this.saving) return;
    this.selectRoute(keyOf(match));
    this.host.showReview();
  }

  private resetContext(): void {
    this.contextRequests.cancel();
    this.context = { status: "idle" };
  }

  private edit(field: string, id: string, value: string, category: string | null): void {
    const state = this.context;
    const target = this.host.target();
    if (state.status !== "ready" || this.saving || !target?.editable || target.loading) return;
    const context = state.context;
    const existing = this.currentDraft(false);
    if (this.pendingDraft(existing) || this.staleCreation(existing, context.revision)) return;
    const draft = this.currentDraft(true);
    if (!draft) return;
    const unsavedBefore = draftChangeCount(draft);
    if (field === "verdict" || field === "rationale" || field === "annotation") setReviewField(context, draft, id, field, value);
    else if (field === "feasibility") {
      if (value !== "" && !(FEASIBILITY_VALUES as readonly string[]).includes(value)) return;
      setFeasibility(context, draft, id, (value || null) as FeasibilityValue | null);
    } else if (field === "impact") {
      if (!category || !(IMPACT_CATEGORIES as readonly string[]).includes(category)) return;
      if (value !== "" && !(SEVERITY_VALUES as readonly string[]).includes(value)) return;
      setImpact(context, draft, id, category as ImpactCategory, (value || null) as SeverityValue | null);
    } else if (field === "damage" || field === "stakeholder" || field === "initial-impact") {
      if (context.threat.id !== id) return;
      editCreation(context, draft, field, value, category);
    } else return;
    if (draft.empty) this.drafts.get(target.projectId)?.delete(draftKey(draft.threatId, draft.routeId, draft.baseRevision));
    // A fixed field loses its error at once; the rest stay until the next save.
    const kind = field as DraftProblem["field"];
    const before = this.problems.length;
    this.problems = this.problems.filter((problem) => !(problem.target === id && problem.field === kind));
    if (this.problems.length !== before) this.clearFieldError(id, kind);
    this.confirmingDiscard = false;
    this.outcome = undefined;
    this.renderChanges();
    this.renderActions();
    // Route labels say which routes have unsaved changes; redraw them only when that flips.
    if ((unsavedBefore === 0) !== draft.empty) this.renderRouteOptions(target);
    this.host.unsavedChanged(this.unsavedCount);
  }

  private clearFieldError(targetId: string, field: string): void {
    const state = this.context;
    if (state.status !== "ready") return;
    const index = field === "feasibility"
      ? state.context.route?.rating_paths.indexOf(targetId) ?? -1
      : state.context.assertions.findIndex((assertion) => assertion.id === targetId);
    const creation = creationFieldId(field);
    if (index < 0 && !creation) return;
    const id = creation ?? (field === "feasibility" ? `review-p${index}-feasibility` : `review-a${index}-${field}`);
    const root = this.body as HTMLElement & ParentNode;
    root.querySelector?.<HTMLElement>(`#${id}-error`)?.setAttribute("hidden", "");
    root.querySelector?.<HTMLElement>(`#${id}`)?.removeAttribute("aria-invalid");
    if (this.problems.length === 0) this.clearAlert();
  }

  private moveDraft(projectId: string, draft: RouteDraft, revision: string): RouteDraft {
    const project = this.drafts.get(projectId);
    const next = new RouteDraft(draft.threatId, draft.routeId, revision);
    for (const [id, review] of draft.reviews) next.reviews.set(id, review);
    for (const [id, rating] of draft.feasibility) next.feasibility.set(id, rating);
    for (const [id, impact] of draft.impacts) next.impacts.set(id, impact);
    next.creation = draft.creation;
    if (project) {
      project.delete(draftKey(draft.threatId, draft.routeId, draft.baseRevision));
      project.set(draftKey(next.threatId, next.routeId, next.baseRevision), next);
    }
    return next;
  }

  private staleCreation(draft: RouteDraft | undefined, revision: string): boolean {
    return Boolean(draft?.creation && draft.baseRevision !== revision);
  }

  private carryDraft(): void {
    const target = this.host.target();
    const state = this.context;
    const draft = this.currentDraft(false);
    if (!target?.editable || !this.client.hasSession || state.status !== "ready" || !draft?.creation
      || this.pendingDraft(draft) || !state.context.permitted_actions.create_risk_score
      || draft.baseRevision === state.context.revision) return;
    this.moveDraft(target.projectId, draft, state.context.revision);
    this.render();
    this.focus();
  }

  private currentDraft(create: boolean): RouteDraft | undefined {
    const target = this.host.target();
    const state = this.context;
    if (!target || state.status !== "ready") return undefined;
    const { threat, route, revision } = state.context;
    const routeId = route?.id ?? null;
    const draft = this.draftFor(threat.id, routeId);
    if (!create || draft?.baseRevision === revision) return draft;
    if (draft) return this.moveDraft(target.projectId, draft, revision);
    const project = this.drafts.get(target.projectId) ?? new Map<string, RouteDraft>();
    const next = new RouteDraft(threat.id, routeId, revision);
    project.set(draftKey(threat.id, routeId, revision), next);
    this.drafts.set(target.projectId, project);
    return next;
  }

  private draftFor(threatId: string, routeId: string | null): RouteDraft | undefined {
    const target = this.host.target();
    const project = target && this.drafts.get(target.projectId);
    if (!target || !project) return undefined;
    return project.get(draftKey(threatId, routeId, target.version.id))
      ?? [...project.values()].reverse().find((draft) => draft.threatId === threatId && draft.routeId === routeId);
  }

  private ensureContext(): void {
    const target = this.host.target();
    const route = this.selectedTarget(target);
    if (this.mode !== "review" || !target || target.loading || !route || !this.client.hasSession) {
      this.resetContext();
      return;
    }
    const selection = keyOf(route);
    const key = routeKey(routeKey(target.projectId, target.version.id), selection);
    if ((this.context.status === "ready" || this.context.status === "loading") && this.context.key === key) return;
    const request = this.contextRequests.begin();
    this.context = { status: "loading", key };
    this.renderBody();
    this.renderActions();
    void this.client.getReviewContext({
      model_id: target.projectId,
      revision: target.version.id,
      matrix: REVIEW_MATRIX,
      threat_id: route.threat_id,
      route_id: selectedRouteId(route),
    }, request.signal).then((context) => {
      checkReviewTargetContext(context, route);
      const receipt = this.created;
      if (receipt?.modelId === context.model_id && receipt.revision === context.revision && receipt.selection === selection) {
        const score = context.risk_scores.find(({ id }) => id === receipt.scoreId);
        if (!score || !matchesCreatedScore(score, context.threat.id, receipt.input)) {
          throw malformed("the saved first assessment is missing from this review context");
        }
        this.created = undefined;
      }
      return context;
    }).then((context) => {
      if (!this.contextRequests.isCurrent(request)) return;
      this.contextRequests.complete(request);
      this.context = { status: "ready", key, context };
      this.render();
    }, (error: unknown) => {
      if (isAbort(error) || !this.contextRequests.isCurrent(request)) return;
      this.contextRequests.complete(request);
      this.context = { status: "failed", key, error };
      this.render();
    });
  }

  private render(): void {
    const target = this.host.target();
    const example = this.host.example();
    this.renderRecovery();
    this.renderPathPreview(target);
    if (!target) {
      const show = Boolean(example) && this.host.projectsAvailable();
      this.element.hidden = !show;
      this.element.classList.remove("is-reviewing");
      this.routeRow.hidden = true;
      this.actions.hidden = true;
      this.changes.replaceChildren();
      this.targetLine.textContent = "";
      this.body.innerHTML = show ? html`<p>This example is read-only. Start a project from it to review its attack paths, rate them and save versions; the example itself is never changed.</p>
<button type="button" class="review-secondary" data-review-action="start-project">Start a project from this example</button>`.value : "";
      return;
    }
    this.element.hidden = false;
    this.element.classList.toggle("is-reviewing", this.mode === "review");
    const editable = target.editable;
    this.targetLine.textContent = `${target.projectName} · ${versionLabel(target.version)}${target.kind === "file" ? " (read-only)" : target.version.current ? " (Current)" : " (older version, read-only)"}`;
    if (this.mode === "view") {
      this.routeRow.hidden = true;
      this.actions.hidden = true;
      this.changes.replaceChildren();
      const matches = this.pathTargets(target);
      const unsaved = matches.reduce((total, route) => total + draftChangeCount(this.draftFor(route.threat_id, route.route.id)), 0);
      this.body.innerHTML = editable && this.client.hasSession && matches.length
        ? html`<p>Review this path's proposals and ratings in Review &amp; Edit.${unsaved ? html` This path has ${unsaved} unsaved ${unsaved === 1 ? "change" : "changes"}.` : ""}</p>
<button type="button" class="review-secondary" data-review-action="review">Review this path</button>`.value
        : html`<p>${!editable ? readOnlyReason(target) : this.client.hasSession
          ? "Open Review & Edit to browse this version’s review targets."
          : "Reviewing needs a verified review session, which this app does not have."}</p>`.value;
      return;
    }
    this.routeRow.hidden = reviewSelections(target).length === 0;
    const unconfirmed = this.unconfirmedDraft();
    this.saveButton.hidden = !editable || this.routeRow.hidden;
    this.actions.hidden = this.saveButton.hidden && !unconfirmed;
    this.renderRouteOptions(target);
    this.renderBody();
    this.renderChanges();
    this.renderActions();
  }

  private renderPathPreview(target: ReviewTarget | undefined): void {
    const reviewTarget = this.selectedTarget(target);
    const route = reviewTarget && "route" in reviewTarget ? reviewTarget : undefined;
    if (this.mode === "review" && target && !target.loading && route?.effective && !this.matchesPath(target, route)) {
      this.pathPreview?.show(route, projectVersionLabel(target.projectId, target.version.id));
    }
    const wasHidden = this.element.classList.contains("review-without-path");
    const hide = this.mode === "review" && target !== undefined
      && (!route || !this.matchesPath(target, route));
    this.element.classList.toggle("review-without-path", hide);
    if (wasHidden && !hide) this.pathPreview?.reveal();
  }

  private renderRouteOptions(target: ReviewTarget): void {
    const selected = this.selectedTarget(target);
    this.routeSelect.innerHTML = html`${reviewSelections(target).map((entry) => {
      const unsaved = draftChangeCount(this.draftFor(entry.threat_id, selectedRouteId(entry)));
      const steps = "route" in entry ? entry.route.steps.map((step) => this.names.of(step)).join(" → ") : "Scenario impact only";
      const label = `${this.names.of(entry.threat_id)} · ${steps}`;
      return html`<option value="${keyOf(entry)}"${entry === selected ? html` selected` : ""}>${label}${"route" in entry && !entry.effective ? " (outside effective paths)" : ""}${unsaved ? " (unsaved changes)" : ""}</option>`;
    })}`.value;
    this.routeSelect.value = selected ? keyOf(selected) : "";
  }

  private renderBody(): void {
    const target = this.host.target();
    this.body.setAttribute("aria-busy", String(Boolean(target?.loading) || this.context.status === "loading"));
    if (!target) return;
    if (target.loading) {
      this.body.innerHTML = '<p class="review-loading">Loading the selected version…</p>';
      return;
    }
    const current = currentOf(target.versions);
    const notice = target.editable ? "" : target.kind === "file"
      ? html`<div class="review-notice"><p>${readOnlyReason(target)}</p></div>`
      : html`<div class="review-notice"><p>${readOnlyReason(target)}</p>
${current ? html`<button type="button" class="review-secondary" data-review-action="load-version" data-version="${current.id}">View the current version</button>` : ""}</div>`;
    if (!this.client.hasSession) {
      this.body.innerHTML = html`${notice}<p>Reviewing needs a verified review session from the desktop app, which it does not have, so this version is read-only.</p>`.value;
      return;
    }
    if (reviewSelections(target).length === 0) {
      this.body.innerHTML = html`${notice}<p>This version has no review targets. Review targets appear when the model contains a threat or a reviewable attack route.</p>`.value;
      return;
    }
    const state = this.context;
    if (state.status === "idle" || state.status === "loading") {
      this.body.innerHTML = html`${notice}<p class="review-loading">Loading the review for this selection…</p>`.value;
      return;
    }
    if (state.status === "failed") {
      this.body.innerHTML = html`${notice}${contextFailure(state.error)}`.value;
      return;
    }
    const context = state.context;
    const draft = this.draftFor(context.threat.id, context.route?.id ?? null);
    const staleCreation = this.staleCreation(draft, context.revision);
    const allowed = Object.entries(context.permitted_actions).some(([name, value]) => name !== "accept_proposal" && value);
    const stale = draft && draft.baseRevision !== context.revision
      ? html`<p class="review-flag">These unsaved changes were made on ${revisionName(target.versions, draft.baseRevision)}. This is ${versionLabel(target.version)}: check them against it before saving.</p>
${staleCreation && target.editable && !this.pendingDraft(draft)
  ? context.permitted_actions.create_risk_score
    ? html`<p>Use the draft on this version to continue editing it.</p><button type="button" class="review-secondary" data-review-action="carry-draft">Use draft on this version</button>`
    : html`<p>The first-assessment draft cannot be used on this version. Review its values below, then discard it to edit this version's review or existing assessments.</p>`
  : ""}` : "";
    const readOnly = target.editable && !allowed
      ? html`<p class="review-notice">This session can read this version but cannot review or rate it.</p>` : "";
    const outcome = this.outcome ? html`<p class="review-saved">${this.outcome.text}</p>` : "";
    this.body.innerHTML = html`${notice}${readOnly}${stale}${outcome}`.value + renderReviewContext({
      context,
      draft,
      names: this.names,
      versions: target.versions,
      editable: target.editable && !staleCreation,
      saving: this.saving || this.pendingDraft(draft),
      problems: this.problems,
    });
  }

  private renderChanges(): void {
    const state = this.context;
    if (state.status !== "ready" || this.mode !== "review") {
      this.changes.innerHTML = "";
      return;
    }
    const draft = this.draftFor(state.context.threat.id, state.context.route?.id ?? null);
    const selection = state.context.route ? "this route" : "this threat";
    const lines = changeLines(state.context, draft, this.names);
    const others = this.unsavedCount - draftChangeCount(draft);
    this.changes.innerHTML = html`${lines.length ? html`<p class="review-changes-count"><strong>${lines.length} unsaved ${lines.length === 1 ? "change" : "changes"}</strong> on ${selection}</p><ul>${lines.map((line) => html`<li>${line}</li>`)}</ul>` : html`<p class="review-changes-count">No unsaved changes on ${selection}.</p>`}
${others > 0 ? html`<p class="review-help">${others} more unsaved ${others === 1 ? "change is" : "changes are"} kept on other routes of this project.</p>` : ""}`.value;
  }

  private renderActions(): void {
    const draft = this.currentDraft(false);
    const context = this.context.status === "ready" ? this.context.context : undefined;
    const target = this.host.target();
    const canSave = this.client.hasSession && target !== undefined && target.editable && context && !this.saving && !this.blocked
      && !this.pendingSaves.has(target.projectId) && Boolean(draft && !draft.empty)
      && (!draft?.creation || (draft.baseRevision === context.revision
        && planSave(context, draft, REVIEW_MATRIX).problems.length === 0));
    this.saveButton.setAttribute("aria-disabled", String(!canSave));
    this.saveButton.textContent = this.saving ? "Saving…" : "Save New Version";
    this.saveButton.setAttribute("aria-busy", String(this.saving));
    const discard = this.discardDraft();
    this.discardButton.hidden = !discard || discard.empty;
    this.discardButton.disabled = this.saving || this.discardBlocked(discard);
    if (!this.confirmingDiscard) {
      this.discardButton.textContent = this.unconfirmedDraft() ? "Discard unresolved assessment draft" : "Discard changes";
    }
    this.routeSelect.disabled = this.saving || !target || target.loading || reviewSelections(target).length < 2;
  }

  private pendingDraft(draft: RouteDraft | undefined): boolean {
    const target = this.host.target();
    return Boolean(target && draft && this.pendingSaves.get(target.projectId)?.draft === draft);
  }

  private unconfirmedDraft(): RouteDraft | undefined {
    const target = this.host.target();
    const pending = target && this.pendingSaves.get(target.projectId);
    return pending?.unconfirmedRevision ? pending.draft : undefined;
  }

  private discardDraft(): RouteDraft | undefined {
    return this.unconfirmedDraft() ?? this.currentDraft(false);
  }

  private discardBlocked(draft: RouteDraft | undefined): boolean {
    const target = this.host.target();
    return Boolean(target && this.pendingDraft(draft) && !this.pendingSaves.get(target.projectId)?.unconfirmedRevision);
  }

  private renderRecovery(): void {
    const target = this.host.target();
    const pending = target && this.pendingSaves.get(target.projectId);
    this.recovery.hidden = this.mode !== "review" || !pending;
    if (!pending) return;
    this.recoveryText.textContent = pending.status === "checking" ? "Checking version history for the attempted save…" : pending.message;
    this.recoveryButton.textContent = pending.unconfirmedRevision
      ? `View ${revisionName(target.versions, pending.unconfirmedRevision)}`
      : pending.status === "different" && target.editable ? "Review draft on current version" : "Reload version history";
    this.recoveryButton.setAttribute("aria-disabled", String(pending.status === "checking"));
  }

  private showProblems(problems: readonly DraftProblem[]): void {
    const state = this.context;
    if (state.status !== "ready") return;
    const context = state.context;
    const fieldId = (problem: DraftProblem) => {
      const creation = creationFieldId(problem.field);
      if (creation) return creation;
      if (problem.field === "feasibility") return `review-p${context.route?.rating_paths.indexOf(problem.target) ?? -1}-feasibility`;
      if (problem.field === "impact") return `review-s${context.risk_scores.findIndex((score) => score.id === problem.target)}-safety`;
      const index = context.assertions.findIndex((assertion) => assertion.id === problem.target);
      return problem.field === "verdict" ? `review-a${index}-verdict-accepted` : `review-a${index}-${problem.field}`;
    };
    this.showAlert(html`<p>Fix ${problems.length === 1 ? "this problem" : `these ${problems.length} problems`} before saving. Nothing was sent, and your changes are kept.</p>
<ul>${problems.map((problem) => html`<li><button type="button" class="review-link" data-review-action="focus-field" data-field="${fieldId(problem)}">${problem.message}</button></li>`)}</ul>`);
    this.alert.focus();
  }

  private showAlert(markup: { value: string }): void {
    this.alert.innerHTML = markup.value;
    this.alert.hidden = false;
    this.status.textContent = "";
  }

  private clearAlert(): void {
    this.alert.innerHTML = "";
    this.alert.hidden = true;
  }

  private announce(text: string): void {
    this.status.textContent = text;
  }
}

function keyOf(target: ReviewSelection): string {
  return routeKey(target.threat_id, selectedRouteId(target));
}

function draftKey(threatId: string, routeId: string | null, revision: string): string {
  return JSON.stringify([threatId, routeId, revision]);
}

function reviewSelections(target: ReviewTarget): ReviewSelection[] {
  const { routes, threats } = target.views.reviewTargets;
  const routed = new Set(routes.map(({ threat_id }) => threat_id));
  return [...routes, ...threats.filter(({ threat_id }) => !routed.has(threat_id))];
}

function creationFieldId(field: string): string | undefined {
  if (field === "damage" || field === "stakeholder") return `review-create-${field}`;
  if (field === "initial-impact") return "review-create-safety";
  return undefined;
}

function readOnlyReason(target: ReviewTarget): string {
  if (target.loading) return "Loading the selected version…";
  if (target.kind === "project" && target.version.current) return "This project is read-only.";
  return target.kind === "file"
    ? "This threat model file is open read-only. Start a project from it to review it and save versions; the file itself is never changed."
    : `You are viewing ${versionLabel(target.version)}, an older version. Reviewing and saving work only on the current version, so this view is read-only.`;
}

function currentOf(versions: ProjectVersions): ProjectVersion | undefined {
  return versions.versions.find((version) => version.current);
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function fieldName(field: string): string {
  const names: Readonly<Record<string, string>> = {
    rationale: "Rationale", annotation: "Annotation", verdict: "Decision", assertion_id: "Proposal",
    review_id: "Your review", attack_path_id: "Attack path", rating: "Feasibility", risk_score_id: "Risk assessment",
    values: "Impact", damage_scenario_id: "Damage scenario", stakeholder_id: "Stakeholder", model: "Model", request: "Request", threat_id: "Threat", route_id: "Route",
  };
  if (field.startsWith("values.")) return `${names.values} (${field.slice(7)})`;
  return names[field] ?? field;
}

function contextFailure(error: unknown) {
  if (!(error instanceof ReviewApiError)) {
    return html`<p class="review-flag">The review could not be loaded: ${message(error)}.</p><button type="button" class="review-secondary" data-review-action="retry">Try again</button>`;
  }
  switch (error.kind) {
    case "unavailable":
      return html`<p>Reviewing is not available: ${error.message} This version stays read-only.</p>`;
    case "permission":
      return html`<p>This session cannot open reviews for this project: ${error.message} This version stays read-only.</p>`;
    case "not_found":
      return html`<p class="review-flag">This version or route is no longer available: ${error.message}</p><button type="button" class="review-secondary" data-review-action="refresh-versions">Reload the version list</button>`;
    case "validation":
      return html`<p class="review-flag">The engine cannot review this route: ${error.message}</p>`;
    default:
      return html`<p class="review-flag">The review could not be loaded: ${error.message}</p><button type="button" class="review-secondary" data-review-action="retry">Try again</button>`;
  }
}
