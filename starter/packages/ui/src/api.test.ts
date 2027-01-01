import { describe, expect, it } from "vitest";
import { ApiError, readStream, splitEvents } from "./api";

describe("splitEvents", () => {
  it("returns complete events and keeps the unfinished tail", () => {
    const { events, rest } = splitEvents('data: {"delta":"你"}\n\ndata: {"delta":"好"}\n\ndata: {"del');
    expect(events).toEqual(['{"delta":"你"}', '{"delta":"好"}']);
    expect(rest).toBe('data: {"del');
  });

  it("ignores comment and empty lines", () => {
    expect(splitEvents(": ping\n\ndata: [DONE]\n\n").events).toEqual(["[DONE]"]);
  });
});

async function* chunks(...parts: string[]) {
  yield* parts;
}

describe("readStream", () => {
  const provenance = { source: "model", model: "m", ms: 12, fallback_reason: "" };

  it("collects text across chunk boundaries and returns the provenance", async () => {
    let text = "";
    const result = await readStream(
      chunks('data: {"delta":"你"}\n\ndata: {"del', `ta":"好"}\n\ndata: ${JSON.stringify({ provenance })}\n\n`, "data: [DONE]\n\n"),
      (piece) => (text += piece),
    );
    expect(text).toBe("你好");
    expect(result).toEqual(provenance);
  });

  it("treats a stream that ends without [DONE] as cut off, not as a complete answer", async () => {
    const cut = readStream(chunks('data: {"delta":"半句"}\n\n'), () => {});
    await expect(cut).rejects.toMatchObject({ code: "stream_cut" });
  });

  it("surfaces an error event from the server", async () => {
    const failed = readStream(
      chunks('data: {"error":{"code":"llm_unavailable","message":"大模型暂时不可用"}}\n\ndata: [DONE]\n\n'),
      () => {},
    );
    await expect(failed).rejects.toBeInstanceOf(ApiError);
    await expect(failed).rejects.toMatchObject({ code: "llm_unavailable", message: "大模型暂时不可用" });
  });
});
