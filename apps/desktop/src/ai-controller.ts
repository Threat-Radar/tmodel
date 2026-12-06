import { AiClient, aiDeadline, sameProposalSource, type ProposalSource } from "./ai-client";
import { AiError, type AiDraft, type AiPath, type AiStatus } from "./ai-contract";
import {
  parseProposalSaveOutcome, PendingRecoveryError, ProposalSaveError,
  type ConfirmedProposalSave, type PendingProposalSave, type ProposalPersistence,
} from "./ai-persistence";
import { LatestRequestGuard } from "./request-guard";

export interface ProposalTarget extends ProposalSource {
  projectName: string;
  versionLabel: string;
  blocked?: string;
  saveBlocked?: string;
}

interface DraftState {
  draft?: AiDraft;
  message?: string;
  contextFull?: boolean;
  uncertain?: string;
  recoveryProblem?: PendingRecoveryError;
  conflict?: boolean;
  saved?: ConfirmedProposalSave;
}

type Availability = { status: "idle" | "checking" }
  | { status: "checked"; answer: AiStatus }
  | { status: "failed"; error: AiError };

export interface ProposalState extends DraftState {
  target?: ProposalTarget;
  open: boolean;
  recoveryRevision?: string;
  pendingSaves: readonly { pending: PendingProposalSave; problem?: PendingRecoveryError }[];
  availability: Availability;
  working: "generate" | "save" | "lookup" | "refresh" | "versions" | "forget" | undefined;
  mock: boolean;
  generationAvailable: boolean;
  persistenceAvailable: boolean;
}

interface ProposalActions {
  changed(state: ProposalState): void;
  showSaved(source: ProposalSource, revision: string, paths: readonly AiPath[]): Promise<boolean>;
  reloadCurrent?(source: ProposalSource): Promise<boolean>;
}

const SAVE_TIMEOUT_MS = 30_000;
const UNCERTAIN = "The save result is unknown. Check the outcome before trying to save again.";
const REFRESH_FAILED = "The save was confirmed, but the saved version could not be opened. Retry loading it.";

export class AiProposalController {
  private target?: ProposalTarget;
  private open = false;
  private readonly drafts = new Map<string, DraftState>();
  private readonly pending = new Map<string, ProposalSource>();
  private availability: Availability = { status: "idle" };
  private working: ProposalState["working"];
  private readonly requests = new LatestRequestGuard();

  constructor(
    private readonly actions: ProposalActions,
    private readonly client?: AiClient,
    private readonly persistence?: ProposalPersistence,
    private readonly mock = false,
  ) {}

  private key(source: ProposalSource): string {
    return JSON.stringify([source.projectId, source.revision]);
  }

  private get currentSource(): ProposalSource | undefined {
    return this.target && (this.pending.get(this.target.projectId) ?? this.target);
  }

  private get currentDraft(): DraftState | undefined {
    const source = this.currentSource;
    return source && this.drafts.get(this.key(source));
  }

  restorePending(source: ProposalSource, operationId: string): void {
    if (this.pending.has(source.projectId)) return;
    this.pending.set(source.projectId, source);
    this.drafts.set(this.key(source), { uncertain: operationId, message: UNCERTAIN });
    this.render();
  }

  get state(): ProposalState {
    return {
      ...this.currentDraft, target: this.target, open: this.open, availability: this.availability,
      pendingSaves: [...this.pending.values()].flatMap((source) => {
        const draft = this.drafts.get(this.key(source));
        return draft?.uncertain
          ? [{ pending: { ...source, operationId: draft.uncertain }, problem: draft.recoveryProblem }]
          : [];
      }),
      recoveryRevision: this.currentSource?.revision !== this.target?.revision ? this.currentSource?.revision : undefined,
      working: this.working, mock: this.mock, generationAvailable: !!this.client,
      persistenceAvailable: !!this.persistence,
    };
  }

  get isSaving(): boolean {
    return this.working === "save" || this.working === "lookup" || this.working === "refresh" || this.working === "forget";
  }

  setTarget(target: ProposalTarget | undefined): void {
    if (!sameProposalSource(this.target, target)) {
      const previous = this.target;
      if (this.working === "generate" && previous && previous.projectId === target?.projectId) {
        const key = this.key(target);
        if (!this.drafts.has(key)) {
          this.drafts.set(key, {
            message: "The project version changed during generation. Generate proposals from the current version.",
          });
        }
      }
      if ((this.working !== "refresh" && this.working !== "forget") || previous?.projectId !== target?.projectId) {
        this.requests.cancel();
        this.working = undefined;
      }
      this.open = false;
      this.availability = { status: "idle" };
    }
    this.target = target;
    this.render();
  }

  openPanel(): void {
    if (!this.target || (this.target.blocked && !this.currentDraft?.draft && !this.currentDraft?.uncertain && !this.currentDraft?.saved)) return;
    this.open = true;
    this.render();
    if (!this.currentDraft?.draft && !this.currentDraft?.uncertain && !this.currentDraft?.saved && this.availability.status === "idle") void this.recheck();
  }

  dismiss(): void {
    if (this.isSaving || this.working === "versions") return;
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
      || this.working || entry?.draft || entry?.uncertain || entry?.saved || this.availability.status === "checking") return;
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
    if (!this.open || !target || target.blocked || !this.client || this.working || this.currentDraft?.draft || this.pending.has(target.projectId)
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
    const selected = this.currentSource;
    const persistence = this.persistence;
    if (!this.open || !entry || !target || !selected || !persistence || this.working || entry.saved
      || (lookup ? !entry.uncertain : !entry.draft?.paths.length || !!(target.blocked || target.saveBlocked || entry.uncertain || entry.conflict))) return;

    const source = { projectId: selected.projectId, revision: selected.revision };
    const operationId = entry.uncertain ?? crypto.randomUUID().toLowerCase();
    const request = this.requests.begin();
    this.working = lookup ? "lookup" : "save";
    this.pending.set(source.projectId, source);
    entry.message = undefined;
    entry.recoveryProblem = undefined;
    this.render();
    try {
      const raw = await aiDeadline((signal) => lookup ? persistence.lookup(source, operationId, signal)
        : persistence.save({ source, operationId, modelText: entry.draft!.model_text }, signal),
      request.signal, SAVE_TIMEOUT_MS, new Error(UNCERTAIN));
      const outcome = parseProposalSaveOutcome(raw, source, operationId);
      if (outcome.status === "committed") {
        entry.uncertain = undefined;
        entry.saved = outcome.confirmation;
      } else if (lookup && outcome.status === "not_committed") {
        await persistence.finish?.(source, operationId);
        entry.uncertain = undefined;
        this.pending.delete(source.projectId);
        entry.message = entry.draft ? "The save did not commit. You can try again."
          : "The save did not commit. Generate a fresh draft from the current version.";
      } else {
        entry.uncertain = operationId;
        entry.message = UNCERTAIN;
        if (lookup) entry.recoveryProblem = new PendingRecoveryError("temporary");
      }
    } catch (error) {
      if (!lookup && error instanceof ProposalSaveError) {
        try {
          if (error.code !== "before_dispatch") await persistence.finish?.(source, operationId);
          this.pending.delete(source.projectId);
          entry.conflict = error.code === "conflict";
          if (error.code === "regenerate") {
            entry.draft = undefined;
            this.availability = { status: "idle" };
          }
          entry.message = entry.conflict
            ? "The project content changed. Refresh the current version and generate a new draft."
            : error.code === "regenerate" ? "The engine no longer recognizes this draft. Generate a fresh proposal."
            : error.message;
        } catch {
          entry.uncertain = operationId;
          entry.message = UNCERTAIN;
        }
      } else {
        entry.uncertain = operationId;
        entry.message = UNCERTAIN;
        if (lookup) entry.recoveryProblem = error instanceof PendingRecoveryError ? error : new PendingRecoveryError("temporary");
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

  reportPendingFailure(pending: PendingProposalSave, error: unknown): void {
    const entry = this.drafts.get(this.key(pending));
    if (entry?.uncertain !== pending.operationId) return;
    entry.recoveryProblem = error instanceof PendingRecoveryError ? error : new PendingRecoveryError("temporary");
    this.render();
  }

  async forgetPending(pending: PendingProposalSave): Promise<void> {
    const key = this.key(pending);
    const entry = this.drafts.get(key);
    const forget = this.persistence?.forget;
    if (entry?.uncertain !== pending.operationId || !entry.recoveryProblem?.canForget || !forget || this.working) return;
    this.working = "forget";
    this.render();
    try {
      const target = this.target;
      if (target?.projectId === pending.projectId && !await this.actions.reloadCurrent?.(target)) {
        entry.message = "Refresh the current project version before forgetting this save.";
        return;
      }
      await forget(pending);
      this.pending.delete(pending.projectId);
      this.drafts.delete(key);
      // A new generation must have a fresh readiness check and current project source.
      this.availability = { status: "idle" };
    } catch (error) {
      this.reportPendingFailure(pending, error);
    } finally {
      this.working = undefined;
      this.render();
      if (this.open) void this.recheck();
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
      const source = { projectId: target.projectId, revision: target.revision };
      if (!await reload(source)) {
        entry.message = "The current version could not be loaded. Try refreshing project versions again.";
      } else if (this.drafts.get(this.key(source)) === entry && !entry.uncertain && !entry.saved) {
        this.drafts.delete(this.key(source));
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
    if (!this.open || !entry?.saved || this.working) return;
    const request = this.requests.begin();
    this.working = "refresh";
    entry.message = undefined;
    this.render();
    const { source, revision, operationId } = entry.saved;
    try {
      if (!await this.actions.showSaved(source, revision, entry.draft?.paths ?? [])) {
        entry.message = REFRESH_FAILED;
      } else {
        await this.persistence?.finish?.(source, operationId);
        this.pending.delete(source.projectId);
        this.drafts.delete(this.key(source));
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
