import { AiError } from "./ai-contract";
import type { AiResponse, AiTransport, ProposalSource } from "./ai-client";
import { PendingRecoveryError, ProposalSaveError, type PendingProposalSave, type ProposalPersistence, type ProposalSaveRequest } from "./ai-persistence";
import { withNativeConnection } from "./native-connection";

/** Desktop IPC bindings supplied once the authenticated engine operations are
 * available. Each resource is proved and restricted to its requested operation
 * by the host. These bindings are local to the desktop and define no HTTP API. */
interface NativeAiCommands {
  open(operation: "status" | "generate" | "save" | "lookup"): Promise<number>;
  status(connection: number): Promise<AiResponse>;
  generate(connection: number, source: ProposalSource): Promise<AiResponse>;
  save(connection: number, request: ProposalSaveRequest): Promise<unknown>;
  lookup(connection: number, source: ProposalSource, operationId: string): Promise<unknown>;
}

export function nativeAiAdapters(commands: NativeAiCommands): {
  transport: AiTransport;
  persistence: ProposalPersistence;
} {
  return {
    transport: {
      status: (signal) => withNativeConnection(() => commands.open("status"),
        (connection) => commands.status(connection), signal),
      generate: (source, signal) => withNativeConnection(() => commands.open("generate"),
        (connection) => commands.generate(connection, source), signal),
    },
    persistence: {
      save: (request, signal) => withNativeConnection(async () => {
        try {
          return await commands.open("save");
        } catch {
          // Opening a resource cannot submit the candidate. Only a failed send can be uncertain.
          throw new ProposalSaveError("before_dispatch", "Could not open a verified connection to save this draft.");
        }
      }, (connection) => commands.save(connection, request), signal),
      lookup: (source, operationId, signal) => withNativeConnection(() => commands.open("lookup"),
        (connection) => commands.lookup(connection, source, operationId), signal),
    },
  };
}

type Operation = Parameters<NativeAiCommands["open"]>[0];

async function invokeHost<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<T>(command, args);
}

export const nativeProposalRecovery = {
  pending: () => invokeHost<PendingProposalSave[]>("pending_ai_saves"),
  reopen: (pending: PendingProposalSave) => recover<string>("reopen_pending_ai_project", pending),
  forget: (pending: PendingProposalSave) => recover<void>("forget_pending_ai_save", pending),
  finish: (source: ProposalSource, operationId: string) =>
    invokeHost<void>("finish_pending_ai_save", { pending: { ...source, operationId } }),
};

function recover<T>(command: string, pending: PendingProposalSave): Promise<T> {
  return invokeHost<T>(command, { pending }).catch((reason: unknown) => {
    throw new PendingRecoveryError(reason);
  });
}

function send(connection: number, operation: Operation, request: object): Promise<AiResponse> {
  return invokeHost<AiResponse>("send_ai_operation", { connection, operation, request });
}

const refusals: Readonly<Record<number, readonly string[]>> = {
  403: ["permission_denied"],
  404: ["not_found"],
  409: ["revision_conflict"],
  422: ["validation_error"],
  503: ["save_failure", "workspace_failure", "not_enabled"],
};

function saveAnswer(answer: AiResponse): unknown {
  if (answer.status === 200) return answer.body;
  if (typeof answer.body !== "object" || answer.body === null) return undefined;
  const error = (answer.body as { error?: { code?: unknown; message?: unknown; current_revision?: unknown } }).error;
  if (typeof error?.code !== "string" || !refusals[answer.status]?.includes(error.code)
    || typeof error.message !== "string" || !error.message.trim()) return undefined;
  if (error.code === "revision_conflict") {
    if (typeof error.current_revision !== "string" || !/^v\d{3,}$/.test(error.current_revision)) return undefined;
    throw new ProposalSaveError("conflict", error.message);
  }
  throw new ProposalSaveError(error.code === "permission_denied" ? "regenerate" : "refused", error.message);
}

export function productionAiAdapters() {
  const adapters = nativeAiAdapters({
    open: (operation) => invokeHost<number>("open_ai_connection", { operation }).catch((error: unknown) => {
      if (error === "not_enabled") throw new AiError("not_enabled", "AI proposals are disabled in this engine.");
      throw error;
    }),
    status: (connection) => send(connection, "status", {}),
    generate: (connection, source) => send(connection, "generate", { model_id: source.projectId, revision: source.revision }),
    save: async (connection, { source, operationId, modelText }) => {
      const answer = await send(connection, "save", {
        model_id: source.projectId, expected_revision: source.revision, operation_id: operationId, model_text: modelText,
      }).catch((error: unknown) => {
        if (typeof error === "object" && error !== null && "refused" in error && error.refused === true
          && "message" in error && typeof error.message === "string") throw new ProposalSaveError("before_dispatch", error.message);
        throw error;
      });
      return saveAnswer(answer);
    },
    lookup: async (connection, source, operationId) => {
      const answer = await send(connection, "lookup", {
        model_id: source.projectId, revision: source.revision, operation_id: operationId,
      });
      if (answer.status !== 200) throw new PendingRecoveryError("temporary");
      return answer.body;
    },
  });
  return { ...adapters, persistence: {
    ...adapters.persistence,
    finish: nativeProposalRecovery.finish,
    forget: nativeProposalRecovery.forget,
    lookup: async (source: ProposalSource, operationId: string, signal: AbortSignal) => {
      await recover<void>("check_pending_ai_project", { ...source, operationId });
      return adapters.persistence.lookup(source, operationId, signal);
    },
  } };
}
