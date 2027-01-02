import { SourceTag, Spinner, useToast } from "@saig/ui";
import { useState } from "react";
import { CampusMap } from "./CampusMap";
import { useDevView } from "./prefs";
import { open, type Phone } from "./session";
import { STATE_TEXT, STATUS_FOR_HELPER, STATUS_TEXT, type ErrandDetail, type Jwks, type Message, type Place, type Profile, type Task } from "./types";
import { verifyReceipt, type Check } from "./verify";

const STEPS = ["确认发单", "问人", "确认约定", "取货送达", "确认收货"];
const STEP_OF: Record<ErrandDetail["status"], number> = {
  awaiting_owner: 0,
  dispatching: 1,
  negotiating: 2,
  in_progress: 3,
  delivered: 4,
  disputed: 4,
  completed: 5,
  failed: 1,
  cancelled: 0,
};
const STAGE_NEXT: Record<string, { stage: string; label: string }> = {
  agreed: { stage: "picked_up", label: "东西取到了" },
  picked_up: { stage: "on_the_way", label: "我在路上了" },
  on_the_way: { stage: "delivered", label: "送到一楼大厅了" },
};
const OVERDUE_GRACE = 15; // 过了约定时间这么多分钟还没送到，发起方可以撤单。能不能撤由后端说了算，这里只用来写提示
const PINNED = "tuntun-platform-keys";

/**
 * 平台的公钥，第一次见到时存在这台设备上，之后只认存下的这一份：
 * 验回执时不用和回执一起拿到的钥匙，不然等于让被检查的人自己出示标准答案。
 */
async function pinnedKeys(): Promise<{ jwks: Jwks; since: string; fresh: boolean }> {
  try {
    const saved = window.localStorage.getItem(PINNED);
    if (saved) return { ...(JSON.parse(saved) as { jwks: Jwks; since: string }), fresh: false };
  } catch {
    // 存不了就每次现取，并如实告诉主人
  }
  const jwks = await open.get<Jwks>(".well-known/jwks.json");
  const since = new Date().toISOString();
  try {
    window.localStorage.setItem(PINNED, JSON.stringify({ jwks, since }));
  } catch {
    // 同上
  }
  return { jwks, since, fresh: true };
}

/** 一张互助单的全部经过。``me`` 是正在看的人：发起方看到每个被问的人，被问的人只看到自己这一路。 */
export function ErrandCard({
  errand,
  me,
  phone,
  people,
  places,
  pacing,
  onChanged,
}: {
  errand: ErrandDetail;
  me: string;
  phone: Phone;
  people: Map<string, Profile>;
  places: Place[];
  /** 问人的节奏：每轮几位、最多几轮、每位主人多久不回算没看到。等的时候告诉主人还要等多久。 */
  pacing: { roundSize: number; maxRounds: number; replySeconds: number };
  onChanged: () => void;
}) {
  const toast = useToast();
  const [raw, setRaw] = useState(false);
  const [busy, setBusy] = useState(false);
  const [spentText, setSpentText] = useState("");
  const [checks, setChecks] = useState<{ list: Check[]; since: string; fresh: boolean } | null>(null);
  const [dev] = useDevView();
  const [note, setNote] = useState("");
  const [quitting, setQuitting] = useState(false);
  const mine = errand.requester_id === me;
  const name = (id: string | null) => (id ? (people.get(id)?.name ?? "外部豚豚的主人") : "");
  const deal = errand.tasks.find((t) => t.id === errand.task_id);
  const card = errand.card;
  const terms = errand.terms;
  const closed = errand.status === "failed" || errand.status === "cancelled";
  const step = STEP_OF[errand.status];
  // 摊开的只有还在说话的那几路：成交的那一位，或者这一轮还没回话的。回绝了的收起来，一张问了 12 位的单不会拉成十几屏
  const over = (t: Task) => ["TASK_STATE_REJECTED", "TASK_STATE_CANCELED", "TASK_STATE_FAILED"].includes(t.state);
  const front = errand.helper_id ? errand.tasks.filter((t) => t.id === errand.task_id) : closed ? [] : errand.tasks.filter((t) => !over(t));
  const others = errand.tasks.filter((t) => !front.includes(t));
  const helping = errand.helper_id === me && errand.status === "in_progress" && deal;
  const next = helping ? STAGE_NEXT[deal.stage] : undefined;
  const cap = terms?.goods ?? 0;
  const delivering = next?.stage === "delivered" && cap > 0;
  const spent = spentText.trim() === "" ? null : Number(spentText);
  const spentOk = !delivering || (spent !== null && Number.isInteger(spent) && spent >= 0 && spent <= cap);
  const canCancel = mine && errand.cancellable;
  const party = mine || errand.helper_id === me;
  const canTalk = party && ["in_progress", "delivered", "disputed"].includes(errand.status);
  const canQuit = helping && deal.stage === "agreed";
  const other = mine ? name(errand.helper_id) : name(errand.requester_id);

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
    if (!errand.receipt) return;
    try {
      const { jwks, since, fresh } = await pinnedKeys();
      setChecks({ list: await verifyReceipt(errand.receipt, jwks), since, fresh });
    } catch (err) {
      toast.error(err);
    }
  };

  const lines = errand.tasks.map((task) => ({
    from: people.get(task.agent_id)?.dorm ?? "",
    to: card.pickup,
    tone: task.id === errand.task_id ? ("go" as const) : task.state === "TASK_STATE_REJECTED" ? ("no" as const) : ("ask" as const),
  }));
  const fee = terms?.fee ?? card.fee;
  const status = mine ? STATUS_TEXT[errand.status] : STATUS_FOR_HELPER[errand.status];

  return (
    <article className={`card errand stack ${closed ? "is-closed" : ""}`} data-status={errand.status}>
      <header className="errand-head">
        <span className={`pill ${errand.status === "completed" ? "pill-ok" : closed || errand.status === "disputed" ? "pill-warn" : ""}`}>{status}</span>
        <strong>
          {card.item} · {card.pickup} → {card.dropoff}
        </strong>
        <p className="muted small">
          {mine ? "我发起的" : `${name(errand.requester_id)}发起的`} · {card.deadline} 前 · 跑腿费 {fee} 分
          {cap > 0 || card.goods > 0 ? ` · 代垫最多 ${terms ? cap : card.goods} 分` : ""}
          {card.note && ` · ${card.note}`}
        </p>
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
            你的原话：“{errand.raw_text}” {dev && <SourceTag provenance={errand.provenance} />}
          </p>
          {errand.status === "dispatching" && (
            <p className="small" data-waiting>
              正在问第 {errand.round} 轮（最多 {pacing.maxRounds} 轮，每轮最多 {pacing.roundSize} 位）。每位主人最多有 {pacing.replySeconds}{" "}
              秒回话，这一轮都没接就问下一轮；到 {card.deadline} 还没成交，或者问遍了没人接，冻结的积分自动退回。
            </p>
          )}
          {errand.frozen > 0 && <p className="small">现在为这一单冻结着 {errand.frozen} 分。</p>}
        </>
      )}
      {errand.code && (errand.status === "in_progress" || mine) && !closed && errand.status !== "completed" && (
        <p className="notice small">
          取件码 <code>{errand.code}</code>
          {mine ? "：只在成交后发给接单的那一位，别人看不到。" : "：对方只发给了你，取完就不用留着了。"}
        </p>
      )}
      {(closed || errand.status === "completed" || errand.status === "disputed") && errand.closed_reason && (
        <p className={errand.status === "completed" ? "muted small" : "notice"}>{errand.closed_reason}</p>
      )}
      {mine && errand.retry_fee !== null && (
        <div className="row retry">
          <button
            className="btn btn-primary"
            disabled={busy}
            onClick={() => void act(() => phone.post(`api/errands/${errand.id}/retry`, { fee: errand.retry_fee }))}
          >
            {busy && <Spinner />}
            加到 {errand.retry_fee} 分再问一次
          </button>
          <span className="muted small">内容不变，只改跑腿费。会出一张新任务卡，你确认了才去问人。</span>
        </div>
      )}
      {errand.retry_of && errand.status === "awaiting_owner" && <p className="muted small">这是上一张没成的单加价重发的。</p>}
      {errand.status === "disputed" && !mine && <p className="notice">对方提出了异议，这笔积分先冻结着，等人工处理。处理结果会记在这一单和你的流水里。</p>}
      {errand.dispute_note && party && <p className="notice small">{errand.dispute_note}</p>}
      {errand.status === "in_progress" && errand.overdue_minutes > 0 && (
        <p className="notice small" role="status">
          已经过了约定时间 {errand.overdue_minutes} 分钟。
          {mine
            ? errand.cancellable
              ? "你现在可以撤单，积分全部退回。"
              : `再过 ${Math.max(1, OVERDUE_GRACE - errand.overdue_minutes)} 分钟还没送到，你可以撤单拿回积分。`
            : `超过 ${OVERDUE_GRACE} 分钟对方可以撤单，你会留一条没送到的记录。`}
        </p>
      )}

      {errand.tasks.length > 0 && <CampusMap places={places} lines={lines} marks={{ [card.pickup]: "取", [card.dropoff]: "送" }} />}

      {helping && next && (
        <div className="stack">
          {delivering && (
            <label className="row fee-row">
              <span>我实际垫了</span>
              <input
                className="input fee-input"
                type="number"
                inputMode="numeric"
                min={0}
                max={cap}
                value={spentText}
                aria-invalid={!spentOk}
                aria-label="实际垫了多少分"
                onChange={(e) => setSpentText(e.target.value)}
              />
              <span>分（约定最多 {cap} 分，对方确认收货后连跑腿费一起给你）</span>
            </label>
          )}
          <button
            className="btn btn-primary"
            disabled={busy || !spentOk}
            onClick={() => void act(() => phone.post(`api/errands/${errand.id}/progress`, { stage: next.stage, spent: delivering ? spent : 0 }))}
          >
            {busy && <Spinner />}
            {next.label}
          </button>
          {canQuit &&
            (quitting ? (
              <div className="row">
                <button className="btn" disabled={busy} onClick={() => void act(() => phone.post(`api/errands/${errand.id}/withdraw`))}>
                  确定退出这一单
                </button>
                <button className="btn btn-ghost" disabled={busy} onClick={() => setQuitting(false)}>
                  我还是去
                </button>
                <span className="muted small">退出后对方的豚豚接着问别人；你会留一条“接了又退”的记录。</span>
              </div>
            ) : (
              <button className="btn btn-ghost small" disabled={busy} onClick={() => setQuitting(true)}>
                临时去不了了
              </button>
            ))}
        </div>
      )}

      {canTalk && (
        <form
          className="row say"
          onSubmit={(event) => {
            event.preventDefault();
            void act(async () => {
              await phone.post(`api/errands/${errand.id}/notes`, { text: note.trim() });
              setNote("");
            });
          }}
        >
          <input
            className="input"
            value={note}
            maxLength={80}
            aria-label={`给${other}捎一句话`}
            placeholder={`给${other}捎一句话（卖完了换什么、到楼下了）`}
            onChange={(event) => setNote(event.target.value)}
          />
          <button className="btn" disabled={busy || note.trim().length === 0}>
            捎话
          </button>
          <span className="muted small">原话转给对方，不经过大模型；别写电话、微信、房间号。约定（钱、时间、地点）改不了。</span>
        </form>
      )}

      {front.map((task) => (
        <TaskThread key={task.id} task={task} errand={errand} people={people} raw={raw} dev={dev} chosen={task.id === errand.task_id} />
      ))}
      {others.length > 0 && (
        <details className="others">
          <summary>{front.length > 0 ? `还问过 ${others.length} 位同学的豚豚` : `问过的 ${others.length} 位同学的豚豚怎么回的`}</summary>
          <div className="stack">
            {others.map((task) => (
              <TaskThread key={task.id} task={task} errand={errand} people={people} raw={raw} dev={dev} chosen={false} />
            ))}
          </div>
        </details>
      )}

      {errand.receipt && (
        <div className="receipt stack">
          <div className="row">
            <strong>完成回执</strong>
            <button className="btn" onClick={() => void verify()}>
              在这台手机上验证
            </button>
          </div>
          <p className="muted small">
            实付 {errand.receipt.paid} 分（跑腿费 {fee}
            {errand.receipt.spent > 0 && ` + 代垫 ${errand.receipt.spent}`}）。回执由平台签名，里面有每一次主人点头的授权书。
            验证在你的浏览器里做，不问服务器；用的平台公钥是这台设备第一次见到时存下的那一份。
          </p>
          {checks && (
            <>
              <p className={`small ${checks.list.every((c) => c.ok) ? "plus" : "minus"}`} role="status">
                {checks.list.every((c) => c.ok) ? `${checks.list.length} 项全部通过` : `有 ${checks.list.filter((c) => !c.ok).length} 项没通过`}
                {checks.fresh
                  ? "。这台设备是第一次存平台公钥，所以这一次只能说明回执和现在的公钥对得上；以后再验，用的就是今天存下的这一份。"
                  : `。平台公钥存于 ${new Date(checks.since).toLocaleString("zh-CN")}。`}
              </p>
              <ul className="checks">
                {checks.list.map((check, index) => (
                  <li key={index} className={check.ok ? "good" : "bad"}>
                    <span aria-hidden>{check.ok ? "✓" : "✕"}</span> <span className="sr-only">{check.ok ? "通过：" : "没通过："}</span>
                    {check.label}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}

      <footer className="row errand-foot">
        {dev && errand.tasks.length > 0 && (
          <button className="btn btn-ghost small" onClick={() => setRaw((value) => !value)} aria-pressed={raw}>
            {raw ? "收起原始消息" : "看豚豚之间的原始消息（A2A）"}
          </button>
        )}
        {canCancel && (
          <button className="btn btn-ghost small" disabled={busy} onClick={() => void act(() => phone.post(`api/errands/${errand.id}/cancel`))}>
            {errand.status === "in_progress" ? "对方超时没送到，撤单退积分" : "撤回这一单"}
          </button>
        )}
        {mine && errand.status === "in_progress" && !canCancel && (
          <span className="muted small">对方正在办。过了约定时间 {OVERDUE_GRACE} 分钟还没送到，这里会出现撤单按钮。</span>
        )}
      </footer>
    </article>
  );
}

const OWNER_KIND: Record<string, string> = { human: "当时有真人在用", simulated: "当时由模拟主人回答", external: "外部豚豚" };

function TaskThread({
  task,
  errand,
  people,
  raw,
  dev,
  chosen,
}: {
  task: Task;
  errand: ErrandDetail;
  people: Map<string, Profile>;
  raw: boolean;
  dev: boolean;
  chosen: boolean;
}) {
  const agent = people.get(task.agent_id);
  const who = agent?.name ?? "外部";
  const messages = errand.messages.filter((m) => m.task_id === task.id);
  return (
    <section className={`thread ${chosen ? "is-chosen" : ""}`} aria-label={`和${who}的豚豚的对话`}>
      <div className="row thread-head">
        <span>
          <strong>{who}</strong>的豚豚{" "}
          <span className="muted small">
            第 {task.round} 轮{task.reasons.length > 0 && ` · ${task.reasons.join("，")}`}
            {OWNER_KIND[task.owner_kind] && ` · ${OWNER_KIND[task.owner_kind]}`}
          </span>
        </span>
        <span className={`badge ${task.state === "TASK_STATE_REJECTED" || task.state === "TASK_STATE_CANCELED" ? "" : "badge-ok"}`}>
          {STATE_TEXT[task.state] ?? "处理中"}
          {dev && <code className="state-code"> {task.state.replace("TASK_STATE_", "")}</code>}
        </span>
      </div>
      <ul className="chat">
        {messages.map((message) => (
          <Bubble key={message.id} message={message} own={message.sender_id === errand.requester_id} raw={raw} dev={dev} />
        ))}
      </ul>
    </section>
  );
}

const CUSTODY_SHORT: Record<string, string> = {
  device: "主人手机签名",
  external: "外部主人签名",
  witnessed: "平台见证",
  simulated: "模拟主人",
  declared: "对方声明，未签名",
};

function Bubble({ message, own, raw, dev }: { message: Message; own: boolean; raw: boolean; dev: boolean }) {
  const consent = message.wire.parts.find((part) => part.data?.consent)?.data?.consent;
  const fromOwner = message.kind === "errand.note";
  return (
    <li className={`bubble ${own ? "own" : ""} ${fromOwner ? "is-note" : ""}`}>
      <p>
        {message.text}
        {message.persona && <span className="typing" aria-label="豚豚还在润色这句话" />}
      </p>
      <p className="bubble-meta">
        {fromOwner && <span className="badge">主人的原话</span>}
        {dev && message.kind !== "text" && <code>{message.kind}</code>}
        {consent && (
          <span className={`badge ${consent.custody === "device" || consent.custody === "external" ? "badge-ok" : ""}`}>
            {CUSTODY_SHORT[consent.custody] ?? consent.custody}
          </span>
        )}
        {dev && !message.persona && <SourceTag provenance={message.provenance} />}
      </p>
      {raw && (
        <pre className="wire" tabIndex={0}>
          {JSON.stringify(message.wire, null, 2)}
        </pre>
      )}
    </li>
  );
}
