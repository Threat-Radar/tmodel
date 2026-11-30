import { AiClient, aiDeadline, sameProposalSource, type ProposalSource } from "./ai-client";
import { AiError, type AiDraft, type AiStatus } from "./ai-contract";
import {
  parseProposalSaveOutcome, ProposalSaveError,
  type ConfirmedProposalSave, type ProposalPersistence,
} from "./ai-persistence";
import { LatestRequestGuard } from "./request-guard";

export interface ProposalTarget extends ProposalSource {
  projectName: string;
  versionLabel: string;
  blocked?: string;
}

interface DraftState {
  draft?: AiDraft;
  message?: string;
  contextFull?: boolean;
  uncertain?: string;
  conflict?: boolean;
  saved?: ConfirmedProposalSave;
}

type Availability = { status: "idle" | "checking" }
  | { status: "checked"; answer: AiStatus }
  | { status: "failed"; error: AiError };

export interface ProposalState extends DraftState {
  target?: ProposalTarget;
  open: boolean;
  availability: Availability;
  working: "generate" | "save" | "lookup" | "refresh" | "versions" | undefined;
  mock: boolean;
  generationAvailable: boolean;
  persistenceAvailable: boolean;
}

interface ProposalActions {
  changed(state: ProposalState): void;
  showSaved(source: ProposalSource, revision: string, pathIds: readonly string[]): Promise<boolean>;
  reloadCurrent?(source: ProposalSource): Promise<boolean>;
}

const SAVE_TIMEOUT_MS = 30_000;
const UNCERTAIN = "The save result is unknown. Check the outcome before trying to save again.";
const REFRESH_FAILED = "The save was confirmed, but the saved version could not be opened. Retry loading it.";

export class AiProposalController {
  private target?: ProposalTarget;
  private open = false;
  private readonly drafts = new Map<string, DraftState>();
  private availability: Availability = { status: "idle" };
  private working: ProposalState["working"];
  private readonly requests = new LatestRequestGuard();

  constructor(
    private readonly actions: ProposalActions,
    private readonly client?: AiClient,
    private readonly persistence?: ProposalPersistence,
    private readonly mock = false,
  ) {}

  private get currentDraft(): DraftState | undefined {
    const target = this.target;
    return target && this.drafts.get(JSON.stringify([target.projectId, target.revision]));
  }

  get state(): ProposalState {
    return {
      ...this.currentDraft, target: this.target, open: this.open, availability: this.availability,
      working: this.working, mock: this.mock, generationAvailable: !!this.client,
      persistenceAvailable: !!this.persistence,
    };
  }

  get isSaving(): boolean {
    return this.working === "save" || this.working === "lookup" || this.working === "refresh";
  }

  setTarget(target: ProposalTarget | undefined): void {
    if (!sameProposalSource(this.target, target)) {
      this.requests.cancel();
      this.working = undefined;
      this.open = false;
      this.availability = { status: "idle" };
    } else if (target?.blocked && this.working === "generate") {
      this.cancelGeneration();
    }
    this.target = target;
    this.render();
  }

  openPanel(): void {
    if (!this.target || (this.target.blocked && !this.currentDraft?.draft)) return;
    this.open = true;
    this.render();
    if (!this.currentDraft?.draft && this.availability.status === "idle") void this.recheck();
  }

  dismiss(): void {
    if (this.isSaving || this.working === "versions") return;
    this.cancelGeneration();
    if (this.availability.status === "checking") {
      this.requests.cancel();
      this.availability = { status: "idle" };
    }
    this.open = false;
    this.render();
  }

  async recheck(): Promise<void> {
    const entry = this.currentDraft;
    if (!this.open || !this.target || this.target.blocked || !this.client
      || this.working || entry?.draft || this.availability.status === "checking") return;
    const request = this.requests.begin();
    if (entry && !entry.contextFull) entry.message = undefined;
    this.availability = { status: "checking" };
    this.render();
    try {
      const answer = await this.client.status(request.signal);
      if (this.requests.isCurrent(request)) this.availability = { status: "checked", answer };
    } catch (error) {
      if (this.requests.isCurrent(request) && error instanceof AiError) this.availability = { status: "failed", error };
    } finally {
      if (this.requests.isCurrent(request)) {
        this.requests.complete(request);
        this.render();
      }
    }
  }

  async generate(): Promise<void> {
    const target = this.target;
    if (!this.open || !target || target.blocked || !this.client || this.working || this.currentDraft?.draft
      || this.availability.status !== "checked" || !this.availability.answer.ready) return;
    const key = JSON.stringify([target.projectId, target.revision]);
    const source = { projectId: target.projectId, revision: target.revision };
    const request = this.requests.begin();
    this.drafts.delete(key);
    this.working = "generate";
    this.render();
    try {
      const draft = await this.client.generate(source, request.signal);
      if (this.requests.isCurrent(request)) this.drafts.set(key, { draft });
    } catch (error) {
      if (!this.requests.isCurrent(request) || !(error instanceof AiError)) return;
      this.drafts.set(key, {
        message: error.message,
        contextFull: error.code === "generation_failed" && error.reason === "context_full",
      });
      if (error.code === "ai_unavailable" || error.code === "not_enabled") {
        this.availability = { status: "failed", error };
      }
    } finally {
      if (this.requests.isCurrent(request)) {
        this.requests.complete(request);
        this.working = undefined;
        this.render();
      }
    }
  }

  cancelGeneration(): void {
    if (this.working !== "generate" || !this.target) return;
    this.requests.cancel();
    this.working = undefined;
    this.drafts.set(JSON.stringify([this.target.projectId, this.target.revision]), {
      message: "Stopped waiting. The engine may still be generating. Wait a moment before retrying.",
    });
    this.render();
  }

  async save(): Promise<void> {
    await this.persist(false);
  }

  async checkSave(): Promise<void> {
    await this.persist(true);
  }

  private async persist(lookup: boolean): Promise<void> {
    const entry = this.currentDraft;
    const target = this.target;
    const persistence = this.persistence;
    if (!this.open || !entry?.draft?.paths.length || !target || !persistence || this.working || entry.saved
      || (lookup ? !entry.uncertain : !!(target.blocked || entry.uncertain || entry.conflict))) return;

    const source = { projectId: target.projectId, revision: target.revision };
    const operationId = entry.uncertain ?? crypto.randomUUID();
    const request = this.requests.begin();
    this.working = lookup ? "lookup" : "save";
    entry.message = undefined;
    this.render();
    try {
      const modelText = entry.draft.model_text;
      const raw = await aiDeadline((signal) => lookup ? persistence.lookup(source, operationId, signal)
        : persistence.save({ source, operationId, modelText }, signal),
      request.signal, SAVE_TIMEOUT_MS, new Error(UNCERTAIN));
      const outcome = parseProposalSaveOutcome(raw, source, operationId);
      entry.uncertain = outcome.status === "unknown" ? operationId : undefined;
      if (outcome.status === "committed") entry.saved = outcome.confirmation;
      else entry.message = outcome.status === "unknown" ? UNCERTAIN : "The save did not commit. You can try again.";
    } catch (error) {
      if (!lookup && error instanceof ProposalSaveError) {
        entry.conflict = error.code === "conflict";
        entry.message = entry.conflict
          ? "A newer project version exists. Open the current version and generate a new draft."
          : error.message;
      } else {
        entry.uncertain = operationId;
        entry.message = UNCERTAIN;
      }
    } finally {
      if (this.requests.isCurrent(request)) {
        this.requests.complete(request);
        this.working = undefined;
        if (entry.saved) await this.openSaved();
        else this.render();
      }
    }
  }

  async reloadCurrent(): Promise<void> {
    const entry = this.currentDraft;
    const reload = this.actions.reloadCurrent;
    const target = this.target;
    if (!this.open || !target || !entry?.conflict || !reload || this.working) return;
    const request = this.requests.begin();
    this.working = "versions";
    this.render();
    try {
      if (!await reload({ projectId: target.projectId, revision: target.revision })) {
        entry.message = "The current version could not be loaded. Try refreshing project versions again.";
      }
    } catch {
      entry.message = "The current version could not be loaded. Try refreshing project versions again.";
    } finally {
      if (this.requests.isCurrent(request)) {
        this.requests.complete(request);
        this.working = undefined;
        this.render();
      }
    }
  }

  async openSaved(): Promise<void> {
    const entry = this.currentDraft;
    if (!this.open || !entry?.saved || !entry.draft || this.working) return;
    const request = this.requests.begin();
    this.working = "refresh";
    entry.message = undefined;
    this.render();
    const { source, revision } = entry.saved;
    try {
      if (!await this.actions.showSaved(source, revision, entry.draft.paths.map((path) => path.id))) {
        entry.message = REFRESH_FAILED;
      } else {
        this.drafts.delete(JSON.stringify([source.projectId, source.revision]));
      }
    } catch {
      entry.message = REFRESH_FAILED;
    } finally {
      if (this.requests.isCurrent(request)) {
        this.requests.complete(request);
        this.working = undefined;
        this.render();
      }
    }
  }

  private render(): void {
    this.actions.changed(this.state);
  }
}
