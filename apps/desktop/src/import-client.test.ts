// Contract tests for POST /import/sbom, from the route's shapes and the
// importer's own output for its alpine test files (fixtures/sbom-import-responses.json).
import { afterEach, describe, expect, it, vi } from "vitest";
import responses from "./fixtures/sbom-import-responses.json";
import {
  fileBase64,
  ImportError,
  importErrorFrom,
  parseImportResult,
  platformProblem,
  SbomImportClient,
  suggestedPlatforms,
} from "./import-client";

const invoke = vi.hoisted(() => vi.fn());
const isTauri = vi.hoisted(() => vi.fn(() => true));
vi.mock("@tauri-apps/api/core", () => ({
  invoke,
  isTauri,
  Resource: class {
    constructor(readonly rid: number) {}
    close() { return invoke("plugin:resources|close", { rid: this.rid }); }
  },
}));
afterEach(() => {
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

const request = { sbom: { name: "a.json", base64: "e30=" }, scan: null, platform: null };

describe("SBOM import client", () => {
  it("sends only sbom, scan and platform, with each file's exact bytes in base64", async () => {
    invoke.mockResolvedValueOnce(17).mockResolvedValueOnce(responses.success).mockResolvedValueOnce(undefined);
    const client = new SbomImportClient();
    // Bytes that are not UTF-8 must arrive unchanged, which text() would not guarantee.
    const bytes = new Uint8Array([0x7b, 0xff, 0x00, 0xc3, 0x28, 0x7d, 0x0a]);
    const base64 = await fileBase64(new Blob([bytes]));
    expect(Uint8Array.from(atob(base64), (character) => character.charCodeAt(0))).toEqual(bytes);
    await client.importSbom({ sbom: { name: "alpine-3.24.2.cdx.json", base64 }, scan: null, platform: "  " });
    expect(invoke.mock.calls).toEqual([
      ["open_import_connection"],
      ["upload_import", {
        connection: 17,
        request: { sbom: { name: "alpine-3.24.2.cdx.json", base64 }, scan: null, platform: null },
      }],
      ["plugin:resources|close", { rid: 17 }],
    ]);
  });

  it("encodes a file larger than one chunk as one valid base64 text", async () => {
    const bytes = Uint8Array.from({ length: 3 * 0x10000 * 2 + 7 }, (_, index) => (index * 31) % 256);
    const base64 = await fileBase64(new Blob([bytes]));
    expect(Uint8Array.from(atob(base64), (character) => character.charCodeAt(0))).toEqual(bytes);
  });

  it("reads the importer's real answers: model, report, counts and warnings", () => {
    const success = parseImportResult(responses.success.body);
    expect(success.counts).toMatchObject({ components: 17, vulnerabilities: 15, weaknesses: 9, assertions: 45, parties: 4 });
    expect(success.platform).toBe("linux/arm64/v8");
    expect(success.model_text.startsWith("# STARTER MODEL, imported by `tmodel import-sbom`")).toBe(true);
    expect(success.warnings).toEqual([]);
    const warning = parseImportResult(responses.warning.body);
    expect(warning.warnings).toHaveLength(1);
    expect(warning.warnings[0]).toContain("16 of the SBOM's packages are built for arm64");
    expect(suggestedPlatforms(warning.warnings)).toEqual(["linux/arm64/v8"]);
    expect(() => parseImportResult({ ...responses.success.body, counts: { components: -1 } })).toThrow(ImportError);
    expect(() => parseImportResult({ ...responses.success.body, model_text: "" })).toThrow(/no model/);
  });

  it("keeps the importer's refusal message exactly, with its notes and the platform it suggests", async () => {
    const client = new SbomImportClient(async () => responses.refusal);
    const refusal = await client.importSbom(request).catch((error: unknown) => error);
    expect(refusal).toBeInstanceOf(ImportError);
    expect(refusal).toMatchObject({ code: "import_refused", message: responses.refusal.body.error.message, details: { status: 422 } });
    expect(suggestedPlatforms([(refusal as ImportError).message])).toEqual(["linux/arm64/v8"]);
    const noted = importErrorFrom(422, { error: { code: "import_refused", message: "Refused.", notes: ["pass --platform linux/arm/v7", 3] } });
    expect(noted.notes).toEqual(["pass --platform linux/arm/v7"]);
  });

  it.each([
    [422, { error: { code: "validation_error", message: "Bad request.", fields: [{ field: "platform", message: "Not a platform." }] } }, "validation_error"],
    [503, { error: { code: "not_enabled", message: "This engine was started without importing." } }, "not_enabled"],
    [503, { error: { code: "busy", message: "Another import is running." } }, "busy"],
    [408, { error: { code: "request_timeout", message: "The request body did not arrive in time." } }, "request_timeout"],
    [403, { error: { code: "permission_denied", message: "Forbidden host or origin." } }, "permission_denied"],
    [404, { error: { code: "not_found", message: "Unknown operation." } }, "not_found"],
    [500, { error: { code: "internal_error", message: "Import failed." } }, "internal_error"],
  ])("reads an HTTP %i error envelope", (status, body, code) => {
    const error = importErrorFrom(status, body);
    expect(error.code).toBe(code);
    expect(error.message).toBe(body.error.message);
    if (code === "validation_error") expect(error.fields).toEqual([{ field: "platform", message: "Not a platform." }]);
  });

  it.each([true, false])("keeps file bytes out of a browser or unverified native connection (Tauri: %s)", async (native) => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    isTauri.mockReturnValue(native);
    invoke.mockRejectedValueOnce("unverified_engine");
    await expect(new SbomImportClient().importSbom(request)).rejects.toMatchObject({ code: "unverified_engine" });
    expect(invoke.mock.calls).toEqual(native ? [["open_import_connection"]] : []);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("closes a connection that finishes verifying after cancellation without uploading", async () => {
    let verified!: (id: number) => void;
    invoke.mockImplementationOnce(() => new Promise<number>((resolve) => { verified = resolve; }))
      .mockResolvedValueOnce(undefined);
    const controller = new AbortController();
    const pending = new SbomImportClient().importSbom(request, controller.signal);
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith("open_import_connection"));
    controller.abort();
    verified(42);
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(invoke.mock.calls).toEqual([["open_import_connection"], ["plugin:resources|close", { rid: 42 }]]);
  });

  it("closes the native socket on cancellation during upload and ignores the eventual answer", async () => {
    let finish!: (response: typeof responses.success) => void;
    invoke.mockResolvedValueOnce(42)
      .mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }))
      .mockResolvedValueOnce(undefined);
    const controller = new AbortController();
    const pending = new SbomImportClient().importSbom(request, controller.signal);
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith("upload_import", { connection: 42, request }));
    controller.abort();
    expect(invoke).toHaveBeenLastCalledWith("plugin:resources|close", { rid: 42 });
    finish(responses.success);
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(invoke).toHaveBeenCalledTimes(3);
  });

  it("checks only the platform's shape, leaving its values to the engine", () => {
    expect(platformProblem("")).toBeNull();
    expect(platformProblem("linux/arm64/v8")).toBeNull();
    expect(platformProblem("linux/amd64")).toBeNull();
    expect(platformProblem("arm64")).toContain("OS/ARCH");
    expect(platformProblem("linux/arm64/v8/extra")).toContain("OS/ARCH");
  });
});
