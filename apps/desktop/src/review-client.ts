// The review client uses the owned native session in the packaged app.
// Development replay and contract tests provide a synthetic fetch session.

import { DEFAULT_ENGINE_URL } from "./engine";
import type { nativeProjectRequest } from "./project-host";
import {
  malformed,
  parseReviewContext,
  parseRevisionViews,
  ReviewApiError,
  reviewErrorFromResponse,
  type ContextRequest,
  type RefreshRequest,
  type ReviewContext,
  type RevisionViews,
  type SaveRequest,
} from "./review-contract";

/** The owned native session, or a synthetic session in development and tests. */
export type ReviewSession = { request: typeof nativeProjectRequest } | { readonly token: string };

/** Where the client finds the host's session; none means the app stays read-only. */
export interface ReviewSessionSource {
  current(): ReviewSession | undefined;
}

/** Outside a verified desktop session, review stays unavailable. */
export const NO_REVIEW_SESSION: ReviewSessionSource = { current: () => undefined };

export class ReviewApiClient {
  constructor(
    private readonly session: ReviewSessionSource,
    private readonly baseUrl: string = DEFAULT_ENGINE_URL,
    private readonly fetchImpl: typeof fetch = (input, init) => globalThis.fetch(input, init),
  ) {}

  get hasSession(): boolean {
    return this.session.current() !== undefined;
  }

  async getReviewContext(request: ContextRequest, signal?: AbortSignal): Promise<ReviewContext> {
    return parseReviewContext(await this.post("context", request, signal), request);
  }

  /** Every view of exactly `request.revision`, never silently the latest. */
  async refreshModel(request: RefreshRequest, signal?: AbortSignal): Promise<RevisionViews> {
    const body = await this.post("refresh", request, signal);
    return parseRevisionViews(body, { model_id: request.model_id, revision: request.revision });
  }

  /**
   * The one atomic save: reviews, annotations and ratings together. It is never
   * aborted, because its outcome decides whether the input is still unsaved.
   */
  async saveModelChanges(request: SaveRequest): Promise<RevisionViews> {
    const body = await this.post("changes", request);
    return parseRevisionViews(body, { model_id: request.model_id, notRevision: request.expected_revision,
      creation: request.create_risk_score && { ...request.create_risk_score, threat_id: request.threat_id },
    });
  }

  private async post(path: "context" | "refresh" | "changes", payload: object, signal?: AbortSignal): Promise<unknown> {
    const session = this.session.current();
    if (!session) {
      throw new ReviewApiError("permission_denied", "This app has no verified review session, so the model stays read-only.");
    }
    if ("request" in session) {
      let answer;
      try {
        answer = await session.request(path, payload, signal);
      } catch (error) {
        if (isAbort(error)) throw error;
        throw new ReviewApiError("network_error", "Could not reach the local engine.");
      }
      if (answer.status < 200 || answer.status >= 300) throw reviewErrorFromResponse(answer.status, answer.body);
      return answer.body;
    }
    let response: Response;
    try {
      response = await this.fetchImpl(new URL(`/reviews/${path}`, `${this.baseUrl.replace(/\/$/, "")}/`), {
        method: "POST",
        headers: { Authorization: `Bearer ${session.token}`, "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal,
      });
    } catch (error) {
      if (isAbort(error)) throw error;
      throw new ReviewApiError("network_error", "Could not reach the local engine.");
    }
    let body: unknown;
    try {
      body = await response.json();
    } catch (error) {
      if (isAbort(error)) throw error;
      if (!response.ok) throw reviewErrorFromResponse(response.status, undefined);
      throw malformed("it is not JSON");
    }
    if (!response.ok) throw reviewErrorFromResponse(response.status, body);
    return body;
  }
}

export function isAbort(error: unknown): boolean {
  return typeof error === "object" && error !== null && (error as { name?: unknown }).name === "AbortError";
}
