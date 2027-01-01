import { api, Empty, useToast } from "@saig/ui";
import { useEffect, useState } from "react";
import { Composer } from "./Composer";
import { TicketDetail } from "./TicketDetail";
import { TicketList } from "./TicketList";
import type { Ticket } from "./types";

export function App() {
  const toast = useToast();
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    api.get<Ticket[]>("api/tickets", ctrl.signal).then(setTickets, (err: unknown) => {
      if (!ctrl.signal.aborted) toast.error(err);
    });
    return () => ctrl.abort();
  }, [toast]);

  const selected = tickets?.find((t) => t.id === selectedId) ?? null;

  const onCreated = (ticket: Ticket) => {
    setTickets((list) => [ticket, ...(list ?? [])]);
    setSelectedId(ticket.id);
  };

  const onChanged = (ticket: Ticket) => {
    setTickets((list) => (list ?? []).map((t) => (t.id === ticket.id ? ticket : t)));
  };

  return (
    <div className={`layout ${selected ? "has-detail" : ""}`}>
      <div className="stack list-pane">
        <Composer onCreated={onCreated} />
        {tickets === null && <p className="muted">正在加载…</p>}
        {tickets?.length === 0 && (
          <Empty title="还没有工单" hint="在上面用一句话描述问题，AI 会整理成工单。" />
        )}
        {tickets && tickets.length > 0 && (
          <TicketList tickets={tickets} selectedId={selectedId} onSelect={setSelectedId} />
        )}
      </div>
      {selected && (
        <TicketDetail
          key={selected.id}
          ticket={selected}
          onChanged={onChanged}
          onBack={() => setSelectedId(null)}
        />
      )}
    </div>
  );
}
