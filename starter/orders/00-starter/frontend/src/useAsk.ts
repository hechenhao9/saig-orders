import { streamText, useToast, type Provenance } from "@saig/ui";
import { useCallback, useEffect, useRef, useState } from "react";

export type AskState = {
  question: string;
  answer: string;
  provenance: Provenance | null;
  busy: boolean;
  setQuestion: (text: string) => void;
  ask: (ticketId: number, text: string) => Promise<void>;
  reset: () => void;
};

/** “问问 AI”的状态。放在页面顶层，详情页里手动提问和“评委体验”自动提问走的是同一条路。 */
export function useAsk(): AskState {
  const toast = useToast();
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [provenance, setProvenance] = useState<Provenance | null>(null);
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  const reset = useCallback(() => {
    abort.current?.abort();
    setQuestion("");
    setAnswer("");
    setProvenance(null);
  }, []);

  const ask = useCallback(
    async (ticketId: number, text: string) => {
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      setQuestion(text);
      setAnswer("");
      setProvenance(null);
      setBusy(true);
      try {
        const source = await streamText(
          `api/tickets/${ticketId}/ask`,
          { text },
          (piece) => setAnswer((prev) => prev + piece),
          ctrl.signal,
        );
        setProvenance(source);
      } catch (err) {
        if (!ctrl.signal.aborted) toast.error(err);
      } finally {
        if (abort.current === ctrl) setBusy(false);
      }
    },
    [toast],
  );

  return { question, answer, provenance, busy, setQuestion, ask, reset };
}
