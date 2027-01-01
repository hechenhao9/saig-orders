import { api, streamText } from "@saig/ui";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Answer } from "./types";

type Live = { ticketId: number; question: string; text: string };
type History = { ticketId: number; items: Answer[] };

export type AskState = {
  /** 这张工单已经答完并入库的问答，旧的在前。 */
  history: Answer[];
  /** 正在流式输出的这一条；没有在答时为 null。 */
  live: { question: string; text: string } | null;
  busy: boolean;
  /** 提问。答完后回答已经入库并出现在 history 里；失败会抛出，由调用方决定怎么提示。 */
  ask: (ticketId: number, question: string) => Promise<void>;
};

/**
 * “问问 AI”的状态。放在页面顶层，详情页里手动提问和“评委体验”自动提问走的是同一条路。
 * 每份状态都带着它属于哪张工单，切换工单时不用清空，只显示对得上的那一份。
 */
export function useAsk(ticketId: number | null): AskState {
  const [history, setHistory] = useState<History | null>(null);
  const [live, setLive] = useState<Live | null>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    if (ticketId === null) return;
    const ctrl = new AbortController();
    api.get<Answer[]>(`api/tickets/${ticketId}/answers`, ctrl.signal).then(
      (items) => setHistory({ ticketId, items }),
      () => {}, // 历史问答读不到不挡主流程，页面上就是没有历史
    );
    return () => {
      ctrl.abort();
      abort.current?.abort(); // 换了工单，上一张没答完的不再接着读
    };
  }, [ticketId]);

  const ask = useCallback(
    async (id: number, question: string) => {
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      setLive({ ticketId: id, question, text: "" });
      try {
        await streamText(
          `api/tickets/${id}/ask`,
          { text: question },
          (piece) => setLive((now) => (now && now.ticketId === id ? { ...now, text: now.text + piece } : now)),
          ctrl.signal,
        );
        // 服务端答完才入库，这里读回来的就是刚才那条
        const items = await api.get<Answer[]>(`api/tickets/${id}/answers`);
        setHistory({ ticketId: id, items });
      } catch (err) {
        if (!ctrl.signal.aborted) throw err;
      } finally {
        if (abort.current === ctrl) setLive(null);
      }
    },
    [],
  );

  const mine = live && live.ticketId === ticketId ? live : null;
  return {
    history: history && history.ticketId === ticketId ? history.items : [],
    live: mine,
    busy: mine !== null,
    ask,
  };
}
