// #290: the one place the app asks the desktop host for something it cannot do
// itself. #288's routes that take a folder or file path refuse any request with
// an Origin header, so the webview can never call them: the host shows a native
// picker, calls the route, and hands back only the model id the engine answered
// with (engine/MODEL_WORKSPACE.md). The host also owns the session token the
// /workspace/* and /reviews/* routes need, and keeps it in native memory.

import { ReviewApiError } from "./review-contract";
import { withNativeConnection } from "./native-connection";

/** One host step: a native picker, then #288's host-only route. */
export type HostProjectStep =
  /** Choose a project folder: POST /workspace/host/open-project {path}. */
  | { kind: "open-project" }
  /** Choose a saved threat model YAML file: POST /workspace/host/open-file {path}, read-only. */
  | { kind: "open-file" }
  /** Choose a new project folder: POST /workspace/host/create-project {path, source_file | model_id, name?}. */
  | { kind: "create-project"; from: ProjectStart };

/**
 * What a new project starts from. An imported model's text has no file yet: the
 * host writes it to a file, opens that with open-file, and starts the project
 * from the file's model id.
 */
export type ProjectStart =
  | { source_file: string }
  | { model_id: string }
  | { model_text: string; name: string };

export interface ProjectHost {
  /** Whether the native host has verified the owned engine. */
  session(): boolean;
  /** The model id the engine answered with, or null when the user cancelled the picker. */
  hostProjectStep(step: HostProjectStep): Promise<string | null>;
}

export const NO_HOST_REASON = "Projects need the desktop app to choose folders and files, which this build cannot do yet.";

export const NO_PROJECT_HOST: ProjectHost = {
  session: () => false,
  hostProjectStep: () => Promise.reject(new Error(NO_HOST_REASON)),
};

/** Tauri commands the host provides; their names are this module's contract with it. */
export const HOST_SESSION_COMMAND = "project_host_session";
export const HOST_STEP_COMMAND = "project_host_step";

/** Read Tauri's injected flag synchronously so the first render can identify startup. */
export function isNativeProjectHost(): boolean {
  return (globalThis as typeof globalThis & { isTauri?: boolean }).isTauri === true;
}

/**
 * Asks the Tauri host for its session. A host without the commands, or outside
 * Tauri (a browser on the Vite server), gives NO_PROJECT_HOST.
 */
export async function connectProjectHost(): Promise<ProjectHost> {
  if (!isNativeProjectHost()) return NO_PROJECT_HOST;
  const { invoke } = await import("@tauri-apps/api/core");
  let available: unknown;
  try {
    available = await invoke(HOST_SESSION_COMMAND);
  } catch {
    return NO_PROJECT_HOST;
  }
  if (available !== true) return NO_PROJECT_HOST;
  return {
    session: () => true,
    hostProjectStep: async (step) => {
      const answer = await invoke(HOST_STEP_COMMAND, { step });
      if (answer === null) return null;
      if (typeof answer !== "string" || !/^(project|file):[0-9a-f]{32}$/.test(answer)) {
        throw new Error("The desktop host returned no model id.");
      }
      return answer;
    },
  };
}

/** A host that can change once the probe answers; every caller reads it at the time of use. */
export class ProjectHostHolder implements ProjectHost {
  private host: ProjectHost = NO_PROJECT_HOST;

  set(host: ProjectHost): void {
    this.host = host;
  }

  session(): boolean {
    return this.host.session();
  }

  hostProjectStep(step: HostProjectStep): Promise<string | null> {
    return this.host.hostProjectStep(step);
  }
}

export type ProjectOperation = "models" | "versions" | "context" | "refresh" | "changes";

export async function nativeProjectRequest(
  operation: ProjectOperation, request: object, signal?: AbortSignal,
): Promise<{ status: number; body: unknown }> {
  signal?.throwIfAborted();
  const { invoke } = await import("@tauri-apps/api/core");
  signal?.throwIfAborted();
  type Answer = { status: number; body: unknown };
  if (operation === "changes") return invoke<Answer>("save_project_changes", { request });
  return withNativeConnection(
    () => invoke<number>("open_project_read", { operation }),
    (connection) => invoke<Answer>("read_project", { connection, request }),
    signal,
  );
}


const transportFailures: Readonly<Record<string, { code: string; message: string }>> = {
  connection: { code: "network_error", message: "The connection to the local engine was lost or could not be opened. If it keeps happening, reopen the app." },
  ownership: { code: "permission_denied", message: "The desktop app could not verify its local engine session. Reopen the app to reconnect." },
  not_enabled: { code: "workspace_failure", message: "This operation is disabled in the local engine. Reopen the desktop app to start its engine." },
  timeout: { code: "native_timeout", message: "The local engine took too long to answer. Large projects may need more time. Check project history before retrying a save." },
  oversized: { code: "native_oversized", message: "The engine response exceeds the desktop size limit. Try a smaller model or open an earlier version." },
  malformed: { code: "malformed_response", message: "The local engine sent an invalid or incomplete response. Reopen the app if the issue persists." },
  invalid_request: { code: "validation_error", message: "The desktop app could not prepare this project request. Reload the project and try again." },
};

export function nativeProjectFailure(error: unknown): Error {
  if (error instanceof Error && error.name === "AbortError") return error;
  const detail = error as { code?: unknown; dispatched?: unknown } | null;
  if (detail?.code === "cancelled") return new DOMException("The project read was cancelled.", "AbortError");
  const failure = typeof detail?.code === "string" && Object.prototype.hasOwnProperty.call(transportFailures, detail.code)
    ? transportFailures[detail.code] : transportFailures.connection;
  return new ReviewApiError(failure.code, failure.message, { dispatched: detail?.dispatched !== false });
}
