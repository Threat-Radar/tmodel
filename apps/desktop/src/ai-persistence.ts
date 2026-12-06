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
