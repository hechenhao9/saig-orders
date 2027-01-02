import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import { api } from "./api";

type AiStatus = { configured: boolean; models: Record<string, string>; calls: number; failures: number };
type AiCall = { id: number; at: string; purpose: string; model: string; ms: number; ok: boolean; error: string };

/**
 * 右上角的大模型状态：点开能看到用的是哪个模型、每次调用的用途和耗时。给评委看的“AI 真的在干活”。
 * 用浏览器原生的 <dialog>：焦点圈在弹层里、Esc 关闭、关掉后焦点回到按钮，这些都不用自己写。
 */
export function AiPanel() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [status, setStatus] = useState<AiStatus | null>(null);
  const [calls, setCalls] = useState<AiCall[] | null>(null);

  const refresh = useCallback(() => {
    api.get<AiStatus>("api/ai/status").then(setStatus, () => setStatus(null));
  }, []);

  useEffect(refresh, [refresh]);

  const open = () => {
    refresh();
    api.get<AiCall[]>("api/ai/calls?limit=30").then(setCalls, () => setCalls([]));
    dialog.current?.showModal();
  };

  // 点弹层外面的暗色区域关闭：那里的点击目标是 <dialog> 本身
  const closeOnBackdrop = (event: MouseEvent<HTMLDialogElement>) => {
    if (event.target === dialog.current) dialog.current.close();
  };

  const label = !status ? "AI …" : status.configured ? (status.models.fast ?? "AI") : "AI 未配置";

  return (
    <>
      <button className={`pill ${status && !status.configured ? "pill-warn" : ""}`} onClick={open} aria-haspopup="dialog">
        <span className="dot" aria-hidden />
        <span className="pill-text">{label}</span>
      </button>
      <dialog ref={dialog} className="sheet" aria-labelledby="ai-panel-title" onClick={closeOnBackdrop}>
        <div className="sheet-body">
          <header className="sheet-head">
            <h2 id="ai-panel-title">大模型</h2>
            <form method="dialog">
              <button className="btn btn-ghost">关闭</button>
            </form>
          </header>
          {status && !status.configured && (
            <p className="notice">还没有配置大模型：把仓库根目录的 .env.example 复制成 .env 并填写，然后重启后端。</p>
          )}
          {status?.configured && (
            <dl className="kv">
              <dt>即时问答</dt>
              <dd>{status.models.fast}</dd>
              <dt>长文写作</dt>
              <dd>{status.models.writer}</dd>
              <dt>看图</dt>
              <dd>{status.models.vision}</dd>
              <dt>备用</dt>
              <dd>{status.models.fallback || "未设置"}</dd>
              <dt>累计调用</dt>
              <dd>
                {status.calls} 次，其中失败 {status.failures} 次
              </dd>
            </dl>
          )}
          <h3>最近调用</h3>
          {calls === null && <p className="muted">正在加载…</p>}
          {calls?.length === 0 && <p className="muted">还没有调用记录。</p>}
          <ul className="calls">
            {calls?.map((c) => (
              <li key={c.id} className={c.ok ? "" : "call-failed"}>
                <span>
                  {c.purpose}
                  {!c.ok && c.error && <span className="call-error">{c.error}</span>}
                </span>
                <span className="muted">{c.model}</span>
                <span className="muted">{c.ok ? `${(c.ms / 1000).toFixed(1)} 秒` : "失败"}</span>
                <time className="muted" dateTime={c.at}>
                  {new Date(c.at).toLocaleTimeString("zh-CN")}
                </time>
              </li>
            ))}
          </ul>
        </div>
      </dialog>
    </>
  );
}
