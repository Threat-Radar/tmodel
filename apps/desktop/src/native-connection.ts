/** Run one request on an operation-specific Tauri resource. The open command
 * verifies the engine before the send command receives any request data. */
export async function withNativeConnection<T>(
  open: () => Promise<number>,
  send: (connection: number) => Promise<T>,
  signal?: AbortSignal,
): Promise<T> {
  signal?.throwIfAborted();
  const { Resource } = await import("@tauri-apps/api/core");
  signal?.throwIfAborted();
  let resource: InstanceType<typeof Resource> | undefined;
  const close = () => {
    const opened = resource;
    resource = undefined;
    if (opened) void opened.close().catch(() => {});
  };
  const run = async () => {
    const opened = new Resource(await open());
    if (signal?.aborted) {
      // Cancellation can win before the proof returns a resource ID.
      void opened.close().catch(() => {});
      signal.throwIfAborted();
    }
    resource = opened;
    return send(opened.rid);
  };
  let onAbort: (() => void) | undefined;
  const stopped = signal && new Promise<never>((_, reject) => {
    onAbort = () => {
      close();
      reject(signal.reason);
    };
    signal.addEventListener("abort", onAbort, { once: true });
  });
  try {
    const answer = await (stopped ? Promise.race([run(), stopped]) : run());
    signal?.throwIfAborted();
    return answer;
  } finally {
    if (onAbort) signal?.removeEventListener("abort", onAbort);
    close();
  }
}
