import { SourceTag, Spinner, useToast } from "@saig/ui";
import { useState } from "react";
import { answer, type Answer } from "./actions";
import type { Ask, Me } from "./types";

const TITLE: Record<Ask["kind"], string> = {
  confirm_card: "豚豚想确认：这样发出去可以吗",
  accept_offer: "有同学想请你帮忙",
  confirm_terms: "有人愿意接，确认这一版约定吗",
  confirm_delivery: "对方说送到了",
  rate: "给对方打个分",
};

const APPROVE: Record<Ask["kind"], string> = {
  confirm_card: "确认，去找人",
  accept_offer: "我接",
  confirm_terms: "确认约定",
  confirm_delivery: "收到了，放款",
  rate: "提交评价",
};

const DECLINE: Record<Ask["kind"], string> = {
  confirm_card: "不发了",
  accept_offer: "不接",
  confirm_terms: "不要这一版",
  confirm_delivery: "还没收到",
  rate: "跳过",
};

/**
 * 一条要主人拿主意的事。花钱和见面各有一个勾选框，默认不勾：
 * 必须主人自己勾上才能点同意，豚豚和页面都不会替他勾。
 */
export function AskCard({ ask, me, onDone }: { ask: Ask; me: Me; onDone: () => void }) {
  const toast = useToast();
  const [spend, setSpend] = useState(false);
  const [meet, setMeet] = useState(false);
  // 输入框里是什么就存什么（可以先清空再打字）；算数时再看它是不是 1 到 50 的整数
  const [feeText, setFeeText] = useState(String(Math.max(ask.payload.offer?.fee ?? 0, me.min_fee)));
  const fee = Number(feeText);
  const feeValid = ask.kind !== "accept_offer" || (Number.isInteger(fee) && fee >= 1 && fee <= 50);
  const [stars, setStars] = useState(5);
  const [busy, setBusy] = useState<string | null>(null);

  const needSpend = ask.scope.includes("spend");
  const needMeet = ask.scope.includes("meet");
  const ready = (!needSpend || spend) && (!needMeet || meet);
  const offered = ask.payload.offer?.fee;
  const amount = ask.payload.terms?.fee ?? offered;

  const submit = async (body: Answer, label: string) => {
    setBusy(label);
    try {
      await answer(ask, body);
      onDone();
    } catch (err) {
      toast.error(err);
    } finally {
      setBusy(null);
    }
  };

  const approve = () => {
    if (ask.kind === "rate") return submit({ decision: "approve", stars }, "approve");
    const counter = ask.kind === "accept_offer" && fee !== offered;
    return submit({ decision: counter ? "counter" : "approve", spend, meet, fee: counter ? fee : undefined }, "approve");
  };

  return (
    <section className="card ask stack" data-ask={ask.kind} aria-label={TITLE[ask.kind]}>
      <div className="row ask-head">
        <strong>{TITLE[ask.kind]}</strong>
        {ask.persona ? <Spinner label="豚豚在组织语言" /> : ask.provenance && <SourceTag provenance={ask.provenance} />}
      </div>
      <p className="ask-prompt">{ask.prompt}</p>

      {ask.kind === "accept_offer" && (
        <label className="row fee-row">
          <span>我想要</span>
          <input
            className="input fee-input"
            type="number"
            inputMode="numeric"
            min={1}
            max={50}
            value={feeText}
            onChange={(event) => setFeeText(event.target.value)}
            aria-invalid={!feeValid}
            aria-label="我想要的跑腿费"
          />
          <span>分{feeValid && fee !== offered && <span className="muted">（对方出 {offered} 分，这算还价，要对方主人同意）</span>}</span>
        </label>
      )}

      {ask.kind === "rate" && (
        <div className="row stars" role="radiogroup" aria-label="评分">
          {[1, 2, 3, 4, 5].map((n) => (
            <button key={n} className="star" role="radio" aria-checked={stars === n} aria-label={`${n} 星`} onClick={() => setStars(n)}>
              {n <= stars ? "★" : "☆"}
            </button>
          ))}
        </div>
      )}

      {(needSpend || needMeet) && (
        <div className="stack consent">
          {needSpend && (
            <label className="check">
              <input type="checkbox" checked={spend} onChange={(event) => setSpend(event.target.checked)} />
              <span>
                {ask.kind === "confirm_delivery" ? `我同意把 ${amount} 分付给对方` : `我同意为这单冻结 ${amount ?? ""} 分`}
              </span>
            </label>
          )}
          {needMeet && (
            <label className="check">
              <input type="checkbox" checked={meet} onChange={(event) => setMeet(event.target.checked)} />
              <span>我同意和对方当面交接</span>
            </label>
          )}
          <p className="muted small">
            {me.signing === "device"
              ? "点同意时，这台手机会用只存在本机的钥匙签名。服务器没有这把钥匙，替你点不了。"
              : "这台设备不支持本机签名，这次同意由服务器代签，并会如实标注。"}
          </p>
        </div>
      )}

      <div className="row ask-actions">
        <button className="btn btn-primary" disabled={!ready || !feeValid || busy !== null} onClick={() => void approve()}>
          {busy === "approve" && <Spinner />}
          {ask.kind === "accept_offer" && feeValid && fee !== offered ? `还价 ${fee} 分` : APPROVE[ask.kind]}
        </button>
        <button className="btn" disabled={busy !== null} onClick={() => void submit({ decision: "decline" }, "decline")}>
          {busy === "decline" && <Spinner />}
          {DECLINE[ask.kind]}
        </button>
      </div>
      {!feeValid && <p className="muted small">跑腿费填 1 到 50 之间的整数。</p>}
      {feeValid && !ready && <p className="muted small">先把上面的勾选框亲手勾上，才能同意。</p>}
    </section>
  );
}
