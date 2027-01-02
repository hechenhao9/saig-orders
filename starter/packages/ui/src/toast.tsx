import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";

type Toast = { id: number; kind: "error" | "ok"; text: string };
type ToastApi = { ok: (text: string) => void; error: (err: unknown) => void };

const Ctx = createContext<ToastApi | null>(null);

export function useToast(): ToastApi {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useToast 要在 <AppShell> 里使用");
  return ctx;
}

/** 把任何错误变成一句能给用户看的话。 */
export function describeError(err: unknown): string {
  return err instanceof Error && err.message ? err.message : "出错了，请重试";
}

/**
 * 提示条。成功的提示 2.5 秒后自己消失；出错的一直留着，直到用户点掉：
 * 当面演示时人不一定盯着屏幕，几秒就消失的报错等于没报。
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => setItems((list) => list.filter((t) => t.id !== id)), []);

  const push = useCallback(
    (kind: Toast["kind"], text: string) => {
      const id = nextId.current++;
      // 同一句报错不叠好几条
      setItems((list) => [...list.filter((t) => t.text !== text), { id, kind, text }].slice(-3));
      if (kind === "ok") window.setTimeout(() => dismiss(id), 2500);
    },
    [dismiss],
  );

  const value = useMemo<ToastApi>(
    () => ({ ok: (text) => push("ok", text), error: (err) => push("error", describeError(err)) }),
    [push],
  );

  return (
    <Ctx.Provider value={value}>
      {children}
      <div className="toasts">
        {items.map((t) =>
          t.kind === "error" ? (
            <div key={t.id} className="toast toast-error" role="alert">
              <span>{t.text}</span>
              <button className="toast-close" onClick={() => dismiss(t.id)} aria-label="关闭这条提示">
                ✕
              </button>
            </div>
          ) : (
            <div key={t.id} className="toast" role="status">
              {t.text}
            </div>
          ),
        )}
      </div>
    </Ctx.Provider>
  );
}
