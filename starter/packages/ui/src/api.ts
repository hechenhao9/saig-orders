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

const OFFLINE = new ApiError(0, "offline", "连不上服务器，请检查网络后重试");

async function toError(resp: Response): Promise<ApiError> {
  try {
    const body = (await resp.json()) as { code?: string; message?: string };
    return new ApiError(resp.status, body.code ?? `http_${resp.status}`, body.message ?? resp.statusText);
  } catch {
    return new ApiError(resp.status, `http_${resp.status}`, resp.statusText || "服务器出错了");
  }
}

async function send(path: string, method: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  let resp: Response;
  try {
    resp = await fetch(path, {
      method,
      signal,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw OFFLINE;
  }
  if (!resp.ok) throw await toError(resp);
  return resp;
}

export const api = {
  get: async <T>(path: string, signal?: AbortSignal): Promise<T> =>
    (await send(path, "GET", undefined, signal)).json() as Promise<T>,
  post: async <T>(path: string, body: unknown): Promise<T> => (await send(path, "POST", body)).json() as Promise<T>,
  patch: async <T>(path: string, body: unknown): Promise<T> =>
    (await send(path, "PATCH", body)).json() as Promise<T>,
  delete: async (path: string): Promise<void> => void (await send(path, "DELETE")),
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

/** 流式接口：每来一段文字调一次 onDelta，读完返回这段回答的来源。中途出错抛 ApiError。 */
export async function streamText(
  path: string,
  body: unknown,
  onDelta: (piece: string) => void,
  signal?: AbortSignal,
): Promise<Provenance | null> {
  const resp = await send(path, "POST", body, signal);
  if (!resp.body) throw new ApiError(resp.status, "no_stream", "服务器没有返回内容");
  const reader = resp.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let provenance: Provenance | null = null;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return provenance;
    const { events, rest } = splitEvents(buffer + value);
    buffer = rest;
    for (const payload of events) {
      if (payload === "[DONE]") return provenance;
      const event = JSON.parse(payload) as StreamEvent;
      if (event.error) throw new ApiError(502, event.error.code, event.error.message);
      if (event.provenance) provenance = event.provenance;
      if (event.delta) onDelta(event.delta);
    }
  }
}
