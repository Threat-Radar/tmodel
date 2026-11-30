import type { AiResponse, AiTransport, ProposalSource } from "./ai-client";
import { ProposalSaveError, type ProposalPersistence, type ProposalSaveRequest } from "./ai-persistence";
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
          throw new ProposalSaveError("refused", "Could not open a verified connection to save this draft.");
        }
      }, (connection) => commands.save(connection, request), signal),
      lookup: (source, operationId, signal) => withNativeConnection(() => commands.open("lookup"),
        (connection) => commands.lookup(connection, source, operationId), signal),
    },
  };
}
