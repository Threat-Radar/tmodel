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
  try {
    resource = new Resource(await open());
    signal?.addEventListener("abort", close, { once: true });
    signal?.throwIfAborted();
    const answer = await send(resource.rid);
    signal?.throwIfAborted();
    return answer;
  } catch (error) {
    signal?.throwIfAborted();
    throw error;
  } finally {
    signal?.removeEventListener("abort", close);
    close();
  }
}
