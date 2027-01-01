/// <reference types="node" />
/**
 * 各题共用的 Vite 配置：vite.config.ts 里写 `export default orderConfig(import.meta.url)` 即可。
 *
 * - 题号、标题、后端端口都从这道题的 order.toml 读，前端不再各写一份；
 * - base 用相对路径：同一份打包产物既能挂在域名根目录，也能挂在 /07-trace/ 这样的子路径下；
 * - 开发时 /api 代理到本题后端，前端代码里永远只写相对地址 "api/..."。
 */
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig, type UserConfig } from "vite";
import { parseOrderToml } from "./src/order.ts"; // 带扩展名：这个文件由 Node 直接加载

const escapeHtml = (text: string) =>
  text.replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[ch] ?? ch);

/** `configUrl` 传 vite.config.ts 自己的 import.meta.url，用来找到旁边的 ../order.toml。 */
export function orderConfig(configUrl: string): UserConfig {
  const order = parseOrderToml(readFileSync(fileURLToPath(new URL("../order.toml", configUrl)), "utf8"));
  return defineConfig({
    base: "./",
    define: { __ORDER__: JSON.stringify({ number: order.number, title: order.title }) },
    plugins: [
      react(),
      {
        name: "saig-order-title",
        transformIndexHtml: (html) => html.replaceAll("%ORDER_TITLE%", escapeHtml(`#${order.number} ${order.title}`)),
      },
    ],
    server: {
      host: true, // 同一 Wi-Fi 下手机可以直接访问，方便扫码联调
      proxy: { "/api": `http://127.0.0.1:${order.port}` },
    },
    build: { outDir: "dist", emptyOutDir: true },
  });
}
