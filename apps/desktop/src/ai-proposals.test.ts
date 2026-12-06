// @ts-expect-error Vitest runs this in Node without app-wide Node types.
import { spawnSync } from "node:child_process";
// @ts-expect-error See above.
import { existsSync, mkdtempSync, rmSync } from "node:fs";
// @ts-expect-error See above.
import { tmpdir } from "node:os";
// @ts-expect-error See above.
import { join } from "node:path";
// @ts-expect-error See above.
import process from "node:process";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AiClient, GENERATION_TIMEOUT_MS, type AiTransport } from "./ai-client";
import { parseAiDraft, parseAiStatus, readAiError } from "./ai-contract";
import { AiProposalController, type ProposalTarget } from "./ai-controller";
import { createAiMock, mockProposalImport, mockProposalReplay } from "./ai-mock";
import { AiProposalPanel } from "./ai-panel";
import { parseProposalSaveOutcome, PendingRecoveryError, ProposalSaveError, type ProposalPersistence } from "./ai-persistence";
import { renderAiOverview, renderAiPreview } from "./ai-preview";
import { parseImportResult } from "./import-client";
import { FakeDocument, target, tick, type FakeElement } from "./fake-dom.test-support";
import contract from "./fixtures/ai-proposals-contract.json";
import { ProjectController } from "./project-controller";
import { MOCK_ENGINE_BASE, MOCK_SESSION, MockProjectBackend } from "./project-mock";
import { ProjectChrome } from "./project-view";
import { ReviewApiClient } from "./review-client";
import { REVIEW_MATRIX } from "./review-contract";
import { ReviewWorkbench } from "./review-workbench";

const { examples } = contract;
const ready = { status: 200, body: examples.status_ready.answer };
const source = { projectId: "project:one", revision: "v001" };
const success = { status: 200, body: { ...examples.attack_paths.answer, source: { model_id: source.projectId, revision: source.revision } } };
const sourceTarget: ProposalTarget = { ...source, projectName: "Project One", versionLabel: "Version 1" };

function setup(options: { transport?: Partial<AiTransport>; persistence?: ProposalPersistence; enabled?: boolean } = {}) {
  const transport = {
    status: vi.fn<AiTransport["status"]>().mockResolvedValue(ready),
    generate: vi.fn<AiTransport["generate"]>().mockImplementation(async ({ projectId, revision }) => ({
      ...success, body: { ...success.body, source: { model_id: projectId, revision } },
    })),
    ...options.transport,
  };
  const actions = {
    changed: vi.fn(), showSaved: vi.fn().mockResolvedValue(true), reloadCurrent: vi.fn().mockResolvedValue(true),
  };
  const controller = new AiProposalController(actions, options.enabled === false ? undefined : new AiClient(transport), options.persistence);
  controller.setTarget(sourceTarget);
  return { controller, transport, actions };
}

function persistence() {
  return {
    save: vi.fn<ProposalPersistence["save"]>().mockImplementation(async ({ source, operationId }) => ({
      status: "committed", confirmation: { source, operationId, revision: "v002" },
    })),
    lookup: vi.fn<ProposalPersistence["lookup"]>().mockResolvedValue({ status: "unknown" }),
  };
}

function proposalPanel(controller: AiProposalController) {
  const doc = new FakeDocument();
  // FakeDocument does not parse innerHTML. Supply the nodes the panel queries in its template.
  const createElement = doc.createElement.bind(doc);
  const panelNodes = new Map<string, FakeElement>();
  vi.spyOn(doc, "createElement").mockImplementation((tag) => {
    const element = createElement(tag);
    vi.spyOn(element, "querySelector").mockImplementation((selector) => {
      const child = createElement("div");
      panelNodes.set(selector, child);
      element.append(child);
      return child;
    });
    return Object.assign(element, {
      contains: (node: FakeElement | null) => node !== null && element.all().includes(node),
    });
  });
  const panel = new AiProposalPanel(doc.as(), controller);
  return { panel, panelNodes };
}

const flush = () => new Promise<void>((resolve) => setTimeout(resolve, 0));
async function openReady(controller: AiProposalController): Promise<void> {
  controller.openPanel();
  await flush();
  expect(controller.state.availability).toMatchObject({ status: "checked", answer: { ready: true } });
}

afterEach(() => vi.useRealTimers());

describe("AI availability", () => {
  it.each([
    [examples.status_ready.answer, null, true],
    [examples.status_model_missing.answer, "model_missing", false],
    [examples.status_model_not_local.answer, "model_not_local", false],
    [examples.status_not_enabled.answer, "not_enabled", false],
    [{
      ...examples.status_model_missing.answer,
      reason: "ollama_not_running",
      ollama: { ...examples.status_model_missing.answer.ollama, running: false, version: null },
    }, "ollama_not_running", false],
  ])("validates readiness for %j", (payload, reason, ready) => {
    const result = parseAiStatus(payload);
    expect(result).toMatchObject({ ready, reason, model: "qwen3.5:9b" });
    expect(result.setup.length > 0).toBe(!ready);
  });

  it("reads every status answer the engine's contract holds", () => {
    // #303's contract is the source of truth (DL-0084): a reason the engine adds must reach
    // the panel with its setup steps, never as an unreadable answer.
    const statuses = Object.entries(examples).filter(([, fixture]) => fixture.request.path === "/ai/status"
      && fixture.status === 200);
    expect(statuses.map(([name]) => name)).toContain("status_model_unverified");
    for (const [name, fixture] of statuses) {
      const answer = fixture.answer as { ready: boolean; reason: string | null; setup: string[] | null };
      const result = parseAiStatus(answer);
      expect(result, name).toMatchObject({ ready: answer.ready, reason: answer.reason });
      expect(result.setup, name).toEqual(answer.setup ?? []);
    }
  });

  it("accepts disabled status when engine settings are invalid", () => {
    const result = parseAiStatus({
      ...examples.status_not_enabled.answer,
      ollama: { url: null, running: null, version: null },
      model: { name: null, installed: null },
    });
    expect(result).toMatchObject({ ready: false, reason: "not_enabled", model: null });
  });

  it("surfaces unreachable and malformed replies, then rechecks after setup", async () => {
    const { controller, transport } = setup();
    vi.mocked(transport.status).mockRejectedValueOnce(new TypeError("unreachable"))
      .mockResolvedValueOnce({ status: 200, body: { ready: true } })
      .mockResolvedValueOnce({ status: 200, body: examples.status_model_missing.answer });
    controller.openPanel();
    await flush();
    expect(controller.state.availability).toMatchObject({ status: "failed", error: { code: "unreachable" } });
    await controller.recheck();
    expect(controller.state.availability).toMatchObject({ status: "failed", error: { code: "invalid_response" } });
    await controller.recheck();
    expect(controller.state.availability).toMatchObject({ status: "checked", answer: { reason: "model_missing" } });
    await controller.generate();
    expect(transport.generate).not.toHaveBeenCalled();
    await controller.recheck();
    expect(controller.state.availability).toMatchObject({ status: "checked", answer: { ready: true } });
  });

  it("rejects contradictory status, including a ready reply for a non-local model", () => {
    expect(() => parseAiStatus({ ...examples.status_ready.answer, model: { ...examples.status_ready.answer.model, local: false } }))
      .toThrow(/unreadable/);
  });
});

describe("AI generation", () => {
  it("uses the selected source and prevents a duplicate request", async () => {
    const { controller, transport } = setup();
    controller.setTarget({ ...sourceTarget, revision: "v007", versionLabel: "Version 7" });
    await openReady(controller);
    await Promise.all([controller.generate(), controller.generate()]);
    expect(transport.generate).toHaveBeenCalledTimes(1);
    expect(transport.generate).toHaveBeenCalledWith({ ...source, revision: "v007" }, expect.any(AbortSignal));
    expect(controller.state.draft).toMatchObject({
      warnings: examples.attack_paths.answer.warnings, generated_by: examples.attack_paths.answer.generated_by,
    });
  });

  it("rejects inconsistent counts, missing YAML, and invalid provenance", () => {
    expect(() => parseAiDraft({ ...success.body, summary: { ...success.body.summary, attack_paths: 4 } })).toThrow(/unreadable/);
    expect(() => parseAiDraft({ ...success.body, model_text: null })).toThrow(/unreadable/);
    expect(() => parseAiDraft({ ...success.body, generated_by: { ...success.body.generated_by, digest: "unknown" } }))
      .toThrow(/unreadable/);
  });

  it("keeps the selected revision when generation fails and allows retry", async () => {
    const { controller, transport } = setup();
    await openReady(controller);
    vi.mocked(transport.generate).mockResolvedValueOnce({ status: 200, body: { model_text: "not a full answer" } });
    await controller.generate();
    expect(controller.state.message).toContain("unreadable");
    expect(controller.state.draft).toBeUndefined();
    await controller.generate();
    expect(controller.state.draft?.paths).toHaveLength(2);
  });

  it("maps all recorded engine errors and both timeout forms", async () => {
    const transport = {
      status: vi.fn().mockResolvedValue(ready),
      generate: vi.fn<AiTransport["generate"]>(),
    };
    const client = new AiClient(transport);
    const cases = Object.entries(examples).filter(([, fixture]) => fixture.status !== 200)
      .map(([, fixture]) => fixture as { status: number; answer: { error: { code: string } } });
    cases.push({ status: 504, answer: { error: { code: "generation_timeout" } } });
    cases.push({ status: 500, answer: { error: { code: "internal_error" } } });
    for (const fixture of cases) {
      transport.generate.mockResolvedValueOnce({ status: fixture.status, body: { error: { message: "private details", ...fixture.answer.error } } });
      await expect(client.generate(source, new AbortController().signal)).rejects.toMatchObject({ code: fixture.answer.error.code });
    }
  });

  it("offers size guidance for a generation failure without displaying engine diagnostics", async () => {
    const { controller, transport } = setup();
    await openReady(controller);
    vi.mocked(transport.generate).mockResolvedValueOnce({
      status: examples.error_generation_failed.status,
      body: { error: { code: "generation_failed", message: "Private model text", problems: ["Private detail"] } },
    });
    await controller.generate();
    expect(controller.state.message).toMatch(/could not produce a usable draft.*smaller import/i);
    expect(controller.state.message).not.toMatch(/private|try generating again/i);
    expect(controller.state.target?.revision).toBe(source.revision);
    expect(controller.state.draft).toBeUndefined();
    await controller.generate();
    expect(controller.state.draft?.paths).toHaveLength(2);
  });

  it.each(["future_reason", null, 42])("keeps ordinary failure guidance for optional reason %j", (reason) => {
    const { status, answer } = examples.error_generation_failed;
    const error = readAiError(status, { error: { ...answer.error, reason } });
    expect(error).toMatchObject({ code: "generation_failed", message: readAiError(status, answer).message });
    expect(error.reason).toBe(typeof reason === "string" ? reason : undefined);
  });

  it("validates the status and code even when the response contains a context-full reason", () => {
    const { status, answer } = examples.error_context_full;
    expect(readAiError(status, answer)).toMatchObject({ code: "generation_failed", reason: "context_full" });
    expect(() => readAiError(500, answer)).toThrow(/unreadable/);
    const busy = { error: { ...answer.error, code: "busy" } };
    expect(readAiError(503, busy).message).toMatch(/still generating another draft/);
  });

  it("explains the fixed context limit and allows an explicit retry on the same revision", async () => {
    const { controller, transport } = setup();
    const { panel, panelNodes } = proposalPanel(controller);
    const footer = panelNodes.get(".ai-panel-actions")!;
    const status = panelNodes.get(".ai-status")!;
    const contextFull = examples.error_context_full;
    vi.mocked(transport.generate).mockResolvedValueOnce({ status: contextFull.status, body: contextFull.answer });
    await openReady(controller);
    panel.render(controller.state);
    expect(footer.innerHTML).toContain("Generate Proposals");

    await controller.generate();
    panel.render(controller.state);
    expect(status.textContent).toMatch(/fixed AI context limit of 8,192 tokens/i);
    expect(status.textContent).toContain("Import a smaller threat model");
    expect(status.textContent).not.toContain("Ollama refused");
    expect(footer.innerHTML).toContain('class="review-secondary" data-ai-action="generate">Retry Generation');
    expect(controller.state.draft).toBeUndefined();

    controller.dismiss();
    controller.openPanel();
    await controller.recheck();
    expect(transport.generate).toHaveBeenCalledTimes(1);
    expect(controller.state.message).toBe(status.textContent);

    controller.setTarget({ ...sourceTarget, revision: "v002" });
    await openReady(controller);
    panel.render(controller.state);
    expect(footer.innerHTML).toContain("Generate Proposals");
    expect(status.textContent).toBe("");

    controller.setTarget(sourceTarget);
    await openReady(controller);
    panel.render(controller.state);
    expect(status.textContent).toMatch(/context limit/);
    expect(footer.innerHTML).toContain("Retry Generation");
    (panel.element as unknown as FakeElement).dispatch("click", target({ "data-ai-action": "generate" }));
    await flush();
    expect(transport.generate).toHaveBeenCalledTimes(2);
    expect(transport.generate).toHaveBeenLastCalledWith(source, expect.any(AbortSignal));
    expect(controller.state.draft?.paths).toHaveLength(2);
    expect(controller.state.message).toBeUndefined();
  });

  it("keeps generating while review edits block saving, including with the panel closed", async () => {
    const saves = persistence();
    const { controller, transport } = setup({ persistence: saves });
    let deliver!: (answer: typeof success) => void;
    vi.mocked(transport.generate).mockImplementationOnce(() => new Promise((resolve) => { deliver = resolve; }));
    await openReady(controller);
    const generation = controller.generate();
    const [, signal] = vi.mocked(transport.generate).mock.calls[0];
    controller.setTarget({ ...sourceTarget, saveBlocked: "Save or discard your review changes before saving proposals." });
    controller.dismiss();
    expect(signal.aborted).toBe(false);
    expect(controller.state.working).toBe("generate");
    deliver(success);
    await generation;
    controller.openPanel();
    expect(controller.state.draft?.paths).toHaveLength(2);
    await controller.save();
    expect(saves.save).not.toHaveBeenCalled();
    controller.setTarget(sourceTarget);
    await controller.save();
    expect(saves.save).toHaveBeenCalledOnce();
  });

  it("labels revision invalidation without reporting that Stop was pressed", async () => {
    const { controller, transport } = setup();
    vi.mocked(transport.generate).mockImplementationOnce(() => new Promise(() => {}));
    await openReady(controller);
    const generation = controller.generate();
    controller.setTarget({ ...sourceTarget, revision: "v002" });
    await generation;
    expect(controller.state.message).toContain("project version changed");
    expect(controller.state.message).not.toContain("Stopped waiting");
    expect(vi.mocked(transport.generate).mock.calls[0][1].aborted).toBe(true);
  });

  it("preserves the destination draft when switching versions during generation", async () => {
    const { controller, transport } = setup();
    await openReady(controller);
    await controller.generate();
    const destinationDraft = controller.state.draft;
    expect(destinationDraft?.paths).toHaveLength(2);

    controller.setTarget({ ...sourceTarget, revision: "v002", versionLabel: "Version 2" });
    await openReady(controller);
    vi.mocked(transport.generate).mockImplementationOnce(() => new Promise(() => {}));
    const generation = controller.generate();

    controller.setTarget(sourceTarget);
    await generation;
    expect(vi.mocked(transport.generate).mock.calls[1][1].aborted).toBe(true);
    controller.openPanel();
    expect(controller.state.draft).toBe(destinationDraft);
  });

  it("times out, signals cancellation, and supports retry", async () => {
    const { controller, transport } = setup();
    await openReady(controller);
    vi.useFakeTimers();
    vi.mocked(transport.generate).mockImplementationOnce(() => new Promise(() => {}));
    const timed = controller.generate();
    await vi.advanceTimersByTimeAsync(GENERATION_TIMEOUT_MS);
    await timed;
    expect(vi.mocked(transport.generate).mock.calls[0][1].aborted).toBe(true);
    expect(controller.state.message).toContain("may still be working");
    await controller.generate();
    expect(controller.state.draft?.paths).toHaveLength(2);
  });

  it("stops waiting and ignores a late reply before or after retry", async () => {
    let resolveLate!: (value: typeof success) => void;
    const { controller, transport } = setup();
    vi.mocked(transport.generate).mockImplementationOnce(() => new Promise((resolve) => { resolveLate = resolve; }));
    await openReady(controller);
    const pending = controller.generate();
    controller.cancelGeneration();
    expect(controller.state.message).toContain("engine may still be generating");
    expect(vi.mocked(transport.generate).mock.calls[0][1].aborted).toBe(true);
    await pending;
    await controller.generate();
    const draft = controller.state.draft;
    resolveLate(success);
    await flush();
    expect(controller.state.draft).toBe(draft);
  });

  it.each([{ projectId: "project:two", revision: "v001" }, { projectId: "project:one", revision: "v002" }])(
    "ignores late generation when switching to %j",
    async (next) => {
      let resolveLate!: (value: typeof success) => void;
      const { controller, transport } = setup();
      vi.mocked(transport.generate).mockImplementationOnce(() => new Promise((resolve) => { resolveLate = resolve; }));
      await openReady(controller);
      const pending = controller.generate();
      controller.setTarget({ ...sourceTarget, ...next });
      resolveLate(success);
      await pending;
      expect(controller.state).toMatchObject({ open: false, target: next });
      expect(controller.state.draft).toBeUndefined();
      controller.setTarget(sourceTarget);
      expect(controller.state.draft).toBeUndefined();
    },
  );

  it("disables generation when production has no approved transport", async () => {
    const { controller, transport } = setup({ enabled: false });
    controller.openPanel();
    await controller.recheck();
    await controller.generate();
    expect(controller.state).toMatchObject({ open: true, generationAvailable: false, persistenceAvailable: false });
    expect(transport.status).not.toHaveBeenCalled();
    expect(transport.generate).not.toHaveBeenCalled();
  });
});

describe("proposal preview", () => {
  const chrome = [
    process.env.CHROME_PATH,
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ].find((path) => path && existsSync(path));

  it.skipIf(!chrome && !process.env.CI)("shows proposed status and counts as text", () => {
    if (!chrome) throw new Error("Set CHROME_PATH to run the proposal overview check");
    const markup = encodeURIComponent(renderAiOverview(parseAiDraft(success.body)).value);
    const page = `<!doctype html><body><script>
      const overview = document.createElement("template");
      overview.innerHTML = decodeURIComponent(${JSON.stringify(markup)});
      document.body.textContent = overview.content.textContent;
    </script></body>`;
    const profile = mkdtempSync(join(tmpdir(), "tmodel-ai-overview-"));
    try {
      const result = spawnSync(chrome, [
        "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
        ...(process.platform === "linux" ? ["--no-sandbox"] : []),
        `--user-data-dir=${profile}`, "--dump-dom", `data:text/html;charset=utf-8,${encodeURIComponent(page)}`,
      ], { encoding: "utf8", timeout: 20_000 });
      if (result.status !== 0) throw new Error(`Chrome failed: ${result.error ?? result.stderr}`);
      for (const field of ["AI-proposed", "2 paths", "2 threats", "4 steps"]) expect(result.stdout).toContain(field);
    } finally {
      rmSync(profile, { recursive: true, force: true });
    }
  }, 25_000);

  it("shows returned fields, proposed status and provenance, while escaping untrusted text", () => {
    const input = structuredClone(success.body);
    input.paths[0].name = '<img src=x onerror="alert(1)">';
    const draft = parseAiDraft(input);
    const rendered = renderAiPreview(draft).value;
    for (const field of ["Denial of service through the TLS library",
      "The service stops answering its clients", "Open many connections at once", "CWE-770", "CAPEC-125",
      "Generation warnings", "qwen3.5:9b", "56671c2ab938", "&lt;img"]) expect(rendered).toContain(field);
    expect(rendered).toContain("<summary>Model Details</summary>");
    expect(rendered).toContain(draft.generated_by.prompt);
    expect(rendered).toContain(`data-path-id="${draft.paths[0].id}"`);
    expect(rendered).toContain(`data-step-id="${draft.paths[0].steps[0].id}"`);
    expect(rendered).not.toContain("<img");
    expect(rendered).not.toContain("parties:");
  });

  it("omits absent or unsupported optional fields and uses the threat ID as a fallback", () => {
    const input = structuredClone(success.body);
    Object.assign(input.paths[0], { threat_name: {}, damage: null });
    Object.assign(input.paths[0].steps[0], { component: undefined, weakness: 770, capec: [] });
    const rendered = renderAiPreview(parseAiDraft(input)).value;
    expect(rendered).toContain(input.paths[0].threat);
    expect(rendered).not.toContain("undefined");
    expect(rendered).not.toContain("[object Object]");
  });
});

describe("proposal persistence", () => {
  it("keeps the draft if a save is refused and reloads views after a confirmed retry", async () => {
    const store = persistence();
    store.save.mockRejectedValueOnce(new ProposalSaveError("refused", "The save was refused."));
    const { controller, actions } = setup({ persistence: store });
    await openReady(controller);
    await controller.generate();
    const draft = controller.state.draft!;
    await controller.save();
    expect(controller.state.draft).toBe(draft);
    expect(controller.state.message).toContain("refused");
    expect(actions.showSaved).not.toHaveBeenCalled();
    await controller.save();
    expect(store.save).toHaveBeenLastCalledWith(expect.objectContaining({ source, modelText: draft.model_text }), expect.any(AbortSignal));
    expect(actions.showSaved).toHaveBeenCalledWith(source, "v002", draft.paths);
  });

  it("preserves the draft and blocks retry after a revision conflict", async () => {
    const store = persistence();
    store.save.mockRejectedValue(new ProposalSaveError("conflict", ""));
    const { controller } = setup({ persistence: store });
    await openReady(controller);
    await controller.generate();
    await controller.save();
    await controller.save();
    expect(controller.state).toMatchObject({ conflict: true, draft: { paths: expect.any(Array) } });
    expect(store.save).toHaveBeenCalledTimes(1);
  });

  it.each(["v001", "v002"])("invalidates the conflicted draft after loading current revision %s", async (revision) => {
    const store = persistence();
    store.save.mockRejectedValue(new ProposalSaveError("conflict", ""));
    const { controller, actions, transport } = setup({ persistence: store });
    const other = { ...sourceTarget, projectId: "project:other" };
    controller.restorePending(other, "other-operation");
    await openReady(controller);
    await controller.generate();
    await controller.save();
    actions.reloadCurrent.mockResolvedValueOnce(false).mockImplementationOnce(async () => {
      controller.setTarget({ ...sourceTarget, revision });
      return true;
    });
    await controller.reloadCurrent();
    expect(controller.state.conflict).toBe(true);
    await controller.reloadCurrent();
    expect(actions.reloadCurrent).toHaveBeenCalledWith(source);
    expect(controller.state.draft).toBeUndefined();
    await openReady(controller);
    await controller.generate();
    expect(transport.generate).toHaveBeenLastCalledWith({ ...source, revision }, expect.any(AbortSignal));
    expect(store.save).toHaveBeenCalledTimes(1);
    controller.setTarget({ ...sourceTarget, blocked: "Historical version" });
    if (revision !== source.revision) {
      expect(controller.state.draft).toBeUndefined();
      expect(controller.state.conflict).toBeUndefined();
    }
    controller.setTarget(other);
    expect(controller.state.uncertain).toBe("other-operation");
  });

  it.each([
    ["v001", "v002", "committed"], ["v001", "v0002", "unknown"],
    ["v001", "v003", "unknown"], ["v998", "v999", "committed"],
    ["v999", "v1000", "committed"], ["v999", "v01000", "unknown"],
    ["v0001", "v002", "unknown"], ["v000", "v001", "unknown"], ["v001", null, "unknown"],
  ])("requires the canonical successor of %s for a receipt naming %s", (revision, saved, outcome) => {
    const parent = { ...source, revision };
    const operationId = "00000000-0000-4000-8000-000000000001";
    expect(parseProposalSaveOutcome({ status: "committed", confirmation: { source: parent, operationId, revision: saved } },
      parent, operationId).status).toBe(outcome);
  });

  it("keeps a malformed commit receipt pending and resolves it by authentic lookup", async () => {
    const store = { ...persistence(), finish: vi.fn().mockResolvedValue(undefined) };
    store.save.mockImplementationOnce(async ({ operationId }) =>
      ({ status: "committed", confirmation: { source, operationId, revision: "v0002" } }));
    const { controller, actions } = setup({ persistence: store });
    await openReady(controller);
    await controller.generate();
    await controller.save();
    const operationId = store.save.mock.calls[0][0].operationId;
    expect(controller.state.uncertain).toBe(operationId);
    expect(actions.showSaved).not.toHaveBeenCalled();
    expect(store.finish).not.toHaveBeenCalled();
    await controller.save();
    expect(store.save).toHaveBeenCalledTimes(1);
    store.lookup.mockResolvedValueOnce({ status: "committed", confirmation: { source, operationId, revision: "v002" } });
    await controller.checkSave();
    expect(store.lookup).toHaveBeenCalledExactlyOnceWith(source, operationId, expect.any(AbortSignal));
    expect(actions.showSaved).toHaveBeenCalledExactlyOnceWith(source, "v002", expect.any(Array));
    expect(store.finish).toHaveBeenCalledExactlyOnceWith(source, operationId);
  });

  it("reconciles an uncertain save using the same operation ID and verifies the response identity", async () => {
    const store = persistence();
    store.save.mockRejectedValueOnce(new Error("connection closed"));
    const { controller, actions } = setup({ persistence: store });
    await openReady(controller);
    await controller.generate();
    await controller.save();
    const operationId = store.save.mock.calls[0][0].operationId;
    const confirmation = { source, operationId, revision: "v002" };
    store.lookup.mockResolvedValueOnce({ status: "committed", confirmation: { ...confirmation, source: { ...source, projectId: "other" } } })
      .mockResolvedValueOnce({ status: "committed", confirmation });
    await controller.save();
    expect(controller.state.uncertain).toBe(operationId);
    expect(store.save).toHaveBeenCalledTimes(1);
    await controller.checkSave();
    expect(actions.showSaved).not.toHaveBeenCalled();
    await controller.checkSave();
    expect(store.lookup).toHaveBeenCalledWith(source, operationId, expect.any(AbortSignal));
    expect(actions.showSaved).toHaveBeenCalledWith(source, "v002", expect.any(Array));
  });

  it("treats an aborted save as uncertain and ignores it in the next project", async () => {
    const store = persistence();
    let resolveLate!: (response: unknown) => void;
    store.save.mockImplementationOnce(() => new Promise((resolve) => { resolveLate = resolve; }));
    const { controller, actions } = setup({ persistence: store });
    await openReady(controller);
    await controller.generate();
    const draft = controller.state.draft;
    const pending = controller.save();
    const operationId = store.save.mock.calls[0][0].operationId;
    controller.setTarget({ ...sourceTarget, projectId: "project:two" });
    resolveLate({ status: "committed", confirmation: { source, operationId, revision: "v002" } });
    await pending;
    expect(controller.state.draft).toBeUndefined();
    expect(actions.showSaved).not.toHaveBeenCalled();
    controller.setTarget({ ...sourceTarget, blocked: "This is a historical version." });
    controller.openPanel();
    expect(controller.state).toMatchObject({ open: true, draft, uncertain: operationId });
    await controller.save();
    expect(store.save).toHaveBeenCalledTimes(1);
  });

  it("retries opening a confirmed version without sending a second save", async () => {
    const store = persistence();
    const { controller, actions } = setup({ persistence: store });
    actions.showSaved.mockRejectedValueOnce(new Error("could not load versions"));
    await openReady(controller);
    await controller.generate();
    await controller.save();
    expect(controller.state.message).toContain("save was confirmed");
    expect(controller.state.draft).toBeDefined();
    await controller.openSaved();
    expect(store.save).toHaveBeenCalledTimes(1);
    expect(actions.showSaved).toHaveBeenCalledTimes(2);
  });

  it("never moves a draft to another project or revision", async () => {
    const store = persistence();
    const { controller } = setup({ persistence: store });
    await openReady(controller);
    await controller.generate();
    const original = controller.state.draft;
    for (const next of [{ ...sourceTarget, projectId: "project:two" }, { ...sourceTarget, revision: "v002" }]) {
      controller.setTarget(next);
      await openReady(controller);
      await controller.save();
      expect(controller.state.draft).toBeUndefined();
    }
    expect(store.save).not.toHaveBeenCalled();
    controller.setTarget(sourceTarget);
    controller.openPanel();
    expect(controller.state.draft).toBe(original);
  });

  it("has no persistence fallback when a client is available on its own", async () => {
    const { controller, actions } = setup();
    await openReady(controller);
    await controller.generate();
    await controller.save();
    expect(controller.state).toMatchObject({ persistenceAvailable: false, draft: { paths: expect.any(Array) } });
    expect(actions.showSaved).not.toHaveBeenCalled();
  });
});

function projectHarness(backend: MockProjectBackend) {
  const doc = new FakeDocument();
  const showModel = vi.fn().mockResolvedValue(undefined);
  const activate = vi.fn();
  const chrome = new ProjectChrome(doc.createElement("main").as(), [], {
    selectVersion: vi.fn(), navigate: vi.fn(), close: vi.fn(), retry: vi.fn(), startProject: vi.fn(),
  }, doc.as());
  const client = new ReviewApiClient(MOCK_SESSION, MOCK_ENGINE_BASE, backend.fetch);
  const project = new ProjectController(backend.workspace, client, chrome, {
    showModel, activate, currentView: () => undefined, reopenExample: vi.fn(), enterWorkspace: vi.fn(),
  });
  const workbench = new ReviewWorkbench(client, project, doc.as());
  project.attach(workbench);
  return { project, workbench, showModel, client, chrome };
}

describe("existing workspace and Review & Edit", () => {
  it("replays the exact imported source, appends a version and reloads all provider data with real path IDs", async () => {
    const backend = new MockProjectBackend({ proposals: mockProposalReplay });
    const { project, showModel, workbench } = projectHarness(backend);
    const result = await mockProposalImport({ sbom: { name: "sbom.json", base64: "e30=" }, scan: null, platform: null });
    const imported = parseImportResult(result.body);
    await project.createProject({ kind: "model-text", name: imported.suggested_name, text: imported.model_text });
    const base = project.target()!;
    const source = { projectId: base.projectId, revision: base.version.id };
    expect(backend.proposalModel(source)).toBe(examples.attack_paths.request.body.model_text);
    const mock = createAiMock(backend);
    const mockDraft = await mock.client.generate(source, new AbortController().signal);
    expect(mockDraft.model_text).toBe(examples.attack_paths.answer.model_text);
    const requests = backend.requests.length;
    const refresh = vi.fn(async (_source, revision: string) => project.openProposalVersion(source, revision));
    const controller = new AiProposalController({ changed: vi.fn(), showSaved: refresh }, mock.client, mock.persistence, true);
    project.attachProposals({ update: (target) => controller.setTarget(target), isSaving: () => controller.isSaving });
    controller.setTarget({ ...source, projectName: base.projectName, versionLabel: "Version 1" });
    await openReady(controller);
    await controller.generate();
    await controller.save();
    const saved = project.target()!;
    const ids = mockDraft.paths.map((path) => path.id);
    expect(refresh).toHaveBeenCalledWith(source, "v002", mockDraft.paths);
    expect((await backend.workspace.listVersions(source.projectId)).versions.map((version) => version.id)).toEqual(["v001", "v002"]);
    expect(backend.requests.slice(requests).map((request) => request.path)).toEqual(
      expect.arrayContaining(["/workspace/models", "/workspace/versions", "/reviews/refresh"]),
    );
    expect(saved.version.id).toBe("v002");
    expect(saved.report.attackPaths.map((path) => path.id)).toEqual(ids);
    expect(saved.views.graph.nodes.some((node) => node.id === ids[0])).toBe(true);
    expect(saved.views.attackPaths).toHaveLength(2);
    expect(saved.views.attackPaths.every((response) => response.paths.every((path) => !path.review.reviewed))).toBe(true);
    expect((await project.calculateRisk(showModel.mock.lastCall?.[0].file, REVIEW_MATRIX))?.assessments ?? []).toEqual(saved.views.risk.assessments);
    const path = mockDraft.paths[1];
    const savedSource = { projectId: source.projectId, revision: saved.version.id };
    expect(project.selectSavedProposal(source, [path])).toBeUndefined();
    expect(project.selectSavedProposal(savedSource, [{ ...path, threat: mockDraft.paths[0].threat }])).toBeUndefined();
    expect(project.selectSavedProposal(savedSource, [{ ...path, steps: [...path.steps].reverse() }])).toBeUndefined();
    expect(project.selectSavedProposal(savedSource, [path])).toBe(path.id);
    project.navigate("review");
    await tick();
    const entry = saved.views.reviewTargets.routes.find(({ threat_id }) => threat_id === path.threat)!;
    expect(backend.requests.filter((request) => request.path === "/reviews/context").map(({ body }) => body)).toEqual([{
      model_id: source.projectId, revision: "v002", threat_id: path.threat, route_id: entry.route.id, matrix: REVIEW_MATRIX,
    }]);
    expect(workbench.element.querySelector(".review-body")?.innerHTML).toContain("attack-paths/v2");
    await expect(mock.persistence.save({ source, operationId: "another-save", modelText: mockDraft.model_text }, new AbortController().signal))
      .rejects.toMatchObject({ code: "conflict" });
  });

  it("loads fresh views after an explicit conflict reload of the same label", async () => {
    const backend = new MockProjectBackend();
    const { project, client, showModel } = projectHarness(backend);
    await project.openProject();
    const first = project.target()!;
    const refresh = vi.spyOn(client, "refreshModel");
    await project.viewVersion(first.version.id);
    expect(refresh).not.toHaveBeenCalled();
    expect(await project.refreshVersions(true, true)).toBeDefined();
    expect(refresh).toHaveBeenCalledExactlyOnceWith({
      model_id: first.projectId, revision: first.version.id, matrix: REVIEW_MATRIX,
    }, expect.any(AbortSignal));
    const refreshed = project.target()!;
    for (const key of ["graph", "attackPaths", "risk", "reviewTargets", "reportInput"] as const) {
      expect(refreshed.views[key]).not.toBe(first.views[key]);
    }
    expect(showModel).toHaveBeenCalledTimes(2);
  });

  it("aborts a superseded version list and applies only the newer result", async () => {
    const backend = new MockProjectBackend();
    const { project } = projectHarness(backend);
    await project.openProject();
    const prior = project.openProjectVersions!;
    let release!: () => void;
    const list = vi.spyOn(backend.workspace, "listVersions").mockImplementationOnce(async () => {
      await new Promise<void>((resolve) => { release = resolve; });
      return prior;
    });
    const obsolete = project.refreshVersions();
    const signal = list.mock.calls[0][1]!;
    backend.addVersionElsewhere(prior.project.id);
    await project.refreshVersions(true);
    expect(signal.aborted).toBe(true);
    release();
    expect(await obsolete).toBeUndefined();
    expect(project.target()?.version.id).toBe("v002");
  });

  it("lets the proposal handoff activate review without scrolling to the form", async () => {
    const { project, workbench } = projectHarness(new MockProjectBackend());
    await project.openProject();
    const focus = vi.spyOn(workbench, "focus");
    project.navigate("review", { focusReview: false });
    expect(focus).not.toHaveBeenCalled();
    project.navigate("review");
    expect(focus).toHaveBeenCalledOnce();
  });

  it("keeps unsaved review drafts and blocks suggestions for historical revisions, files, and examples", async () => {
    const backend = new MockProjectBackend();
    const { project, workbench, chrome } = projectHarness(backend);
    const updates = vi.fn();
    project.attachProposals({ update: updates, isSaving: () => false });
    await project.openProject();
    const first = project.target()!;
    workbench.pathChanged("path:a");
    project.showReview();
    await tick();
    workbench.handleInput(target({ "data-review-field": "rationale", "data-target": "assertion:path" }, { value: "Unsubmitted review" }));
    expect(updates.mock.lastCall?.[0].saveBlocked).toMatch(/review changes/);
    expect(updates.mock.lastCall?.[0].blocked).toBeUndefined();
    expect(workbench.unsavedForProject(first.projectId)).toBe(1);
    backend.addVersionElsewhere(first.projectId);
    await project.refreshVersions();
    expect(updates.mock.lastCall?.[0].blocked).toMatch(/current version/);
    await project.openThreatModel();
    expect(updates.mock.lastCall?.[0].blocked).toMatch(/editable project/);
    project.close();
    expect(updates.mock.lastCall?.[0]).toBeUndefined();
    expect(workbench.unsavedEverywhere).toBe(1);
    expect((chrome.bar as unknown as FakeElement).hidden).toBe(true);
  });
});

describe("durable proposal recovery", () => {
  it("restores a committed operation without an in-memory draft and clears it only after opening its exact revision", async () => {
    const operations = { ...persistence(), finish: vi.fn().mockResolvedValue(undefined) };
    const { controller, actions } = setup({ persistence: operations });
    const operationId = "00000000-0000-4000-8000-000000000001";
    operations.lookup.mockResolvedValue({ status: "committed", confirmation: { source, operationId, revision: "v002" } });
    actions.showSaved.mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    controller.restorePending(source, operationId);
    controller.setTarget({ ...sourceTarget, blocked: "Historical version." });
    controller.openPanel();
    await controller.save();
    await controller.checkSave();
    expect(operations.lookup).toHaveBeenCalledExactlyOnceWith(source, operationId, expect.any(AbortSignal));
    expect(actions.showSaved).toHaveBeenCalledExactlyOnceWith(source, "v002", []);
    expect(controller.state.saved?.revision).toBe("v002");
    expect(operations.finish).not.toHaveBeenCalled();
    await controller.openSaved();
    expect(operations.finish).toHaveBeenCalledExactlyOnceWith(source, operationId);
    expect(operations.save).not.toHaveBeenCalled();
  });

  it("requires confirmation and authoritative refresh before forgetting an unavailable save", async () => {
    const pending = { ...source, operationId: crypto.randomUUID() };
    const saves = { ...persistence(), forget: vi.fn().mockResolvedValue(undefined) };
    const { actions, controller, transport } = setup({ persistence: saves });
    const { panel, panelNodes } = proposalPanel(controller);
    actions.changed.mockImplementation((state) => panel.render(state));
    controller.restorePending(source, pending.operationId);
    controller.openPanel();
    saves.lookup.mockRejectedValueOnce(new PendingRecoveryError("temporary"));
    await controller.checkSave();
    expect(controller.state.recoveryProblem?.canForget).toBe(false);
    expect(saves.forget).not.toHaveBeenCalled();
    saves.lookup.mockRejectedValueOnce(new PendingRecoveryError("identity_changed"));
    await controller.checkSave();
    const click = (action: string) => (panel.element as unknown as FakeElement)
      .dispatch("click", target({ "data-ai-action": action }));
    click("forget");
    expect(panelNodes.get(".ai-panel-content")!.innerHTML).toContain("original outcome will remain unknown");
    click("cancel-forget");
    expect(saves.forget).not.toHaveBeenCalled();
    click("forget");
    actions.reloadCurrent.mockResolvedValueOnce(false);
    click("confirm-forget");
    await flush();
    expect(saves.forget).not.toHaveBeenCalled();
    expect(controller.state.uncertain).toBe(pending.operationId);
    click("forget");
    click("confirm-forget");
    await flush();
    expect(actions.reloadCurrent).toHaveBeenCalledWith(expect.objectContaining(source));
    expect(saves.forget).toHaveBeenCalledWith(pending);
    expect(controller.state.uncertain).toBeUndefined();
    expect(controller.state.draft).toBeUndefined();
    expect(saves.save).not.toHaveBeenCalled();
    expect(transport.generate).not.toHaveBeenCalled();
  });

  it("keeps a mismatched lookup pending and releases a correlated definitive non-commit only for its own project", async () => {
    const operations = { ...persistence(), finish: vi.fn().mockResolvedValue(undefined) };
    const { controller } = setup({ persistence: operations });
    const operationId = "00000000-0000-4000-8000-000000000001";
    controller.restorePending(source, operationId);
    controller.setTarget({ ...sourceTarget, projectId: "project:other" });
    controller.openPanel();
    await controller.checkSave();
    expect(operations.lookup).not.toHaveBeenCalled();
    controller.setTarget(sourceTarget);
    controller.openPanel();
    operations.lookup.mockResolvedValueOnce({ status: "not_committed", source, operationId: "wrong" })
      .mockResolvedValueOnce({ status: "not_committed", source, operationId });
    await controller.checkSave();
    expect(controller.state.uncertain).toBe(operationId);
    expect(operations.finish).not.toHaveBeenCalled();
    await controller.checkSave();
    expect(operations.finish).toHaveBeenCalledExactlyOnceWith(source, operationId);
    expect(controller.state.uncertain).toBeUndefined();
    expect(operations.save).not.toHaveBeenCalled();
  });
});
