import { STATUS_LABEL, URGENCY_LABEL, type Ticket } from "./types";

type Props = { tickets: Ticket[]; selectedId: number | null; onSelect: (id: number) => void };

export function TicketList({ tickets, selectedId, onSelect }: Props) {
  return (
    <ul className="ticket-list" aria-label="工单列表">
      {tickets.map((t) => (
        <li key={t.id}>
          <button
            className={`card ticket-item ${t.id === selectedId ? "is-selected" : ""}`}
            onClick={() => onSelect(t.id)}
            aria-current={t.id === selectedId ? "true" : undefined}
          >
            <span className="ticket-title">{t.title}</span>
            <span className="row">
              <span className={`badge ${t.urgency === "high" ? "badge-danger" : ""}`}>
                {URGENCY_LABEL[t.urgency]}
              </span>
              <span className="badge">{t.category}</span>
              <span className={`badge ${t.status === "done" ? "badge-ok" : ""}`}>{STATUS_LABEL[t.status]}</span>
              {t.has_photo && <span className="badge">有照片</span>}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
