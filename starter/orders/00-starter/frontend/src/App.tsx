import { api, Empty, JudgeTour, useToast, type TourStep } from "@saig/ui";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Composer, EXAMPLE } from "./Composer";
import { useSelectedTicket } from "./route";
import { TicketDetail } from "./TicketDetail";
import { TicketList } from "./TicketList";
import type { Ticket } from "./types";
import { useAsk } from "./useAsk";

const TOUR_QUESTION = "这单该先通知谁？";

export function App() {
  const toast = useToast();
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [selectedId, select] = useSelectedTicket();
  const qa = useAsk(selectedId);
  const { ask } = qa;

  useEffect(() => {
    const ctrl = new AbortController();
    api.get<Ticket[]>("api/tickets", ctrl.signal).then(setTickets, (err: unknown) => {
      if (!ctrl.signal.aborted) toast.error(err);
    });
    return () => ctrl.abort();
  }, [toast]);

  const selected = tickets?.find((t) => t.id === selectedId) ?? null;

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

  const onDeleted = useCallback(
    (id: number) => {
      setTickets((list) => (list ?? []).filter((t) => t.id !== id));
      select(null);
    },
    [select],
  );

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
        title: `就工单追问：“${TOUR_QUESTION}”，回答只依据工单，答完入库`,
        run: async (ticket) => {
          select(ticket!.id); // 评委中途点到别处也拉回这张工单，回答才看得见
          await ask(ticket!.id, TOUR_QUESTION);
          return ticket;
        },
      },
    ],
    [ask, onCreated, onChanged, select],
  );

  return (
    <div className="stack">
      <JudgeTour steps={tour} initial={null} />
      <div className={`layout ${selected ? "has-detail" : ""}`}>
        <div className="stack list-pane">
          <Composer onCreated={onCreated} />
          {tickets === null && <p className="muted">正在加载…</p>}
          {tickets?.length === 0 && (
            <Empty title="还没有工单" hint="在上面用一句话描述问题，或者点“评委体验”的开始。" />
          )}
          {tickets && tickets.length > 0 && <TicketList tickets={tickets} selectedId={selectedId} onSelect={select} />}
        </div>
        {selected && (
          <TicketDetail ticket={selected} qa={qa} onChanged={onChanged} onDeleted={onDeleted} onBack={() => select(null)} />
        )}
        {tickets && selectedId !== null && !selected && (
          <div className="card stack">
            <Empty title="没有这张工单" hint="可能已经被删除了。" />
            <button className="btn" onClick={() => select(null)}>
              返回列表
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
