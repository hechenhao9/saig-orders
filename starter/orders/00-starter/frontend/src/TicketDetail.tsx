import { api, SourceTag, Spinner, useToast } from "@saig/ui";
import { useEffect, useState, type FormEvent } from "react";
import { STATUS_LABEL, URGENCY_LABEL, type Status, type Ticket } from "./types";
import type { AskState } from "./useAsk";

type Props = {
  ticket: Ticket;
  qa: AskState;
  onChanged: (ticket: Ticket) => void;
  onDeleted: (id: number) => void;
  onBack: () => void;
};

const STATUSES: Status[] = ["open", "doing", "done"];

export function TicketDetail({ ticket, qa, onChanged, onDeleted, onBack }: Props) {
  const toast = useToast();

  const setStatus = async (status: Status) => {
    try {
      onChanged(await api.patch<Ticket>(`api/tickets/${ticket.id}`, { status }));
    } catch (err) {
      toast.error(err);
    }
  };

  const remove = async () => {
    try {
      await api.delete(`api/tickets/${ticket.id}`);
      onDeleted(ticket.id);
      toast.ok("已删除");
    } catch (err) {
      toast.error(err);
    }
  };

  return (
    <article className="card stack detail-pane" aria-label={`工单：${ticket.title}`}>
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
          <time className="muted" dateTime={ticket.created_at}>
            {new Date(ticket.created_at).toLocaleString("zh-CN")}
          </time>
        </div>
        <SourceTag provenance={ticket.provenance} />
      </header>

      <p>{ticket.summary}</p>

      <section>
        <h3>建议处理步骤</h3>
        <ol className="steps">
          {ticket.steps.map((step, index) => (
            <li key={index}>{step}</li>
          ))}
        </ol>
      </section>

      <section>
        <h3>原话</h3>
        <blockquote className="quote">{ticket.raw_text}</blockquote>
        {ticket.has_photo && (
          <img className="photo" src={`api/tickets/${ticket.id}/photo`} alt="住户上传的现场照片" loading="lazy" />
        )}
      </section>

      <section>
        <h3 id="status-label">处理状态</h3>
        <div className="segmented" role="group" aria-labelledby="status-label">
          {STATUSES.map((s) => (
            <button
              key={s}
              aria-pressed={ticket.status === s}
              className={`btn ${ticket.status === s ? "btn-primary" : ""}`}
              onClick={() => void setStatus(s)}
            >
              {STATUS_LABEL[s]}
            </button>
          ))}
        </div>
      </section>

      <Ask key={ticket.id} ticketId={ticket.id} qa={qa} />

      <ConfirmButton label="删除这张工单" confirmLabel="确认删除？再点一次" onConfirm={() => void remove()} />
    </article>
  );
}

function Ask({ ticketId, qa }: { ticketId: number; qa: AskState }) {
  const toast = useToast();
  const [question, setQuestion] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const asked = question;
    setQuestion("");
    try {
      await qa.ask(ticketId, asked);
    } catch (err) {
      setQuestion(asked); // 没答成，把问题还给用户
      toast.error(err);
    }
  };

  return (
    <section>
      <h3>问问 AI</h3>
      <ul className="answers" aria-live="polite">
        {qa.history.map((a) => (
          <li key={a.id} className="answer">
            <p className="answer-q">{a.question}</p>
            <p>{a.text}</p>
            <SourceTag provenance={a.provenance} />
          </li>
        ))}
        {qa.live && (
          <li className="answer">
            <p className="answer-q">{qa.live.question}</p>
            <p>{qa.live.text || <span className="muted">正在回答…</span>}</p>
          </li>
        )}
      </ul>
      <form className="row ask" onSubmit={(e) => void submit(e)}>
        <input
          className="input"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="例如：这单该先通知谁？"
          maxLength={500}
          aria-label="关于这张工单的问题"
        />
        <button className="btn btn-primary" disabled={qa.busy || !question.trim()}>
          {qa.busy ? (
            <>
              <Spinner /> 回答中
            </>
          ) : (
            "提问"
          )}
        </button>
      </form>
    </section>
  );
}

/** 删除这类不能撤销的操作：第一次点只是变成确认，三秒内再点才执行。不用浏览器的弹窗。 */
function ConfirmButton(props: { label: string; confirmLabel: string; onConfirm: () => void }) {
  const [armed, setArmed] = useState(false);

  useEffect(() => {
    if (!armed) return;
    const timer = window.setTimeout(() => setArmed(false), 3000); // audit: ok（确认按钮三秒后复位，不是假装思考）
    return () => window.clearTimeout(timer);
  }, [armed]);

  return (
    <button
      className={`btn btn-ghost danger ${armed ? "is-armed" : ""}`}
      onClick={() => (armed ? props.onConfirm() : setArmed(true))}
    >
      {armed ? props.confirmLabel : props.label}
    </button>
  );
}
