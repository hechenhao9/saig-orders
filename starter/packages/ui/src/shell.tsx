import type { ReactNode } from "react";
import { AiPanel } from "./ai";
import { useTheme } from "./theme";
import { ToastProvider } from "./toast";

type Props = { number: string; title: string; children: ReactNode };

/** 每道题的外框：标题栏（题号、标题、大模型状态、明暗切换）+ 内容区 + 提示条。 */
export function AppShell({ number, title, children }: Props) {
  const { theme, toggle } = useTheme();
  return (
    <ToastProvider>
      <header className="topbar">
        <div className="topbar-title">
          <span className="order-no">#{number}</span>
          <h1>{title}</h1>
        </div>
        <div className="topbar-actions">
          <AiPanel />
          <button
            className="btn btn-ghost btn-icon"
            onClick={toggle}
            aria-label={theme === "dark" ? "切换到浅色" : "切换到深色"}
            title={theme === "dark" ? "切换到浅色" : "切换到深色"}
          >
            {theme === "dark" ? "☀" : "☾"}
          </button>
        </div>
      </header>
      <main className="page">{children}</main>
    </ToastProvider>
  );
}

export function Spinner({ label = "处理中" }: { label?: string }) {
  return <span className="spinner" role="status" aria-label={label} />;
}

export function Empty({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {hint && <p className="muted">{hint}</p>}
    </div>
  );
}
