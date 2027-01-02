import { api, SourceTag, Spinner, useToast } from "@saig/ui";
import { useState } from "react";
import { CampusMap } from "./CampusMap";
import { checkMandate, fingerprint } from "./keys";
import { STATE_TEXT, STATUS_TEXT, type ErrandDetail, type Message, type Place, type Profile, type Task } from "./types";

const STEPS = ["确认任务卡", "问人", "确认约定", "取货送达", "确认收货"];
const STEP_OF: Record<ErrandDetail["status"], number> = {
  awaiting_owner: 0,
  dispatching: 1,
  negotiating: 2,
  in_progress: 3,
  delivered: 4,
  completed: 5,
  failed: 1,
  cancelled: 0,
};
const STAGE_NEXT: Record<string, { stage: string; label: string }> = {
  agreed: { stage: "picked_up", label: "东西取到了" },
  picked_up: { stage: "on_the_way", label: "我在路上了" },
  on_the_way: { stage: "delivered", label: "送到了" },
};
const CUSTODY = {
  device: "主人手机本机签名",
  custodial: "本站代签",
  declared: "对方声明，无签名",
};
const MANDATE_IN: Record<string, string> = {
  "errand.offer": "发起方主人同意发单并冻结积分",
  "errand.accept": "接单方主人同意接单并当面交接",
  "errand.confirm": "发起方主人确认这一版约定",
  "errand.receipt": "发起方主人确认收货并放款",
};

type Check = { label: string; note: string; ok: boolean | null };

function pick(source: Record<string, unknown>, keys: string[]): Record<string, unknown> {
  return Object.fromEntries(keys.map((key) => [key, source[key]]));
}

/** 一张互助单的全部经过。``me`` 是正在看的人：发起方看到每个被问的人，被问的人只看到自己这一路。 */
export function ErrandCard({
  errand,
  me,
  people,
  places,
  onChanged,
}: {
  errand: ErrandDetail;
  me: string;
  people: Map<string, Profile>;
  places: Place[];
  onChanged: () => void;
}) {
  const toast = useToast();
  const [raw, setRaw] = useState(false);
  const [busy, setBusy] = useState(false);
  const [checks, setChecks] = useState<Check[] | null>(null);
  const mine = errand.requester_id === me;
  const name = (id: string | null) => (id ? (people.get(id)?.name ?? id) : "");
  const deal = errand.tasks.find((t) => t.id === errand.task_id);
  const card = errand.card;
  const closed = errand.status === "failed" || errand.status === "cancelled";
  const step = STEP_OF[errand.status];
  const others = errand.helper_id ? errand.tasks.filter((t) => t.id !== errand.task_id) : [];
  const helping = errand.helper_id === me && errand.status === "in_progress" && deal;
  const next = helping ? STAGE_NEXT[deal.stage] : undefined;

  const act = async (run: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await run();
      onChanged();
    } catch (err) {
      toast.error(err);
    } finally {
      setBusy(false);
    }
  };

  const verify = async () => {
    const terms = errand.terms;
    if (!terms) return;
    const { hash, ...body } = terms;
    const sealed = (await fingerprint(body)) === hash;
    const results: Check[] = [
      {
        label: `约定指纹 ${hash} 和约定内容`,
        note: sealed ? "一致" : "不一致",
        ok: sealed,
      },
    ];
    for (const message of errand.messages.filter((m) => m.task_id === errand.task_id)) {
      const data = message.wire.parts.find((p) => p.data?.consent)?.data;
      if (!data?.consent) continue;
      const consent = {
        ...data.consent,
        signingInput: data.consent.signingInput ?? data.consent.signing_input,
      };
      // 发单那一份签的是任务卡；之后三份签的是这一版约定
      const offer = message.kind === "errand.offer" ? pick(data, ["item", "pickup", "dropoff", "deadline", "fee", "note"]) : null;
      const expect = offer
        ? {
            owner: message.sender_id,
            fee: Number(offer.fee),
            subject: await fingerprint(offer),
          }
        : { owner: message.sender_id, fee: terms.fee, subject: hash };
      const found = await checkMandate(consent, expect);
      const key = found.keyId ? `，钥匙 ${found.keyId}${found.mine ? "，就是这台手机里的那一把" : ""}` : "";
      const note = found.ok === null ? "没有签名可验" : found.ok ? `签名有效，签的金额和内容都对得上${key}` : `${found.problem}${key}`;
      results.push({
        label: `${MANDATE_IN[message.kind] ?? message.kind}（${CUSTODY[consent.custody]}）`,
        note,
        ok: found.ok,
      });
    }
    setChecks(results);
  };

  const lines = errand.tasks.map((task) => ({
    from: people.get(task.agent_id)?.dorm ?? "",
    to: card.pickup,
    tone: task.id === errand.task_id ? ("go" as const) : task.state === "TASK_STATE_REJECTED" ? ("no" as const) : ("ask" as const),
  }));

  return (
    <article className={`card errand stack ${closed ? "is-closed" : ""}`} data-status={errand.status}>
      <header className="row errand-head">
        <div>
          <strong>
            {card.item} · {card.pickup} → {card.dropoff}
          </strong>
          <p className="muted small">
            {mine ? "我发起的" : `${name(errand.requester_id)}发起的`} · {card.deadline} 前 · {errand.terms?.fee ?? card.fee} 分{card.note && ` · ${card.note}`}
          </p>
        </div>
        <span className={`pill ${errand.status === "completed" ? "pill-ok" : closed ? "pill-warn" : ""}`}>{STATUS_TEXT[errand.status]}</span>
      </header>

      {mine && (
        <>
          <ol className="steps" aria-label="进度">
            {STEPS.map((label, index) => (
              <li key={label} className={index < step ? "done" : index === step && !closed ? "now" : ""}>
                {label}
              </li>
            ))}
          </ol>
          <p className="muted small">
            你的原话：“{errand.raw_text}” <SourceTag provenance={errand.provenance} />
            {errand.guessed.length > 0 && " 你没说的部分豚豚补了默认值，发出去前可以改。"}
          </p>
        </>
      )}
      {closed && errand.closed_reason && <p className="notice">{errand.closed_reason}</p>}

      {errand.tasks.length > 0 && <CampusMap places={places} lines={lines} marks={{ [card.pickup]: "取", [card.dropoff]: "送" }} />}

      {helping && next && (
        <button
          className="btn btn-primary"
          disabled={busy}
          onClick={() =>
            void act(() =>
              api.post(`api/errands/${errand.id}/progress`, {
                student_id: me,
                stage: next.stage,
              }),
            )
          }
        >
          {busy && <Spinner />}
          {next.label}
        </button>
      )}

      {errand.tasks
        .filter((task) => !errand.helper_id || task.id === errand.task_id)
        .map((task) => (
          <TaskThread key={task.id} task={task} errand={errand} people={people} raw={raw} chosen={task.id === errand.task_id} />
        ))}
      {others.length > 0 && (
        <details className="others">
          <summary>还问过 {others.length} 位同学的豚豚</summary>
          <div className="stack">
            {others.map((task) => (
              <TaskThread key={task.id} task={task} errand={errand} people={people} raw={raw} chosen={false} />
            ))}
          </div>
        </details>
      )}

      {errand.status === "completed" && (
        <div className="receipt stack">
          <div className="row">
            <strong>完成回执</strong>
            <button className="btn" onClick={() => void verify()}>
              在本机验证四次主人点头
            </button>
          </div>
          <p className="muted small">
            成交 {errand.terms?.fee} 分，约定指纹 <code>{errand.terms?.hash}</code>
            。验证在你的浏览器里进行，不问服务器：查签名、签的人、签的金额、签的是不是这一版约定。 钥匙后面的 8
            位是它的编号，和对方当面对一下，就知道是不是对方手机里那一把。
          </p>
          {checks && (
            <ul className="checks">
              {checks.map((check, index) => (
                <li key={index} className={check.ok === false ? "bad" : "good"}>
                  <span aria-hidden>{check.ok === false ? "✕" : check.ok === null ? "○" : "✓"}</span> {check.label}：{check.note}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <footer className="row errand-foot">
        {errand.tasks.length > 0 && (
          <button className="btn btn-ghost small" onClick={() => setRaw((value) => !value)} aria-pressed={raw}>
            {raw ? "收起原始消息" : "看豚豚之间的原始消息（A2A）"}
          </button>
        )}
        {mine && ["awaiting_owner", "dispatching", "negotiating", "in_progress"].includes(errand.status) && (
          <button
            className="btn btn-ghost small"
            disabled={busy}
            onClick={() =>
              void act(() =>
                api.post(`api/errands/${errand.id}/cancel`, {
                  student_id: me,
                }),
              )
            }
          >
            撤回这一单
          </button>
        )}
      </footer>
    </article>
  );
}

function TaskThread({ task, errand, people, raw, chosen }: { task: Task; errand: ErrandDetail; people: Map<string, Profile>; raw: boolean; chosen: boolean }) {
  const agent = people.get(task.agent_id);
  const messages = errand.messages.filter((m) => m.task_id === task.id);
  return (
    <section className={`thread ${chosen ? "is-chosen" : ""}`} aria-label={`和${agent?.name ?? task.agent_id}的豚豚的对话`}>
      <div className="row thread-head">
        <span>
          <strong>{agent?.name ?? task.agent_id}</strong>的豚豚{" "}
          <span className="muted small">
            第 {task.round} 轮 · {task.reasons.join("，")}
          </span>
        </span>
        <span className={`badge ${task.state === "TASK_STATE_REJECTED" || task.state === "TASK_STATE_CANCELED" ? "" : "badge-ok"}`}>
          {STATE_TEXT[task.state] ?? task.state}
        </span>
      </div>
      <ul className="chat">
        {messages.map((message) => (
          <Bubble key={message.id} message={message} own={message.sender_id === errand.requester_id} raw={raw} />
        ))}
      </ul>
    </section>
  );
}

function Bubble({ message, own, raw }: { message: Message; own: boolean; raw: boolean }) {
  return (
    <li className={`bubble ${own ? "own" : ""}`}>
      <p>{message.persona ? <span className="typing" aria-label="正在组织语言" /> : message.text}</p>
      <p className="bubble-meta">
        {message.kind !== "text" && <code>{message.kind}</code>}
        {!message.persona && <SourceTag provenance={message.provenance} />}
      </p>
      {raw && <pre className="wire">{JSON.stringify(message.wire, null, 2)}</pre>}
    </li>
  );
}
