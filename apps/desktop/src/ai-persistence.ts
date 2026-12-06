import { sameProposalSource, type ProposalSource } from "./ai-client";

export interface ProposalSaveRequest {
  source: ProposalSource;
  operationId: string;
  /** The opaque model_text from the proposal response. */
  modelText: string;
}

export interface ConfirmedProposalSave {
  source: ProposalSource;
  operationId: string;
  revision: string;
}

export type ProposalSaveOutcome =
  | { status: "committed"; confirmation: ConfirmedProposalSave }
  | { status: "not_committed" }
  | { status: "unknown" };

export interface ProposalPersistence {
  /** Authenticate, compare the current revision and atomically append a version. */
  save(request: ProposalSaveRequest, signal: AbortSignal): Promise<unknown>;
  /** Resolve this exact operation even if another version was saved afterward. */
  finish?(source: ProposalSource, operationId: string): Promise<void>;
  forget?(pending: PendingProposalSave): Promise<void>;
  lookup(source: ProposalSource, operationId: string, signal: AbortSignal): Promise<unknown>;
}

export class ProposalSaveError extends Error {
  constructor(readonly code: "conflict" | "refused" | "before_dispatch" | "regenerate", message: string) {
    super(message);
  }
}

export function parseProposalSaveOutcome(
  value: unknown, source: ProposalSource, operationId: string,
): ProposalSaveOutcome {
  if (typeof value !== "object" || value === null) return { status: "unknown" };
  const answer = value as Partial<ConfirmedProposalSave> & {
    status?: unknown;
    confirmation?: Partial<ConfirmedProposalSave>;
  };
  if (answer.status === "not_committed" && sameProposalSource(answer.source, source)
    && answer.operationId === operationId) return { status: "not_committed" };
  const saved = answer.confirmation;
  const parent = Number(source.revision.slice(1));
  const label = (number: number) => `v${String(number).padStart(3, "0")}`;
  if (answer.status === "committed" && saved && sameProposalSource(saved.source, source)
    && saved.operationId === operationId && typeof saved.revision === "string"
    && Number.isSafeInteger(parent + 1) && parent >= 1
    && source.revision === label(parent) && saved.revision === label(parent + 1)) {
    return { status: "committed", confirmation: {
      source, operationId, revision: saved.revision,
    } };
  }
  return { status: "unknown" };
}


export interface PendingProposalSave extends ProposalSource {
  operationId: string;
}

const recoveryMessages = {
  close_other_project: "Close the current project before reopening the original project to check this save.",
  folder_unavailable: "The original project folder could not be found. If it was moved or its drive is disconnected, reopen the original folder and check again.",
  identity_changed: "The original location contains a replacement folder. The app cannot check the save against that copy.",
  project_unreadable: "The original project data could not be read. Check the folder and its permissions, then try again.",
  temporary: "The local engine could not verify the pending save. Try again when the engine and project are available.",
  no_longer_pending: "The app could not find this pending record. Reopen the app to reload pending saves.",
  original_available: "The original project is available. Check the save outcome against that project.",
} as const;

export class PendingRecoveryError extends Error {
  readonly canForget: boolean;

  constructor(reason: unknown) {
    const code = typeof reason === "string" && Object.prototype.hasOwnProperty.call(recoveryMessages, reason)
      ? reason as keyof typeof recoveryMessages : "temporary";
    super(recoveryMessages[code]);
    this.canForget = code === "folder_unavailable" || code === "identity_changed";
  }
}

export const FORGET_PROPOSAL_WARNING = "Forgetting removes the local tracking record. The original outcome will remain unknown, and any version it saved stays in the project.";
