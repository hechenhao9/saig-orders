import type { ReactNode } from "react";
import { AiPanel } from "./ai";
import { useTheme } from "./theme";
import { ToastProvider } from "./toast";

/** 打包时由 vite.ts 从这道题的 order.toml 注入：题号和标题只在那一个文件里写。 */
declare const __ORDER__: { number: string; title: string };

/** 每道题的外框：标题栏（题号、标题、大模型状态、明暗切换）+ 内容区 + 提示条。 */
export function AppShell({ children }: { children: ReactNode }) {
  const { theme, toggle } = useTheme();
  const next = theme === "dark" ? "切换到浅色" : "切换到深色";
  return (
    <ToastProvider>
      <header className="topbar">
        <div className="topbar-title">
          <span className="order-no">#{__ORDER__.number}</span>
          <h1>{__ORDER__.title}</h1>
        </div>
        <div className="topbar-actions">
          <AiPanel />
          <button className="btn btn-ghost btn-icon" onClick={toggle} aria-label={next} title={next}>
            <span aria-hidden>{theme === "dark" ? "☀" : "☾"}</span>
          </button>
        </div>
      </header>
      <main className="page">{children}</main>
    </ToastProvider>
  );
}

/** 转圈。放在按钮里时旁边要有文字说明在做什么；单独使用时传 label 给读屏软件。 */
export function Spinner({ label }: { label?: string }) {
  return <span className="spinner" role={label ? "status" : undefined} aria-label={label} aria-hidden={!label} />;
}

export function Empty({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {hint && <p className="muted">{hint}</p>}
    </div>
  );
}
