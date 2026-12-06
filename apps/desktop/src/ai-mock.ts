// Development replay of #303 and the existing project/review providers.
import { AiClient, sameProposalSource, type AiTransport, type ProposalSource } from "./ai-client";
import type { AiGenerationRequest } from "./ai-contract";
import { ProposalSaveError, type ConfirmedProposalSave, type ProposalPersistence } from "./ai-persistence";
import contract from "./fixtures/ai-proposals-contract.json";
import revisions from "./fixtures/ai-proposals-revisions.json";
import type { ImportTransport } from "./import-client";
import { retag, type MockProjectBackend, type MockProposalReplay } from "./project-mock";

export function aiMockRequested(parameters: URLSearchParams): boolean {
  return import.meta.env.DEV && parameters.get("projectSource") === "mock" && parameters.get("aiSource") === "mock";
}

const noReviewWrites = {
  submit_review: false, correct_own_review: false, save_feasibility: false, save_impacts: false, accept_proposal: false,
};

export const mockProposalReplay: MockProposalReplay = {
  get sourceText() { return contract.examples.attack_paths.request.body.model_text; },
  get generatedText() { return contract.examples.attack_paths.answer.model_text; },
  views: (saved, projectId, revision) => {
    const { graph, attack_paths, risk, review_targets, model } = revisions.views[saved ? "r2" : "r1"];
    const report_data = { model_id: "local:one", revision, model, graph, attackPaths: attack_paths.responses };
    return retag({ model_id: "local:one", revision, graph, attack_paths, risk, review_targets, report_data }, projectId, revision);
  },
  context: (threatId, routeId, projectId, revision) => {
    const context = revisions.contexts.find((item) => item.threat.id === threatId && item.route.id === routeId);
    if (!context) return undefined;
    const { matrix, count, assessments } = revisions.views.r2.risk;
    return retag({ ...context, calculated_risk: { matrix, count, assessments },
      permitted_actions: noReviewWrites }, projectId, revision);
  },
};

/** This opt-in import uses the synthetic model in the AI contract, even with an arbitrary file selection. */
export const mockProposalImport: ImportTransport = async () => ({
  status: 200,
  body: {
    model_text: mockProposalReplay.sourceText, report_text: "", warnings: [],
    counts: { components: 2, vulnerabilities: 2, weaknesses: 2, assertions: 4, parties: 1 },
    platform: null, product: "example.org/team/service", suggested_name: "Example Service",
  },
});

export function createAiMock(backend: MockProjectBackend) {
  const { examples } = contract;
  const generation = examples.attack_paths;
  const { sourceText, generatedText } = mockProposalReplay;
  const generated = new Set<string>();
  const operations = new Map<string, ConfirmedProposalSave>();
  const key = (source: ProposalSource) => JSON.stringify([source.projectId, source.revision]);
  const transport: AiTransport = {
    status: async () => ({ status: examples.status_ready.status, body: examples.status_ready.answer }),
    generate: async (source, signal) => {
      await new Promise((resolve) => setTimeout(resolve, 350));
      signal.throwIfAborted();
      const model_text = backend.proposalModel(source);
      const request: AiGenerationRequest | undefined = model_text
        ? { model_text, max_paths: generation.request.body.max_paths } : undefined;
      if (request?.model_text !== sourceText) {
        return { status: examples.error_nothing_to_draft.status, body: examples.error_nothing_to_draft.answer };
      }
      generated.add(key(source));
      return { status: generation.status, body: { ...generation.answer, source: { model_id: source.projectId, revision: source.revision } } };
    },
  };
  const persistence: ProposalPersistence = {
    save: async ({ source, operationId, modelText }, signal) => {
      signal.throwIfAborted();
      const previous = operations.get(operationId);
      if (previous) {
        if (!sameProposalSource(previous.source, source) || modelText !== generatedText) {
          throw new ProposalSaveError("refused", "This save belongs to another draft.");
        }
        return { status: "committed", confirmation: previous };
      }
      if (!generated.has(key(source)) || modelText !== generatedText) {
        throw new ProposalSaveError("refused", "Generate a draft for the selected mock revision first.");
      }
      const revision = backend.appendProposalVersion(source, modelText);
      const confirmation = { source, operationId, revision };
      operations.set(operationId, confirmation);
      return { status: "committed", confirmation };
    },
    lookup: async (source, operationId, signal) => {
      signal.throwIfAborted();
      const confirmation = operations.get(operationId);
      if (!confirmation) return { status: "not_committed", source, operationId };
      return sameProposalSource(source, confirmation.source)
        ? { status: "committed", confirmation } : { status: "unknown" };
    },
  };
  return { client: new AiClient(transport), persistence };
}
