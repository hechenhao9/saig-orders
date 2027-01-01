import { api, SourceTag, Spinner, useToast } from "@saig/ui";
import type { FormEvent } from "react";
import type { AskState } from "./useAsk";
import { STATUS_LABEL, URGENCY_LABEL, type Status, type Ticket } from "./types";

type Props = { ticket: Ticket; qa: AskState; onChanged: (ticket: Ticket) => void; onBack: () => void };

const STATUSES: Status[] = ["open", "doing", "done"];

export function TicketDetail({ ticket, qa, onChanged, onBack }: Props) {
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
        <SourceTag provenance={ticket.provenance} />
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

      <Ask ticketId={ticket.id} qa={qa} />
    </article>
  );
}

function Ask({ ticketId, qa }: { ticketId: number; qa: AskState }) {
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void qa.ask(ticketId, qa.question);
  };

  return (
    <section>
      <h3>问问 AI</h3>
      <form className="row ask" onSubmit={submit}>
        <input
          className="input"
          value={qa.question}
          onChange={(e) => qa.setQuestion(e.target.value)}
          placeholder="例如：这单该先通知谁？"
          maxLength={500}
          aria-label="关于这张工单的问题"
        />
        <button className="btn btn-primary" disabled={qa.busy || !qa.question.trim()}>
          {qa.busy ? <Spinner label="正在回答" /> : "提问"}
        </button>
      </form>
      {qa.answer && (
        <div className="answer" aria-live="polite">
          <p>{qa.answer}</p>
          {qa.provenance && <SourceTag provenance={qa.provenance} />}
        </div>
      )}
    </section>
  );
}
