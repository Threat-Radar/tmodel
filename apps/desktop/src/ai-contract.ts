export const DEFAULT_AI_MODEL = "qwen3.5:9b";

export interface AiGenerationRequest {
  model_text: string;
  max_paths?: number;
}

// #303 at ad1699a adds model_unverified: the model is installed and local, but Ollama's list
// gives it no SHA-256 digest, so a draft could not record which model wrote it.
export type AiUnavailableReason =
  | "not_enabled" | "ollama_not_running" | "model_missing" | "model_not_local" | "model_unverified";

export interface AiStatus {
  ready: boolean;
  reason: AiUnavailableReason | null;
  model: string | null;
  setup: readonly string[];
}

export interface AiStep {
  id: string;
  name: string;
  component?: string;
  weakness?: string;
  capec?: string;
}

export interface AiPath {
  id: string;
  name: string;
  threat: string;
  threat_name?: string;
  damage?: string;
  steps: readonly AiStep[];
}

export interface AiDraft {
  model_text: string;
  summary: { threat_instances: number; attack_steps: number; attack_paths: number };
  paths: readonly AiPath[];
  warnings: readonly string[];
  generated_by: { model: string; digest: string; prompt: string; seconds: number; attempts: number };
}

export class AiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly setup: readonly string[] = [],
    readonly reason?: string,
  ) {
    super(message);
    this.name = "AiError";
  }
}

function invalid(): never {
  throw new AiError("invalid_response", "The local engine returned an unreadable AI response.");
}

function record(value: unknown): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return invalid();
  return value as Record<string, unknown>;
}

function text(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return invalid();
  return value;
}

function optionalText(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() ? value : undefined;
}

function list(value: unknown): unknown[] {
  if (!Array.isArray(value)) return invalid();
  return value;
}

function strings(value: unknown): string[] {
  return list(value).map(text);
}

function finite(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return invalid();
  return value;
}

function count(value: unknown): number {
  const number = finite(value);
  if (!Number.isSafeInteger(number)) return invalid();
  return number;
}

export function parseAiStatus(value: unknown): AiStatus {
  const { enabled, ready, reason, model, ollama, setup } = record(value);
  const { name, installed, local } = record(model);
  const { running, version, url } = record(ollama);
  if (!(version === null || optionalText(version)) || !(url === null || optionalText(url))) return invalid();
  if (ready === true && enabled === true && reason === null && running === true
    && installed === true && local === true && setup === null) {
    return { ready, reason, model: text(name), setup: [] };
  }
  if (ready !== false) return invalid();
  const instructions = strings(setup);
  if (reason === "not_enabled" && enabled === false && running === null && installed === null) {
    return { ready, reason, model: name === null ? null : text(name), setup: instructions };
  }
  if (enabled === true && (
    (reason === "ollama_not_running" && running === false && installed === false)
    || (reason === "model_missing" && running === true && installed === false)
    || (reason === "model_not_local" && running === true && installed === true && local === false)
    || (reason === "model_unverified" && running === true && installed === true && local === true)
  )) {
    return { ready, reason, model: text(name), setup: instructions };
  }
  return invalid();
}

export function parseAiDraft(value: unknown, expected?: { projectId: string; revision: string }): AiDraft {
  const raw = record(value);
  if (expected) {
    const source = record(raw.source);
    if (source.model_id !== expected.projectId || source.revision !== expected.revision) return invalid();
  }
  const summary = record(raw.summary);
  const provenance = record(raw.generated_by);
  const paths = list(raw.paths).map((value): AiPath => {
    const path = record(value);
    return {
      id: text(path.id),
      name: text(path.name),
      threat: text(path.threat),
      threat_name: optionalText(path.threat_name),
      damage: optionalText(path.damage),
      steps: list(path.steps).map((value): AiStep => {
        const step = record(value);
        return {
          id: text(step.id),
          name: text(step.name),
          component: optionalText(step.component),
          weakness: optionalText(step.weakness),
          capec: optionalText(step.capec),
        };
      }),
    };
  });
  const totals = {
    threat_instances: count(summary.threat_instances),
    attack_steps: count(summary.attack_steps),
    attack_paths: count(summary.attack_paths),
  };
  const steps = paths.flatMap((path) => path.steps);
  if (totals.attack_paths !== paths.length || totals.threat_instances !== paths.length
    || totals.attack_steps !== steps.length || paths.length > 10
    || new Set(paths.map((path) => path.id)).size !== paths.length
    || new Set(steps.map((step) => step.id)).size !== steps.length) return invalid();

  const digest = text(provenance.digest);
  const attempts = count(provenance.attempts);
  if (!/^(?:sha256:)?(?:[a-f0-9]{12}|[a-f0-9]{64})$/i.test(digest) || attempts < 1 || attempts > 3) return invalid();
  return {
    model_text: text(raw.model_text),
    paths,
    summary: totals,
    warnings: strings(raw.warnings),
    generated_by: {
      model: text(provenance.model),
      digest,
      prompt: text(provenance.prompt),
      seconds: finite(provenance.seconds),
      attempts,
    },
  };
}

const errors: Record<number, Readonly<Record<string, string>>> = {
  403: { permission_denied: "The local engine refused the AI request. Reopen the app and try again." },
  404: { not_found: "This engine build does not offer AI proposals." },
  422: {
    validation_error: "The engine could not use this project version for generation.",
    nothing_to_draft: "This model has no component weaknesses with related attack patterns. Check the imported scan and its CWE references.",
    generation_failed: "The engine could not produce a usable draft. If this keeps happening on a large model, try a smaller import.",
  },
  500: { internal_error: "The local engine could not generate proposals. Try again." },
  503: {
    not_enabled: "AI proposals are disabled in this engine.",
    ai_unavailable: "Local generation is unavailable. Check that Ollama is open and the required local model is installed.",
    busy: "The engine is still generating another draft. Wait for it to finish, then retry.",
  },
  504: { generation_timeout: "The engine timed out. Wait for any active generation to finish, then retry." },
};

export function readAiError(status: number, value: unknown): AiError {
  const error = record(record(value).error);
  const code = text(error.code);
  text(error.message);
  const reason = optionalText(error.reason);
  const message = errors[status]?.[code];
  if (typeof message !== "string" || !Object.prototype.hasOwnProperty.call(errors[status], code)) return invalid();
  // Use app-authored errors so raw engine diagnostics cannot echo a model into UI alerts.
  const guidance = code === "generation_failed" && reason === "context_full"
    ? "This project version exceeds the local AI model’s context limit. Increase the context length in your local model settings or import a smaller threat model before trying again."
    : message;
  return new AiError(code, guidance, error.setup === undefined ? [] : strings(error.setup), reason);
}
