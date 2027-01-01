import { api, Spinner, streamText, useToast } from "@saig/ui";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { STATUS_LABEL, URGENCY_LABEL, type Status, type Ticket } from "./types";

type Props = { ticket: Ticket; onChanged: (ticket: Ticket) => void; onBack: () => void };

const STATUSES: Status[] = ["open", "doing", "done"];

export function TicketDetail({ ticket, onChanged, onBack }: Props) {
  const toast = useToast();

  const setStatus = async (status: Status) => {
    try {
      onChanged(await api.patch<Ticket>(`api/tickets/${ticket.id}`, { status }));
    } catch (err) {
      toast.error(err);
    }
  };

  return (
    <article className="card stack detail-pane">
      <button className="btn btn-ghost back" onClick={onBack}>
        ← 返回列表
      </button>
      <header className="stack">
        <h2>{ticket.title}</h2>
        <div className="row">
          <span className={`badge ${ticket.urgency === "high" ? "badge-danger" : ""}`}>
            {URGENCY_LABEL[ticket.urgency]}
          </span>
          <span className="badge">{ticket.category}</span>
          <span className="muted">{new Date(ticket.created_at).toLocaleString("zh-CN")}</span>
        </div>
      </header>

      <p>{ticket.summary}</p>

      <section>
        <h3>建议处理步骤</h3>
        <ol className="steps">
          {ticket.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </section>

      <section>
        <h3>原话</h3>
        <blockquote className="quote">{ticket.raw_text}</blockquote>
      </section>

      <section>
        <h3>处理状态</h3>
        <div className="segmented" role="radiogroup" aria-label="处理状态">
          {STATUSES.map((s) => (
            <button
              key={s}
              role="radio"
              aria-checked={ticket.status === s}
              className={`btn ${ticket.status === s ? "btn-primary" : ""}`}
              onClick={() => setStatus(s)}
            >
              {STATUS_LABEL[s]}
            </button>
          ))}
        </div>
      </section>

      <Ask ticketId={ticket.id} />
    </article>
  );
}

function Ask({ ticketId }: { ticketId: number }) {
  const toast = useToast();
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    abort.current = new AbortController();
    setBusy(true);
    setAnswer("");
    try {
      await streamText(
        `api/tickets/${ticketId}/ask`,
        { text: question },
        (piece) => setAnswer((prev) => prev + piece),
        abort.current.signal,
      );
    } catch (err) {
      if (!abort.current.signal.aborted) toast.error(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section>
      <h3>问问 AI</h3>
      <form className="row ask" onSubmit={submit}>
        <input
          className="input"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="例如：这单该先通知谁？"
          maxLength={500}
          aria-label="关于这张工单的问题"
        />
        <button className="btn btn-primary" disabled={busy || !question.trim()}>
          {busy ? <Spinner label="正在回答" /> : "提问"}
        </button>
      </form>
      {answer && (
        <p className="answer" aria-live="polite">
          {answer}
        </p>
      )}
    </section>
  );
}
