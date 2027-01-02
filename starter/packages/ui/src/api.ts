/** 调后端接口。地址一律写相对路径（"api/tickets"），这样部署在子路径下也不用改。 */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function toError(resp: Response): Promise<ApiError> {
  try {
    const body = (await resp.json()) as { code?: string; message?: string };
    return new ApiError(resp.status, body.code ?? `http_${resp.status}`, body.message ?? resp.statusText);
  } catch {
    return new ApiError(resp.status, `http_${resp.status}`, resp.statusText || "服务器出错了");
  }
}

async function send(path: string, method: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  const isForm = body instanceof FormData; // 上传文件：让浏览器自己写 Content-Type（带分隔符）
  let resp: Response;
  try {
    resp = await fetch(path, {
      method,
      signal,
      headers: body === undefined || isForm ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, "offline", "连不上服务器，请检查网络后重试");
  }
  if (!resp.ok) throw await toError(resp);
  return resp;
}

/** 204 没有内容；其余按 JSON 读。 */
async function read<T>(resp: Response): Promise<T> {
  return (resp.status === 204 ? undefined : await resp.json()) as T;
}

export const api = {
  get: async <T>(path: string, signal?: AbortSignal): Promise<T> => read<T>(await send(path, "GET", undefined, signal)),
  post: async <T>(path: string, body: unknown): Promise<T> => read<T>(await send(path, "POST", body)),
  put: async <T>(path: string, body: unknown): Promise<T> => read<T>(await send(path, "PUT", body)),
  patch: async <T>(path: string, body: unknown): Promise<T> => read<T>(await send(path, "PATCH", body)),
  delete: async (path: string): Promise<void> => read<void>(await send(path, "DELETE")),
  /** 上传文件：`form.append("photo", file)`，其它字段照常 append。 */
  upload: async <T>(path: string, form: FormData): Promise<T> => read<T>(await send(path, "POST", form)),
};

/** 一条输出是怎么来的，与后端 saigkit.llm.Provenance 一一对应。 */
export type Provenance = {
  source: "model" | "rule";
  model: string;
  ms: number;
  fallback_reason: string;
};

type StreamEvent = { delta?: string; provenance?: Provenance; error?: { code: string; message: string } };

/** 把收到的一段文本切成完整的 SSE 事件；不完整的尾巴留到下一次。 */
export function splitEvents(buffer: string): { events: string[]; rest: string } {
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  const events = parts
    .flatMap((block) => block.split("\n"))
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trim());
  return { events, rest };
}

/**
 * 读一条 SSE 流：每来一段文字调一次 onDelta，收到 [DONE] 后返回这段回答的来源。
 * 服务端发来 error 事件，或者连接断了却没等到 [DONE]，都抛 ApiError：半句话不能当成完整回答。
 */
export async function readStream(
  chunks: AsyncIterable<string>,
  onDelta: (piece: string) => void,
): Promise<Provenance | null> {
  let buffer = "";
  let provenance: Provenance | null = null;
  for await (const chunk of chunks) {
    const { events, rest } = splitEvents(buffer + chunk);
    buffer = rest;
    for (const payload of events) {
      if (payload === "[DONE]") return provenance;
      const event = JSON.parse(payload) as StreamEvent;
      if (event.error) throw new ApiError(502, event.error.code, event.error.message);
      if (event.provenance) provenance = event.provenance;
      if (event.delta) onDelta(event.delta);
    }
  }
  throw new ApiError(0, "stream_cut", "回答中途断开了，请重试");
}

async function* decode(body: ReadableStream<Uint8Array>): AsyncGenerator<string> {
  const reader = body.getReader();
  const decoder = new TextDecoder(); // stream: true 会把被切成两半的汉字留到下一段再解
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      yield decoder.decode(value, { stream: true });
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, "stream_cut", "回答中途断开了，请重试");
  } finally {
    reader.releaseLock();
  }
}

/** 流式接口。中途出错抛 ApiError；调用方主动取消（signal）时抛 AbortError。 */
export async function streamText(
  path: string,
  body: unknown,
  onDelta: (piece: string) => void,
  signal?: AbortSignal,
): Promise<Provenance | null> {
  const resp = await send(path, "POST", body, signal);
  if (!resp.body) throw new ApiError(resp.status, "no_stream", "服务器没有返回内容");
  return readStream(decode(resp.body), onDelta);
}
