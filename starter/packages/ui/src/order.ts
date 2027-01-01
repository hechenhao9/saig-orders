/** 一道题的基本信息，来自 orders/<题>/order.toml，打包时由 vite.ts 注入成 __ORDER__。 */
export type OrderMeta = { number: string; title: string; port: number };

/**
 * 读 order.toml 里前端用得到的三项。这个文件只有“键 = 值”的简单行，
 * 而 TOML 基本字符串的转义规则和 JSON 相同，所以逐行用 JSON.parse 就够，不必引入 TOML 库。
 */
export function parseOrderToml(text: string): OrderMeta {
  const values = new Map<string, unknown>();
  for (const line of text.split(/\r?\n/)) {
    const match = /^([A-Za-z_]+)\s*=\s*(".*"|\d+)\s*(#.*)?$/.exec(line.trim());
    if (match) values.set(match[1]!, JSON.parse(match[2]!));
  }
  const number = values.get("number");
  const title = values.get("title");
  const port = values.get("port");
  if (typeof number !== "string" || typeof title !== "string" || typeof port !== "number") {
    throw new Error("order.toml 里要有 number、title（字符串）和 port（数字）");
  }
  return { number, title, port };
}
