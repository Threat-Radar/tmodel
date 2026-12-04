import { AiError, parseAiDraft, parseAiStatus, readAiError, type AiDraft, type AiStatus } from "./ai-contract";

export const GENERATION_TIMEOUT_MS = 5 * 60_000;
const STATUS_TIMEOUT_MS = 12_000;

export interface ProposalSource {
  projectId: string;
  revision: string;
}

export function sameProposalSource(a: ProposalSource | undefined, b: ProposalSource | undefined): boolean {
  return a?.projectId === b?.projectId && a?.revision === b?.revision;
}

export interface AiResponse {
  status: number;
  body: unknown;
}

/** Production operations use the verified native host. Generation receives
 * an exact revision so the host or engine can resolve its canonical model. */
export interface AiTransport {
  status(signal: AbortSignal): Promise<AiResponse>;
  generate(source: ProposalSource, signal: AbortSignal): Promise<AiResponse>;
}

export class AiClient {
  constructor(private readonly transport: AiTransport) {}

  async status(signal: AbortSignal): Promise<AiStatus> {
    const response = await this.request((signal) => this.transport.status(signal), signal, STATUS_TIMEOUT_MS,
      "The local engine did not answer the readiness check. Reopen the app or recheck.");
    return parseAiStatus(response);
  }

  async generate(source: ProposalSource, signal: AbortSignal): Promise<AiDraft> {
    const response = await this.request((signal) => this.transport.generate(source, signal), signal, GENERATION_TIMEOUT_MS,
      "Generation took more than five minutes. The engine may still be working. Wait a moment, then retry.");
    return parseAiDraft(response, source);
  }

  private async request(
    send: (signal: AbortSignal) => Promise<AiResponse>, signal: AbortSignal, timeout: number, timeoutMessage: string,
  ): Promise<unknown> {
    let answer: AiResponse;
    try {
      answer = await aiDeadline(send, signal, timeout, new AiError("timeout", timeoutMessage));
    } catch (error) {
      if (signal.aborted || error instanceof AiError) throw error;
      throw new AiError("unreachable", "Could not reach the local engine. Reopen the app or recheck availability.");
    }
    if (answer?.status !== 200) throw readAiError(answer?.status, answer?.body);
    return answer.body;
  }
}

/** Enforce a UI deadline even if an adapter cannot interrupt the native work. */
export async function aiDeadline<T>(
  run: (signal: AbortSignal) => Promise<T>, signal: AbortSignal, timeout: number, timeoutError: Error,
): Promise<T> {
  signal.throwIfAborted();
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let abort: () => void = () => {};
  const stopped = new Promise<never>((_, reject) => {
    abort = () => {
      reject(signal.reason);
      controller.abort(signal.reason);
    };
    signal.addEventListener("abort", abort, { once: true });
    timer = setTimeout(() => {
      reject(timeoutError);
      controller.abort(timeoutError);
    }, timeout);
  });
  try {
    return await Promise.race([stopped, run(controller.signal)]);
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", abort);
  }
}
