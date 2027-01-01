/**
 * 各题共用的 Vite 配置：vite.config.ts 里写 `export default orderConfig(8100)` 即可。
 *
 * - base 用相对路径：同一份打包产物既能挂在域名根目录，也能挂在 /07-trace/ 这样的子路径下；
 * - 开发时 /api 代理到本题后端，前端代码里永远只写相对地址 "api/..."。
 */
import react from "@vitejs/plugin-react";
import { defineConfig, type UserConfig } from "vite";

export function orderConfig(backendPort: number): UserConfig {
  return defineConfig({
    base: "./",
    plugins: [react()],
    server: {
      host: true, // 同一 Wi-Fi 下手机可以直接访问，方便扫码联调
      proxy: { "/api": `http://127.0.0.1:${backendPort}` },
    },
    build: { outDir: "dist", emptyOutDir: true },
  });
}
