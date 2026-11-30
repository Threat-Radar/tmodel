import { afterEach, describe, expect, it, vi } from "vitest";
import { AiClient, GENERATION_TIMEOUT_MS } from "./ai-client";
import { nativeAiAdapters } from "./ai-native";
import { ProposalSaveError } from "./ai-persistence";
import contract from "./fixtures/ai-proposals-contract.json";

const close = vi.hoisted(() => vi.fn(async (_id: number) => {}));
vi.mock("@tauri-apps/api/core", () => ({
  Resource: class {
    constructor(readonly rid: number) {}
    close() { return close(this.rid); }
  },
}));

const source = { projectId: `project:${"a".repeat(32)}`, revision: "v007" };
const ready = { status: 200, body: contract.examples.status_ready.answer };
const draft = { status: 200, body: contract.examples.attack_paths.answer };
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
      code: "refused",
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
