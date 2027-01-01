import { describe, expect, it } from "vitest";
import { parseOrderToml } from "./order";

describe("parseOrderToml", () => {
  it("reads number, title and port, ignoring comments and other keys", () => {
    const text = '# 说明\nnumber = "07"\ntitle = "跨镜头找人"\nmentor = "T01"\nport = 8107  # 端口\n';
    expect(parseOrderToml(text)).toEqual({ number: "07", title: "跨镜头找人", port: 8107 });
  });

  it("keeps quotes and hashes inside the title", () => {
    const text = 'number = "42"\ntitle = "探针 \\"带引号\\" #1"\nport = 8142\n';
    expect(parseOrderToml(text).title).toBe('探针 "带引号" #1');
  });

  it("fails loudly when a field is missing", () => {
    expect(() => parseOrderToml('number = "07"\n')).toThrow(/order\.toml/);
  });
});
