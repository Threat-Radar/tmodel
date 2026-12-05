import { afterEach, describe, expect, it, vi } from "vitest";
import { AiClient, GENERATION_TIMEOUT_MS } from "./ai-client";
import { nativeAiAdapters, productionAiAdapters } from "./ai-native";
import { nativeProjectRequest } from "./project-host";
import { ProposalSaveError } from "./ai-persistence";
import contract from "./fixtures/ai-proposals-contract.json";
import projectContract from "../../../engine/examples/ai-proposals/project-contract.json";

const invoke = vi.hoisted(() => vi.fn());
const close = vi.hoisted(() => vi.fn(async (_id: number) => {}));
vi.mock("@tauri-apps/api/core", () => ({
  invoke,
  Resource: class {
    constructor(readonly rid: number) {}
    close() { return close(this.rid); }
  },
}));

const source = { projectId: `project:${"a".repeat(32)}`, revision: "v007" };
const ready = { status: 200, body: contract.examples.status_ready.answer };
const draft = { status: 200, body: { ...contract.examples.attack_paths.answer, source: { model_id: source.projectId, revision: source.revision } } };
const saveRequest = { source, modelText: draft.body.model_text, operationId: "operation-1" };
const receipt = {
  status: "committed",
  confirmation: { source, operationId: saveRequest.operationId, revision: "v008" },
};

function setup() {
  const commands = {
    open: vi.fn<Parameters<typeof nativeAiAdapters>[0]["open"]>()
      .mockResolvedValueOnce(11).mockResolvedValueOnce(12).mockResolvedValueOnce(13).mockResolvedValueOnce(14),
    status: vi.fn().mockResolvedValue(ready),
    generate: vi.fn().mockResolvedValue(draft),
    save: vi.fn().mockResolvedValue(receipt),
    lookup: vi.fn().mockResolvedValue(receipt),
  };
  return { commands, ...nativeAiAdapters(commands) };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}

afterEach(() => {
  close.mockClear();
  invoke.mockReset();
  vi.useRealTimers();
});

describe("gated native AI adapters", () => {
  it("opens a separate resource for each operation and keeps source and receipt identity intact", async () => {
    const { commands, transport, persistence } = setup();
    const { signal } = new AbortController();

    await expect(transport.status(signal)).resolves.toBe(ready);
    await expect(transport.generate(source, signal)).resolves.toBe(draft);
    await expect(persistence.save(saveRequest, signal)).resolves.toBe(receipt);
    await expect(persistence.lookup(source, saveRequest.operationId, signal)).resolves.toBe(receipt);

    expect(commands.open.mock.calls).toEqual([["status"], ["generate"], ["save"], ["lookup"]]);
    expect(commands.status).toHaveBeenCalledExactlyOnceWith(11);
    expect(commands.generate).toHaveBeenCalledExactlyOnceWith(12, source);
    expect(commands.save).toHaveBeenCalledExactlyOnceWith(13, saveRequest);
    expect(commands.lookup).toHaveBeenCalledExactlyOnceWith(14, source, saveRequest.operationId);
    expect(close.mock.calls).toEqual([[11], [12], [13], [14]]);
  });

  it("withholds the source and draft when the host refuses ownership", async () => {
    const { commands, transport, persistence } = setup();
    const { signal } = new AbortController();
    commands.open.mockReset().mockRejectedValue("unverified_engine");

    await expect(transport.generate(source, signal)).rejects.toBe("unverified_engine");
    const refused = persistence.save(saveRequest, signal);
    await expect(refused).rejects.toBeInstanceOf(ProposalSaveError);
    await expect(refused).rejects.toMatchObject({
      code: "before_dispatch",
      message: "Could not open a verified connection to save this draft.",
    });

    expect(commands.open.mock.calls).toEqual([["generate"], ["save"]]);
    expect(commands.generate).not.toHaveBeenCalled();
    expect(commands.save).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
  });

  it("keeps a failed save response uncertain once the request was sent", async () => {
    const { commands, persistence } = setup();
    const lostReply = new Error("connection closed");
    commands.save.mockRejectedValueOnce(lostReply);

    await expect(persistence.save(saveRequest, new AbortController().signal)).rejects.toBe(lostReply);
    expect(commands.save).toHaveBeenCalledExactlyOnceWith(11, saveRequest);
    expect(close).toHaveBeenCalledExactlyOnceWith(11);
  });

  it("closes a late resource without sending a request after cancellation", async () => {
    const { commands, transport } = setup();
    const controller = new AbortController();
    const verification = deferred<number>();
    commands.open.mockReset().mockReturnValue(verification.promise);

    const pending = transport.generate(source, controller.signal);
    await vi.waitFor(() => expect(commands.open).toHaveBeenCalledWith("generate"));
    controller.abort();
    verification.resolve(24);

    await expect(pending).rejects.toBe(controller.signal.reason);
    expect(commands.generate).not.toHaveBeenCalled();
    expect(close).toHaveBeenCalledExactlyOnceWith(24);
  });

  it("keeps cancellation as the result when closing an active socket rejects the request", async () => {
    const { commands, transport } = setup();
    const controller = new AbortController();
    const answer = deferred<typeof draft>();
    commands.generate.mockReturnValue(answer.promise);

    const pending = transport.generate(source, controller.signal);
    await vi.waitFor(() => expect(commands.generate).toHaveBeenCalledWith(11, source));
    controller.abort();
    expect(close).toHaveBeenCalledExactlyOnceWith(11);
    answer.reject(new Error("socket closed"));

    await expect(pending).rejects.toBe(controller.signal.reason);
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("closes an in-flight generation at five minutes and discards its late answer", async () => {
    const { commands, transport } = setup();
    const client = new AiClient(transport);
    const started = deferred<void>();
    const answer = deferred<typeof draft>();
    commands.generate.mockImplementation(() => {
      started.resolve();
      return answer.promise;
    });
    vi.useFakeTimers();

    const pending = client.generate(source, new AbortController().signal);
    const timedOut = expect(pending).rejects.toMatchObject({ code: "timeout" });
    await started.promise;
    await vi.advanceTimersByTimeAsync(GENERATION_TIMEOUT_MS - 1);
    expect(close).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    await timedOut;
    expect(close).toHaveBeenCalledExactlyOnceWith(11);

    answer.resolve(draft);
    await vi.advanceTimersByTimeAsync(0);
    expect(close).toHaveBeenCalledExactlyOnceWith(11);
  });
});

describe("production AI IPC against the engine contract", () => {
  const fixtures = projectContract.examples;
  const generate = fixtures.generate;
  const requestSource = { projectId: generate.request.body.model_id, revision: generate.request.body.revision };

  it("matches the generation source and preserves all decoded draft characters when saving", async () => {
    const modelText = generate.answer.model_text + "# Café 😺  \r\n";
    const confirmation = { source: requestSource, operationId: "00000000-0000-4000-8000-000000000001", revision: "v002" };
    invoke.mockResolvedValueOnce(7).mockResolvedValueOnce({ status: 200, body: { ...generate.answer, model_text: modelText } })
      .mockResolvedValueOnce(8).mockResolvedValueOnce({ status: 200, body: { status: "committed", confirmation } });
    const { transport, persistence } = productionAiAdapters();
    const { signal } = new AbortController();
    const parsed = await new AiClient(transport).generate(requestSource, signal);
    expect(parsed.model_text).toBe(modelText);
    await expect(persistence.save({ source: requestSource, operationId: confirmation.operationId, modelText: parsed.model_text }, signal))
      .resolves.toEqual({ status: "committed", confirmation });
    expect(invoke.mock.calls).toEqual([
      ["open_ai_connection", { operation: "generate" }],
      ["send_ai_operation", { connection: 7, operation: "generate", request: {
        model_id: requestSource.projectId, revision: requestSource.revision,
      } }],
      ["open_ai_connection", { operation: "save" }],
      ["send_ai_operation", { connection: 8, operation: "save", request: {
        model_id: requestSource.projectId, expected_revision: requestSource.revision,
        operation_id: confirmation.operationId, model_text: modelText,
      } }],
    ]);
  });

  it.each([undefined, { model_id: "project:other", revision: "v001" }, { model_id: requestSource.projectId, revision: "v002" }])
    ("rejects an absent or mismatched generation source %j", async (source) => {
      invoke.mockResolvedValueOnce(1).mockResolvedValueOnce({ status: 200, body: { ...generate.answer, source } });
      await expect(new AiClient(productionAiAdapters().transport).generate(requestSource, new AbortController().signal))
        .rejects.toMatchObject({ code: "invalid_response" });
    });

  it("uses the documented conflict envelope and treats malformed refusals as ambiguous", async () => {
    invoke.mockResolvedValueOnce(1).mockResolvedValueOnce({ status: 409, body: {
      error: { code: "revision_conflict", current_revision: "v008", message: "Reload before retrying." },
    } }).mockResolvedValueOnce(2).mockResolvedValueOnce({ status: 409, body: {
      error: { code: "revision_conflict", message: "Reload before retrying." },
    } });
    const { persistence } = productionAiAdapters();
    const { signal } = new AbortController();
    await expect(persistence.save(saveRequest, signal)).rejects.toMatchObject({ code: "conflict" });
    await expect(persistence.save(saveRequest, signal)).resolves.toBeUndefined();
  });
});

describe("native project reads", () => {
  it("rejects promptly before proof completes and closes the late resource unread", async () => {
    const proof = deferred<number>();
    invoke.mockReturnValueOnce(proof.promise);
    const controller = new AbortController();
    const read = nativeProjectRequest("versions", { model_id: source.projectId }, controller.signal);
    const aborted = expect(read).rejects.toMatchObject({ name: "AbortError" });
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith("open_project_read", { operation: "versions" }));
    controller.abort();
    await aborted;
    proof.resolve(11);
    await vi.waitFor(() => expect(close).toHaveBeenCalledExactlyOnceWith(11));
    expect(invoke).toHaveBeenCalledTimes(1);
  });

  it("cancels only the requested read and completes another read and the independent save", async () => {
    const stalled = deferred<{ status: number; body: object }>();
    const save = deferred<{ status: number; body: object }>();
    const answer = { status: 200, body: {} };
    invoke.mockImplementation((command: string, args: { operation?: string; connection?: number }) => {
      if (command === "open_project_read") return Promise.resolve(args.operation === "context" ? 18 : 19);
      if (command === "read_project") return args.connection === 18 ? stalled.promise : Promise.resolve(answer);
      return save.promise;
    });
    const controller = new AbortController();
    const read = nativeProjectRequest("context", {}, controller.signal);
    const aborted = expect(read).rejects.toMatchObject({ name: "AbortError" });
    const other = nativeProjectRequest("refresh", {});
    const changes = nativeProjectRequest("changes", {});
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith("read_project", { connection: 18, request: {} }));
    controller.abort();
    await aborted;
    await expect(other).resolves.toEqual(answer);
    expect(close.mock.calls.map(([id]) => id).sort()).toEqual([18, 19]);
    expect(invoke).toHaveBeenCalledWith("save_project_changes", { request: {} });
    stalled.resolve(answer);
    save.resolve(answer);
    await expect(changes).resolves.toEqual(answer);
    expect(close).toHaveBeenCalledTimes(2);
  });
});
