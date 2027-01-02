import { api, Empty, JudgeTour, Spinner, useToast, type TourStep } from "@saig/ui";
import { useEffect, useMemo, useRef, useState } from "react";
import { answer, enroll } from "./actions";
import { AskCard } from "./AskCard";
import { ErrandCard } from "./ErrandCard";
import { canSignHere } from "./keys";
import { useEvents, useLive } from "./live";
import type { ErrandDetail, Home, Me, World } from "./types";
import { canListen, listen } from "./voice";

const EXAMPLE = "帮我从二食堂带一份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分";
const CATEGORIES = ["带饭", "取快递", "代买", "其他"];

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms)); // audit: ok（评委体验里等对方真实回应时的轮询间隔）

/** 一位同学的手机。``embed`` 用在三机同屏的演示台里：不显示评委体验。 */
export function Phone({ studentId, embed }: { studentId: string; embed: boolean }) {
  const toast = useToast();
  const [tick, connected] = useEvents(`api/events?student_id=${studentId}&present=true`);
  const [world] = useLive<World>("api/world", tick);
  const [home, refresh] = useLive<Home>(`api/students/${studentId}/home`, tick);
  const [tab, setTab] = useState<"home" | "rules" | "ledger">("home");
  const latest = useRef<Home | null>(null);
  useEffect(() => {
    latest.current = home;
  }, [home]);

  useEffect(() => {
    void enroll(studentId).then((me) => me && refresh()); // 把这台设备登记成主人手机
  }, [studentId, refresh]);

  const people = useMemo(() => new Map((world?.students ?? []).map((s) => [s.id, s])), [world]);

  // 评委体验：每一步都是替评委点真实的按钮，走真实接口、真实签名
  const tour = useMemo<TourStep<string>[]>(() => {
    const waitFor = async (found: (home: Home) => boolean, what: string) => {
      for (let i = 0; i < 150; i++) {
        await refresh();
        if (latest.current && found(latest.current)) return latest.current;
        await sleep(400);
      }
      throw new Error(`等了一分钟还没等到：${what}`);
    };
    const approve = async (errandId: string, kind: string, what: string) => {
      const state = await waitFor((h) => h.asks.some((a) => a.errand_id === errandId && a.kind === kind), what);
      const ask = state.asks.find((a) => a.errand_id === errandId && a.kind === kind)!;
      await answer(ask, { decision: "approve", spend: true, meet: true });
      await refresh();
    };
    return [
      {
        title: "一句话派单：大模型把口语整理成任务卡（为了任何时候都能演示，校园时间拨到 11:40）",
        run: async () => {
          await api.post("api/clock", { time: "11:40" });
          const errand = await api.post<ErrandDetail>(`api/students/${studentId}/errands`, { text: EXAMPLE });
          await refresh();
          return errand.id;
        },
      },
      {
        title: "主人确认任务卡：本机签名授权，冻结积分，豚豚才去问人（一轮最多 3 位）",
        run: async (id) => {
          await approve(id, "confirm_card", "任务卡确认");
          return id;
        },
      },
      {
        title: "对方豚豚先按规则筛、再问它的主人；有人愿意接，回到我这里确认约定",
        run: async (id) => {
          await approve(id, "confirm_terms", "有人愿意接");
          return id;
        },
      },
      {
        title: "对方取货、送达，进度实时同步",
        run: async (id) => {
          await waitFor((h) => h.errands.some((e) => e.id === id && e.status === "delivered"), "送达");
          return id;
        },
      },
      {
        title: "确认收货：担保的积分放款，生成带四份授权书的完成回执",
        run: async (id) => {
          await approve(id, "confirm_delivery", "确认收货");
          await waitFor((h) => h.errands.some((e) => e.id === id && e.status === "completed"), "完成");
          return id;
        },
      },
    ];
  }, [studentId, refresh]);

  if (!home || !world) return <p className="muted">正在加载…</p>;
  const me = home.me;

  return (
    <div className="phone stack">
      <header className="card me">
        <div className="row">
          <div>
            <strong className="me-name">{me.name}</strong>
            <span className="muted small">
              {" "}
              {me.dorm} · {me.bio}
            </span>
          </div>
          <strong className="points" aria-label={`${me.points} 积分`}>
            {me.points} <span className="small">分</span>
          </strong>
        </div>
        <div className="row chips">
          <span className="badge">
            校园时间 {home.clock}
            {home.demo_clock && "（演示）"}
          </span>
          <span className={`badge ${me.signing === "device" ? "badge-ok" : ""}`} title={canSignHere ? "" : "这个地址不是 https，浏览器不开放本机钥匙"}>
            {me.signing === "device" ? "本机签名已开启" : "服务器代签"}
          </span>
          <span className={`badge ${connected ? "badge-ok" : "badge-danger"}`}>{connected ? "实时在线" : "连接断开，重连中"}</span>
        </div>
      </header>

      {!embed && <JudgeTour steps={tour} initial="" />}

      <nav className="tabs" role="tablist">
        {(["home", "rules", "ledger"] as const).map((key) => (
          <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
            {{ home: "豚豚", rules: "我的规矩", ledger: "积分流水" }[key]}
            {key === "home" && home.asks.length > 0 && <span className="dot">{home.asks.length}</span>}
          </button>
        ))}
      </nav>

      {tab === "home" && (
        <>
          <Composer studentId={studentId} onCreated={() => void refresh()} />
          {home.asks.map((ask) => (
            <AskCard key={ask.id} ask={ask} me={me} onDone={() => void refresh()} />
          ))}
          {home.errands.length === 0 && home.asks.length === 0 && <Empty title="还没有互助单" hint="对豚豚说一句话试试，或者等别的同学来请你帮忙。" />}
          {home.errands.map((errand) => (
            <ErrandCard key={errand.id} errand={errand} me={studentId} people={people} places={world.places} onChanged={() => void refresh()} />
          ))}
        </>
      )}
      {tab === "rules" && <Rules me={me} onSaved={() => (toast.ok("规矩存好了，豚豚会照办"), void refresh())} />}
      {tab === "ledger" && (
        <section className="card stack">
          <p className="muted small">每一笔都记下变动后的余额。冻结的积分在成交放款或退回之前，谁也动不了。</p>
          {home.ledger.length === 0 && <Empty title="还没有流水" />}
          <ul className="ledger">
            {home.ledger.map((row) => (
              <li key={row.id} className="row">
                <span>{{ freeze: "冻结", refund: "退回", income: "收到跑腿费" }[row.kind] ?? row.kind}</span>
                <span className={row.amount < 0 ? "minus" : "plus"}>
                  {row.amount > 0 ? "+" : ""}
                  {row.amount}
                </span>
                <span className="muted small">余额 {row.balance}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Composer({ studentId, onCreated }: { studentId: string; onCreated: () => void }) {
  const toast = useToast();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const stop = useRef<(() => void) | null>(null);

  const send = async () => {
    setBusy(true);
    try {
      await api.post(`api/students/${studentId}/errands`, { text });
      setText("");
      onCreated();
    } catch (err) {
      toast.error(err);
    } finally {
      setBusy(false);
    }
  };

  const toggleMic = () => {
    if (listening) return stop.current?.();
    setListening(true);
    stop.current = listen(setText, (error) => {
      setListening(false);
      if (error) toast.error(new Error(error));
    });
  };

  return (
    <section className="card stack composer">
      <label htmlFor="say">对豚豚说一句话</label>
      <textarea id="say" className="input" rows={2} value={text} maxLength={300} placeholder={EXAMPLE} onChange={(event) => setText(event.target.value)} />
      <div className="row">
        <button className="btn btn-primary" disabled={busy || text.trim().length < 2} onClick={() => void send()}>
          {busy && <Spinner />}
          {busy ? "豚豚在整理…" : "交给豚豚"}
        </button>
        {canListen && (
          <button className={`btn ${listening ? "is-live" : ""}`} onClick={toggleMic} aria-pressed={listening}>
            {listening ? "在听，点一下结束" : "语音输入"}
          </button>
        )}
        <button className="btn btn-ghost" onClick={() => setText(EXAMPLE)}>
          填个例子
        </button>
      </div>
      <p className="muted small">豚豚只整理成任务卡给你看；你确认之前，不会发给任何人，也不会动你的积分。</p>
    </section>
  );
}

function Rules({ me, onSaved }: { me: Me; onSaved: () => void }) {
  const toast = useToast();
  const [minFee, setMinFee] = useState(me.min_fee);
  const [maxWalk, setMaxWalk] = useState(me.max_walk);
  const [accepts, setAccepts] = useState(me.accepts);
  const [from, setFrom] = useState(Math.min(...me.free_hours, 23));
  const [to, setTo] = useState(Math.max(...me.free_hours, 0) + 1);

  const save = async () => {
    const hours = Array.from({ length: Math.max(0, to - from) }, (_, i) => from + i);
    try {
      await api.put(`api/students/${me.id}/rules`, {
        min_fee: minFee,
        max_walk: maxWalk,
        accepts,
        free_hours: hours,
      });
      onSaved();
    } catch (err) {
      toast.error(err);
    }
  };

  return (
    <section className="card stack rules">
      <p className="muted small">这是你私下给豚豚定的规矩。别人来请你帮忙时，豚豚先按它筛：不合适的直接婉拒，不来打扰你，也不会把这些数字告诉对方。</p>
      <label className="row">
        <span>跑腿费低于</span>
        <input className="input fee-input" type="number" min={0} max={50} value={minFee} onChange={(e) => setMinFee(Number(e.target.value))} />
        <span>分的，差太多就不用问我</span>
      </label>
      <label className="row">
        <span>来回最多走</span>
        <input className="input fee-input" type="number" min={1} max={60} value={maxWalk} onChange={(e) => setMaxWalk(Number(e.target.value))} />
        <span>分钟</span>
      </label>
      <label className="row">
        <span>每天</span>
        <input className="input fee-input" type="number" min={0} max={23} value={from} onChange={(e) => setFrom(Number(e.target.value))} />
        <span>点到</span>
        <input className="input fee-input" type="number" min={1} max={24} value={to} onChange={(e) => setTo(Number(e.target.value))} />
        <span>点通常有空（这一项会公开在豚豚的名片上）</span>
      </label>
      <fieldset className="row">
        <legend>愿意帮的事</legend>
        {CATEGORIES.map((category) => (
          <label key={category} className="check">
            <input
              type="checkbox"
              checked={accepts.includes(category)}
              onChange={(e) => setAccepts(e.target.checked ? [...accepts, category] : accepts.filter((c) => c !== category))}
            />
            <span>{category}</span>
          </label>
        ))}
      </fieldset>
      <button className="btn btn-primary" onClick={() => void save()}>
        保存规矩
      </button>
    </section>
  );
}
