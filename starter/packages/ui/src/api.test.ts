import { describe, expect, it } from "vitest";
import { splitEvents } from "./api";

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
