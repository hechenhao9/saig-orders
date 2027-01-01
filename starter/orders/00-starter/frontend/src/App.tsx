import { api, Empty, JudgeTour, useToast, type TourStep } from "@saig/ui";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Composer, EXAMPLE } from "./Composer";
import { TicketDetail } from "./TicketDetail";
import { TicketList } from "./TicketList";
import type { Ticket } from "./types";
import { useAsk } from "./useAsk";

const TOUR_QUESTION = "这单该先通知谁？";

export function App() {
  const toast = useToast();
  const qa = useAsk();
  const { ask, reset } = qa;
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

  const select = useCallback(
    (id: number | null) => {
      reset();
      setSelectedId(id);
    },
    [reset],
  );

  const onCreated = useCallback(
    (ticket: Ticket) => {
      setTickets((list) => [ticket, ...(list ?? [])]);
      select(ticket.id);
    },
    [select],
  );

  const onChanged = useCallback((ticket: Ticket) => {
    setTickets((list) => (list ?? []).map((t) => (t.id === ticket.id ? ticket : t)));
  }, []);

  // 每一步对应 acceptance.toml 里的一条验收标准，调的都是真实接口
  const tour = useMemo<TourStep<Ticket | null>[]>(
    () => [
      {
        title: "一句话建单：大模型整理出标题、类别、紧急程度和处理步骤",
        run: async () => {
          const ticket = await api.post<Ticket>("api/tickets", { text: EXAMPLE });
          onCreated(ticket);
          return ticket;
        },
      },
      {
        title: "入库并更新状态：改为“处理中”，刷新后仍在",
        run: async (ticket) => {
          const updated = await api.patch<Ticket>(`api/tickets/${ticket!.id}`, { status: "doing" });
          onChanged(updated);
          return updated;
        },
      },
      {
        title: `就工单追问：“${TOUR_QUESTION}”，回答只依据工单`,
        run: async (ticket) => {
          await ask(ticket!.id, TOUR_QUESTION);
          return ticket;
        },
      },
    ],
    [ask, onCreated, onChanged],
  );

  return (
    <div className={`layout ${selected ? "has-detail" : ""}`}>
      <div className="stack list-pane">
        <JudgeTour steps={tour} initial={null} />
        <Composer onCreated={onCreated} />
        {tickets === null && <p className="muted">正在加载…</p>}
        {tickets?.length === 0 && (
          <Empty title="还没有工单" hint="在上面用一句话描述问题，AI 会整理成工单。" />
        )}
        {tickets && tickets.length > 0 && (
          <TicketList tickets={tickets} selectedId={selectedId} onSelect={select} />
        )}
      </div>
      {selected && <TicketDetail ticket={selected} qa={qa} onChanged={onChanged} onBack={() => select(null)} />}
    </div>
  );
}
