import { type AiProposalController, type ProposalState } from "./ai-controller";
import { DEFAULT_AI_MODEL, type AiUnavailableReason } from "./ai-contract";
import { FORGET_PROPOSAL_WARNING } from "./ai-persistence";
import { renderAiOverview, renderAiPreview } from "./ai-preview";
import { html } from "./safe-html";

const readiness: Record<AiUnavailableReason, string> = {
  not_enabled: "AI proposals are disabled in this engine.",
  ollama_not_running: "Ollama is not running on this Mac.",
  model_missing: "The required Ollama model is missing.",
  model_not_local: "The configured Ollama model must run on this Mac.",
  model_unverified: "Ollama gives the model no verified digest, so its drafts could not be traced.",
};

const PRODUCTION_GENERATION = "Local generation is unavailable in this build. It requires engine support for generating proposals from a saved project version.";
const PRODUCTION_SAVE = "Saving proposals requires engine support for authenticated project versions.";

export class AiProposalPanel {
  readonly entry: HTMLElement;
  readonly element: HTMLElement;
  private readonly trigger: HTMLButtonElement;
  private readonly triggerLabel: HTMLElement;
  private readonly reason: HTMLElement;
  private readonly heading: HTMLElement;
  private readonly source: HTMLElement;
  private readonly overview: HTMLElement;
  private readonly content: HTMLElement;
  private readonly actions: HTMLElement;
  private readonly status: HTMLElement;
  private readonly close: HTMLButtonElement;
  private lastOverview = "";
  private lastContent = "";
  private lastActions = "";
  private copyCommand?: string;
  private confirmingForget?: string;
  private state?: ProposalState;

  constructor(
    private readonly doc: Document,
    private readonly controller: AiProposalController,
  ) {
    this.entry = doc.createElement("div");
    this.entry.className = "ai-entry";
    this.entry.hidden = true;
    this.trigger = doc.createElement("button");
    this.trigger.type = "button";
    this.trigger.className = "primary-button";
    this.trigger.innerHTML = html`<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5"
      stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
      <path d="M9 2.5 10.8 8.2 16.5 10 10.8 11.8 9 17.5 7.2 11.8 1.5 10 7.2 8.2 9 2.5Z"/>
      <path d="M16 2.5v4m-2-2h4"/>
    </svg><span>Suggest Attack Paths</span>`.value;
    this.triggerLabel = this.trigger.querySelector<HTMLElement>("span")!;
    this.trigger.setAttribute("aria-expanded", "false");
    this.trigger.setAttribute("aria-controls", "ai-proposal-panel");
    this.trigger.addEventListener("click", () => {
      if (controller.state.open) controller.dismiss();
      else controller.openPanel();
    });
    this.reason = doc.createElement("span");
    this.reason.id = "ai-entry-reason";
    this.reason.className = "ai-muted";
    this.trigger.setAttribute("aria-describedby", this.reason.id);
    this.entry.append(this.trigger, this.reason);

    this.element = doc.createElement("section");
    this.element.id = "ai-proposal-panel";
    this.element.className = "ai-panel";
    this.element.hidden = true;
    this.element.setAttribute("aria-labelledby", "ai-proposal-heading");
    this.element.setAttribute("aria-describedby", "ai-proposal-source");
    this.element.innerHTML = html`<header>
      <div>
        <h2 id="ai-proposal-heading" tabindex="-1">Suggest Attack Paths</h2>
        <p id="ai-proposal-source" class="ai-muted"></p>
      </div>
      <button type="button" class="review-secondary ai-close" data-ai-action="close" aria-label="Close proposal panel">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"
          stroke-linecap="round" aria-hidden="true" focusable="false"><path d="m4 4 8 8m0-8-8 8"/></svg>
      </button>
      <div class="ai-overview"></div>
    </header>
    <div class="ai-panel-scroll">
      <p class="ai-status" role="status" aria-live="polite"></p>
      <div class="ai-panel-content"></div>
    </div>
    <footer class="ai-panel-actions"></footer>`.value;
    this.heading = this.element.querySelector<HTMLElement>("h2")!;
    this.source = this.element.querySelector<HTMLElement>("#ai-proposal-source")!;
    this.overview = this.element.querySelector<HTMLElement>(".ai-overview")!;
    this.content = this.element.querySelector<HTMLElement>(".ai-panel-content")!;
    this.actions = this.element.querySelector<HTMLElement>(".ai-panel-actions")!;
    this.status = this.element.querySelector<HTMLElement>(".ai-status")!;
    this.close = this.element.querySelector<HTMLButtonElement>("[data-ai-action=close]")!;
    this.element.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        if (this.confirmingForget) {
          this.confirmingForget = undefined;
          this.render(controller.state);
        } else controller.dismiss();
      }
    });
    this.element.addEventListener("click", (event) => {
      const action = (event.target as Element).closest("[data-ai-action]")?.getAttribute("data-ai-action");
      if (action === "close") controller.dismiss();
      else if (action === "recheck") void controller.recheck();
      else if (action === "generate") void controller.generate();
      else if (action === "stop") controller.cancelGeneration();
      else if (action === "save") void controller.save();
      else if (action === "lookup") void controller.checkSave();
      else if (action === "forget" || action === "cancel-forget") {
        this.confirmingForget = action === "forget" ? controller.state.uncertain : undefined;
        this.render(controller.state);
      } else if (action === "confirm-forget") {
        const pending = controller.state.pendingSaves.find(({ pending }) => pending.operationId === this.confirmingForget);
        this.confirmingForget = undefined;
        if (pending) void controller.forgetPending(pending.pending);
      }
      else if (action === "refresh") void controller.openSaved();
      else if (action === "reload") void controller.reloadCurrent();
      else if (action === "copy") void this.copy();
    });
  }

  render(state: ProposalState): void {
    const { target, open, availability, working, draft, contextFull } = state;
    const mock = import.meta.env.DEV && state.mock;
    this.state = state;
    if (!open || this.confirmingForget !== state.uncertain) this.confirmingForget = undefined;
    this.entry.hidden = !target;
    const recovering = Boolean(state.uncertain || state.saved);
    this.triggerLabel.textContent = recovering ? "Check Proposal Save" : draft ? "View Proposal Draft" : "Suggest Attack Paths";
    this.trigger.setAttribute("aria-expanded", String(open));
    this.trigger.setAttribute("aria-disabled", String(!!target?.blocked && !draft && !recovering));
    this.reason.textContent = target?.blocked ?? "";
    if (!open || !target) {
      if (!this.element.hidden) {
        this.element.hidden = true;
        if (!this.entry.hidden && this.trigger.getClientRects().length) this.trigger.focus();
      }
      return;
    }

    const versionLabel = state.recoveryRevision ? `Version ${Number(state.recoveryRevision.slice(1))}` : target.versionLabel;
    this.source.innerHTML = html`<strong>${target.projectName}</strong> <span>· ${versionLabel}</span>`.value;
    this.close.disabled = this.controller.isSaving || working === "versions";
    const checked = availability.status === "checked" ? availability.answer : undefined;
    const error = availability.status === "failed" ? availability.error : undefined;
    const setup = draft ? [] : checked?.setup ?? error?.setup ?? [];
    this.copyCommand = setup.map((line) => line.match(/^In Terminal, run: (ollama pull [a-zA-Z0-9_][a-zA-Z0-9_.:/-]*)$/)?.[1])
      .find((command) => command !== undefined);
    const instructions = html`<ul class="ai-setup">${setup.map((line) => line === `In Terminal, run: ${this.copyCommand}`
      ? html`<li>In Terminal, run <code>${this.copyCommand}</code>
        <button type="button" class="review-secondary" data-ai-action="copy">Copy command</button></li>`
      : html`<li>${line}</li>`)}</ul>`;
    const overview = draft ? renderAiOverview(draft).value : "";
    const previewArrived = !!overview && !this.lastOverview;
    if (this.lastOverview !== overview) {
      this.overview.innerHTML = overview;
      this.lastOverview = overview;
    }
    const body = html`
      ${mock ? html`<p class="ai-mock">Development mock · Sample inference and in-memory project versions</p>` : ""}
      ${target.blocked ? html`<p class="review-notice">${target.blocked}</p>`
        : draft && target.saveBlocked ? html`<p class="review-notice">${target.saveBlocked}</p>` : ""}
      ${draft ? renderAiPreview(draft)
        : recovering ? "" : !state.generationAvailable ? html`<p>${PRODUCTION_GENERATION}</p>`
        : checked?.ready && !contextFull ? html`<div class="ai-readiness">
          <span>Model <strong>${checked.model ?? DEFAULT_AI_MODEL}</strong></span>
          <span class="ai-ready">${mock ? "Ready · sample response" : "Ready · local model"}</span>
        </div><p class="ai-muted">Generation may take up to five minutes.</p>`
        : checked?.reason ? html`<p><strong>${readiness[checked.reason]}</strong></p>${instructions}`
        : error ? html`<p><strong>${error.message}</strong></p>${setup.length ? instructions : ""}` : ""}
      ${state.recoveryProblem ? html`<p class="review-notice" role="status">${state.recoveryProblem.message}</p>` : ""}
      ${this.confirmingForget ? html`<p>${FORGET_PROPOSAL_WARNING}</p>` : ""}
      ${draft && !state.persistenceAvailable ? html`<p class="review-notice">${PRODUCTION_SAVE}</p>` : ""}`.value;

    const actionMarkup = working === "generate" ? button("stop", "Stop waiting")
      : working ? html``
      : state.saved ? button("refresh", "Open Saved Version", true)
      : state.uncertain
        ? this.confirmingForget
          ? html`${button("cancel-forget", "Keep Tracking")}${button("confirm-forget", "Forget Pending Save", true)}`
          : html`${button("lookup", "Check Save Outcome", true)}${state.recoveryProblem?.canForget ? button("forget", "Forget Pending Save…") : ""}`
      : state.conflict ? button("reload", "Refresh Project Versions")
      : target.blocked ? html``
      : draft ? draft.paths.length
        ? state.persistenceAvailable && !target.saveBlocked
          ? button("save", mock ? "Save Mock Version" : "Save New Version", true)
          : html`<button type="button" class="primary-button" disabled>Save New Version</button>` : html``
      : checked?.ready ? button("generate", contextFull ? "Retry Generation" : "Generate Proposals", !contextFull)
      : state.generationAvailable && availability.status !== "checking" ? button("recheck", "Recheck Availability") : html``;

    const focusInPanel = this.element.contains(this.doc.activeElement);
    const focusedAction = focusInPanel
      ? this.doc.activeElement?.getAttribute("data-ai-action") : undefined;
    const actionChanged = this.lastActions !== actionMarkup.value;
    const contentChanged = this.lastContent !== body;
    if (contentChanged) {
      this.content.innerHTML = body;
      this.lastContent = body;
    }
    if (actionChanged) {
      this.actions.innerHTML = actionMarkup.value;
      this.lastActions = actionMarkup.value;
    }
    this.status.textContent = working === "generate" ? "Generating proposals. This may take up to five minutes."
      : working === "save" ? "Saving proposals as a new version…"
      : working === "lookup" ? "Checking the save outcome…"
      : working === "refresh" ? "Opening the saved version…"
      : working === "versions" ? "Refreshing project versions…"
      : working === "forget" ? "Updating proposal save tracking…"
      : availability.status === "checking" ? "Checking local AI availability…"
      : error?.message === state.message ? "" : state.message ?? "";
    if (this.element.hidden) {
      this.element.hidden = false;
      this.heading.focus();
    } else if (previewArrived && this.element.getClientRects().length) {
      if (focusInPanel) this.heading.focus({ preventScroll: true });
      this.element.scrollIntoView({ block: "start" });
    } else if (focusedAction && focusedAction !== "close" && (actionChanged || contentChanged)) {
      (this.element.querySelector<HTMLElement>(`[data-ai-action="${focusedAction}"]`)
        ?? this.actions.querySelector<HTMLElement>("button:enabled")
        ?? this.heading).focus();
    }
  }

  private async copy(): Promise<void> {
    const command = this.copyCommand;
    const state = this.state;
    if (!command) return;
    let message: string;
    try {
      await this.doc.defaultView?.navigator.clipboard.writeText(command);
      message = "Setup command copied.";
    } catch {
      message = "Could not copy the command. Select it above and copy it.";
    }
    if (this.state === state && !this.element.hidden) this.status.textContent = message;
  }
}

function button(action: string, label: string, primary = false) {
  return html`<button type="button" class="${primary ? "primary-button" : "review-secondary"}" data-ai-action="${action}">${label}</button>`;
}
