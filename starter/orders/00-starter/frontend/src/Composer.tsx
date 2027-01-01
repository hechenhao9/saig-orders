import { api, Spinner, useToast } from "@saig/ui";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import type { Ticket } from "./types";

export const EXAMPLE = "3号楼电梯卡在5楼了，里面好像有人，按呼叫没反应";

/** 建单：一句话，或者一张现场照片（可以两样都给）。有照片时走看图模型。 */
export function Composer({ onCreated }: { onCreated: (ticket: Ticket) => void }) {
  const toast = useToast();
  const picker = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);

  const preview = useMemo(() => (photo ? URL.createObjectURL(photo) : null), [photo]);
  useEffect(() => () => void (preview && URL.revokeObjectURL(preview)), [preview]);

  const clearPhoto = () => {
    setPhoto(null);
    if (picker.current) picker.current.value = "";
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      if (photo) {
        const form = new FormData();
        form.append("photo", photo);
        form.append("text", text);
        onCreated(await api.upload<Ticket>("api/tickets/photo", form));
      } else {
        onCreated(await api.post<Ticket>("api/tickets", { text }));
      }
      setText("");
      clearPhoto();
    } catch (err) {
      toast.error(err); // 出错时保留输入和照片，用户不用重来
    } finally {
      setBusy(false);
    }
  };

  const ready = photo !== null || text.trim().length >= 4;

  return (
    <form className="card stack" onSubmit={submit}>
      <label htmlFor="ticket-text">
        <h2>说说出了什么问题，或者拍张照</h2>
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
      {preview && (
        <div className="photo-preview">
          <img src={preview} alt="待上传的现场照片" />
          <button type="button" className="btn btn-ghost" onClick={clearPhoto} disabled={busy}>
            移除照片
          </button>
        </div>
      )}
      <div className="row">
        <button className="btn btn-primary" disabled={busy || !ready}>
          {busy ? (
            <>
              <Spinner /> {photo ? "AI 正在看图…" : "AI 正在整理…"}
            </>
          ) : (
            "生成工单"
          )}
        </button>
        <label className={`btn ${busy ? "is-disabled" : ""}`}>
          {photo ? "换一张照片" : "拍照或选图"}
          <input
            ref={picker}
            className="visually-hidden"
            type="file"
            accept="image/*"
            disabled={busy}
            onChange={(e) => setPhoto(e.target.files?.[0] ?? null)}
          />
        </label>
        <button type="button" className="btn btn-ghost" onClick={() => setText(EXAMPLE)} disabled={busy}>
          填入示例
        </button>
      </div>
    </form>
  );
}
