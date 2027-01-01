import { api, Spinner, useToast } from "@saig/ui";
import { useState, type FormEvent } from "react";
import type { Ticket } from "./types";

export const EXAMPLE = "3号楼电梯卡在5楼了，里面好像有人，按呼叫没反应";

export function Composer({ onCreated }: { onCreated: (ticket: Ticket) => void }) {
  const toast = useToast();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      onCreated(await api.post<Ticket>("api/tickets", { text }));
      setText("");
    } catch (err) {
      toast.error(err); // 出错时保留输入，用户不用重打
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card stack" onSubmit={submit}>
      <label htmlFor="ticket-text">
        <h2>用一句话说说出了什么问题</h2>
      </label>
      <textarea
        id="ticket-text"
        className="input"
        rows={3}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={`例如：${EXAMPLE}`}
        maxLength={2000}
        disabled={busy}
      />
      <div className="row">
        <button className="btn btn-primary" disabled={busy || text.trim().length < 4}>
          {busy ? (
            <>
              <Spinner /> AI 正在整理…
            </>
          ) : (
            "生成工单"
          )}
        </button>
        <button type="button" className="btn btn-ghost" onClick={() => setText(EXAMPLE)} disabled={busy}>
          填入示例
        </button>
      </div>
    </form>
  );
}
