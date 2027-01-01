import { expect, it } from "vitest";
import { parseHash } from "./route";

it("reads the selected ticket from the hash and ignores anything else", () => {
  expect(parseHash("#/tickets/12")).toBe(12);
  expect(parseHash("")).toBeNull();
  expect(parseHash("#/tickets/abc")).toBeNull();
  expect(parseHash("#/tickets/12/extra")).toBeNull();
});
