import { Empty, JudgeTour, Spinner, useToast, type TourStep } from "@saig/ui";
import { useEffect, useMemo, useRef, useState } from "react";
import { answer, enroll, releaseSeat, rotateKey, type KeyState } from "./actions";
import { useAskAlerts } from "./alerts";
import { AskCard } from "./AskCard";
import { ErrandCard } from "./ErrandCard";
import { canSignHere } from "./keys";
import { useEvents, useLive, useSession } from "./live";
import { useDevView } from "./prefs";
import { claim, forgetRecovery, lostHere, phoneOf, recoveryHere, type Phone as Session } from "./session";
import { LEDGER_TEXT, type Ask, type ErrandDetail, type Home, type KeyEvent, type Me, type Screened, type World } from "./types";
import { canListen, listen } from "./voice";

const EXAMPLE = "帮我从二食堂带一份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分，饭钱 15 分请先垫一下";
const CATEGORIES = ["带饭", "取快递", "代买", "其他"];
const KEY_EVENT: Record<string, string> = {
  claimed: "有设备认领了这位同学",
  enrolled: "登记了手机钥匙",
  rotated: "换了钥匙（旧钥匙签字同意）",
  removed: "停用了手机钥匙（旧钥匙签字同意）",
  released: "主人交还了身份，钥匙作废",
  lapsed: "原来的设备很久没动静，被别的设备接手，钥匙作废",
  recovered: "主人用恢复码换了设备，旧设备的凭据和钥匙作废",
};
const BLOCKED: Record<string, string> = { category: "不是你愿意帮的事", walk: "太远", price: "跑腿费太低", late: "时间来不及", hours: "不在你有空的钟点" };
const OPEN_STATUS = ["awaiting_owner", "dispatching", "negotiating", "in_progress", "delivered", "disputed"];
const when = (at: string) => new Date(at.endsWith("Z") || at.includes("+") ? at : `${at}Z`);

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms)); // audit: ok（评委体验里等对方真实回应时的轮询间隔）

/** 一位同学的手机。``embed`` 用在三机同屏的演示台里：不显示评委体验，打开就认领。 */
export function Phone({ studentId, embed }: { studentId: string; embed: boolean }) {
  const held = useSession(studentId);
  const [world] = useLive<World>("api/world");
  const who = world?.students.find((s) => s.id === studentId);
  if (!world) return <p className="muted">正在加载…</p>;
  if (!who || who.external) return <Empty title="没有这位同学" hint="回到入口重新选一位。" />;
  if (!held) return <ClaimGate studentId={studentId} name={who.name} taken={who.claimed} auto={embed} />;
  return <Claimed key={studentId} studentId={studentId} embed={embed} />;
}

/** 还没认领：先说清楚认领意味着什么，再让人点。演示台里的格子自动认领。 */
function ClaimGate({ studentId, name, taken, auto }: { studentId: string; name: string; taken: boolean; auto: boolean }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [code, setCode] = useState("");
  const [history] = useLive<KeyEvent[]>(`api/students/${studentId}/keys`);
  const tried = useRef(false);
  const lost = lostHere(studentId);
  const last = history?.at(-1);

  const go = async (recovery = "") => {
    setBusy(true);
    setProblem("");
    try {
      await claim(studentId, recovery);
    } catch (err) {
      // 服务器的说法已经分清了几种情况：别的设备在用、他名下有单在办、恢复码不对、认领得太快
      setProblem(err instanceof Error ? err.message : "没认领成");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (auto && !tried.current && !lost) {
      tried.current = true;
      void go();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 只在打开时自动试一次
  }, [auto]);

  return (
    <div className="phone stack">
      <section className="card stack">
        <h2>在这台设备上当{name}</h2>
        {lost && (
          <p className="notice" role="alert">
            这台设备刚才还在当{name}，现在凭据失效了：
            {last?.what === "recovered"
              ? "有人用恢复码在另一台设备上接回了这个身份。如果不是你本人，说明恢复码被别人知道了。"
              : last?.what === "lapsed" || last?.what === "claimed"
                ? "这台设备超过十分钟没有动静，而且当时名下没有在办的单，被另一台设备认领了。"
                : "这个身份已经交还或被别的设备接手。"}
            你有恢复码的话，在下面填上就能马上接回来。
          </p>
        )}
        <p className="muted">
          认领之后，只有这台设备能替{name}说话、拿主意；别的设备看不到他的积分、规矩和往来消息。
          这台设备还会生成一把只存在本机的钥匙，以后每次同意花钱、见面都用它签名。{name}是虚构的同学，积分是虚拟的。
        </p>
        {taken && !problem && !lost && (
          <p className="notice">现在有别的设备在当{name}。那台设备十分钟没动静、而且他名下没有在办的单，这里才能接手；你是原来的主人就用恢复码。</p>
        )}
        {problem && (
          <p className="notice" role="alert">
            {problem}
          </p>
        )}
        <div className="row entry">
          <button className="btn btn-primary" disabled={busy} onClick={() => void go()}>
            {busy && <Spinner />}
            我来当{name}
          </button>
          {!auto && (
            <a className="btn" href="#/">
              换一位
            </a>
          )}
        </div>
        <details className="recover" open={lost || taken}>
          <summary>我原来就在当{name}，有恢复码</summary>
          <form
            className="row"
            onSubmit={(event) => {
              event.preventDefault();
              void go(code.trim());
            }}
          >
            <input
              className="input code-input"
              value={code}
              maxLength={12}
              autoCapitalize="characters"
              autoComplete="off"
              spellCheck={false}
              placeholder="XXXX-XXXX"
              aria-label="恢复码"
              onChange={(event) => setCode(event.target.value)}
            />
            <button className="btn" disabled={busy || code.trim().length < 8}>
              用恢复码接回
            </button>
          </form>
          <p className="muted small">恢复码是第一次认领时给的 8 位字母数字。用它接回后，旧设备的凭据和钥匙当场作废，这件事会写进公开的钥匙记录和之后的回执。</p>
        </details>
      </section>
    </div>
  );
}

function Claimed({ studentId, embed }: { studentId: string; embed: boolean }) {
  const toast = useToast();
  const phone = useMemo<Session>(() => phoneOf(studentId), [studentId]);
  const [tick, connected] = useEvents(phone);
  const [world] = useLive<World>("api/world", tick);
  const [home, refresh] = useLive<Home>("api/me/home", tick, phone);
  const [tab, setTab] = useState<"home" | "rules" | "ledger" | "key">("home");
  const [keyState, setKeyState] = useState<KeyState | null>(null);
  const enrolled = useRef(false);
  const [dev, setDev] = useDevView();
  const [recovery, setRecovery] = useState(() => recoveryHere(studentId));
  const [permission, enableAlerts] = useAskAlerts(home?.asks, home?.me.name ?? "", embed);

  useEffect(() => {
    if (!home || enrolled.current) return;
    enrolled.current = true; // 认领后登记一次本机钥匙
    void enroll(phone, home.me)
      .then((state) => (setKeyState(state), refresh()))
      .catch((err: unknown) => toast.error(err));
  }, [home, phone, refresh, toast]);

  const people = useMemo(() => new Map((world?.students ?? []).map((s) => [s.id, s])), [world]);

  // 评委体验：每一步都是替评委点真实的按钮，走真实接口、真实签名（签名前同样先核对原文）
  const tour = useMemo<TourStep<string>[]>(() => {
    const waitFor = async (found: (home: Home) => boolean, what: string) => {
      for (let i = 0; i < 300; i++) {
        const fresh = await refresh();
        if (fresh && found(fresh)) return fresh;
        await sleep(400);
      }
      throw new Error(`等了两分钟还没等到：${what}`);
    };
    const approve = async (errandId: string, kind: Ask["kind"], what: string) => {
      const state = await waitFor(
        (h) =>
          h.asks.some((a) => a.errand_id === errandId && a.kind === kind) ||
          h.errands.some((e) => e.id === errandId && ["failed", "cancelled"].includes(e.status)),
        what,
      );
      const ask = state.asks.find((a) => a.errand_id === errandId && a.kind === kind);
      if (!ask) throw new Error(state.errands.find((e) => e.id === errandId)?.closed_reason || `没等到：${what}`);
      const terms = ask.payload.terms;
      const amount =
        kind === "confirm_card"
          ? (ask.payload.card?.fee ?? 0) + (ask.payload.card?.goods ?? 0)
          : kind === "confirm_terms"
            ? (terms?.fee ?? 0) + (terms?.goods ?? 0)
            : (terms?.fee ?? 0) + (ask.payload.spent ?? 0);
      await answer(
        phone,
        ask,
        { decision: "approve", spend: true, meet: true, card: ask.payload.card },
        { amount, card: ask.payload.card, requester: studentId, terms },
      );
      await refresh();
    };
    return [
      {
        title: "一句话派单：大模型把口语整理成任务卡（为了任何时候都能演示，先把校园时间拨到 11:40；有单在办时不拨）",
        run: async () => {
          await phone.post("api/clock", { time: "11:40" }).catch(() => undefined); // 有单在办时服务器不让拨，那就按现在的时间走
          const errand = await phone.post<ErrandDetail>("api/me/errands", { text: EXAMPLE });
          await refresh();
          return errand.id;
        },
      },
      {
        title: "主人确认任务卡：手机核对授权原文后本机签名，冻结“跑腿费 + 代垫上限”，豚豚才去问人（一轮最多 3 位）",
        run: async (id) => {
          await approve(id, "confirm_card", "任务卡确认");
          return id;
        },
      },
      {
        title: "对方豚豚先按规矩筛、再问它的主人；有人愿意接，回到我这里确认约定",
        run: async (id) => {
          await approve(id, "confirm_terms", "有人愿意接");
          return id;
        },
      },
      {
        title: "对方取货、送达并报实际垫了多少，进度实时同步",
        run: async (id) => {
          await waitFor((h) => h.errands.some((e) => e.id === id && e.status === "delivered"), "送达");
          return id;
        },
      },
      {
        title: "确认收货：按实际放款、多冻的退回，生成平台签名的完成回执（点“在这台手机上验证”可逐项核对）",
        run: async (id) => {
          await approve(id, "confirm_delivery", "确认收货");
          await waitFor((h) => h.errands.some((e) => e.id === id && e.status === "completed"), "完成");
          return id;
        },
      },
    ];
  }, [studentId, phone, refresh]);

  if (!home || !world) return <p className="muted">正在加载…</p>;
  const me = home.me;
  const errandOf = new Map(home.errands.map((e) => [e.id, e]));
  const signing = keyState === "device";
  // 在办的排前面；办完的、没成的收在下面，不和正在等你的事抢位置
  const live = home.errands.filter((e) => OPEN_STATUS.includes(e.status));
  const past = home.errands.filter((e) => !OPEN_STATUS.includes(e.status));
  const newestPast = past[0];
  const errandCard = (errand: ErrandDetail) => (
    <ErrandCard
      key={errand.id}
      errand={errand}
      me={studentId}
      phone={phone}
      people={people}
      places={world.places}
      pacing={{ roundSize: world.round_size, maxRounds: world.max_rounds, replySeconds: world.reply_seconds }}
      onChanged={() => void refresh()}
    />
  );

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
          <button className={`badge badge-btn ${signing ? "badge-ok" : keyState === "lost" ? "badge-danger" : ""}`} onClick={() => setTab("key")}>
            {keyState === null
              ? "正在准备钥匙…"
              : signing
                ? `本机钥匙 ${me.key_id.slice(0, 8)}`
                : keyState === "lost"
                  ? "这台设备没有登记的那把钥匙"
                  : "没有本机钥匙，由平台见证"}
          </button>
          <span className={`badge ${connected ? "badge-ok" : "badge-danger"}`}>{connected ? "实时在线" : "连接断开，重连中"}</span>
          {!embed && permission === "default" && (
            <button className="badge badge-btn" onClick={enableAlerts}>
              开启提醒
            </button>
          )}
        </div>
      </header>

      {!connected && (
        <p className="notice small" role="status">
          和服务器的连接断了，正在重连。这期间看到的内容可能不是最新的，点的操作也可能发不出去。
        </p>
      )}
      {recovery && !embed && (
        <section className="card stack recovery" aria-label="恢复码">
          <strong>请把恢复码抄下来：{recovery}</strong>
          <p className="muted small">
            换了手机、清了浏览器，凭它马上回到{me.name}这个身份。它只显示这一次，服务器不存原文；别人没有它，在你有单在办的时候接不了手。
          </p>
          <div className="row">
            <button className="btn" onClick={() => void navigator.clipboard?.writeText(recovery).then(() => toast.ok("已复制，找个地方存好"))}>
              复制
            </button>
            <button className="btn btn-primary" onClick={() => (forgetRecovery(studentId), setRecovery(""))}>
              抄好了，不再显示
            </button>
          </div>
        </section>
      )}

      {!embed && (
        <details className="demo-mode">
          <summary>演示模式：一键走完一单（给第一次看的人）</summary>
          <JudgeTour steps={tour} initial="" />
        </details>
      )}

      <nav className="tabs" role="tablist">
        {(["home", "rules", "ledger", "key"] as const).map((key) => (
          <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
            {{ home: "豚豚", rules: "我的规矩", ledger: "积分流水", key: "身份和钥匙" }[key]}
            {key === "home" && home.asks.length > 0 && <span className="dot">{home.asks.length}</span>}
          </button>
        ))}
      </nav>

      {tab === "home" && (
        <>
          {keyState === "lost" && (
            <p className="notice" role="alert">
              {me.name}登记过一把钥匙，但它不在这台设备里（可能清过浏览器数据）。同意花钱、见面的事现在点不了。到“身份和钥匙”里交还后重新认领。
            </p>
          )}
          {home.asks.map((ask) => (
            <AskCard
              key={ask.id}
              ask={ask}
              phone={phone}
              keyState={keyState ?? "none"}
              errand={errandOf.get(ask.errand_id)}
              people={people}
              places={world.places}
              onDone={() => void refresh()}
            />
          ))}
          {live.map(errandCard)}
          <Composer
            phone={phone}
            offHours={home.off_hours}
            canSetClock={home.clock_adjustable && live.every((e) => !["in_progress", "delivered", "disputed"].includes(e.status))}
            clock={home.clock}
            onCreated={() => void refresh()}
          />
          {home.errands.length === 0 && home.asks.length === 0 && <Empty title="还没有互助单" hint="对豚豚说一句话试试，或者等别的同学来请你帮忙。" />}
          {/* 最近结束的一张直接摊开（刚办完要看回执、没成要看原因和加价重发），更早的收起来 */}
          {newestPast && errandCard(newestPast)}
          {past.length > 1 && (
            <details className="history">
              <summary>更早结束的 {past.length - 1} 张单</summary>
              <div className="stack">{past.slice(1).map(errandCard)}</div>
            </details>
          )}
        </>
      )}
      {tab === "rules" && <Rules me={me} phone={phone} screened={home.screened} onSaved={() => (toast.ok("规矩存好了，豚豚会照办"), void refresh())} />}
      {tab === "ledger" && (
        <section className="card stack">
          <p className="muted small">每一笔都记下变动后的余额和原因。冻结的积分在放款或退回之前，谁也动不了。</p>
          {home.ledger.length === 0 && <Empty title="还没有流水" />}
          <ul className="ledger">
            {home.ledger.map((row) => (
              <li key={row.id}>
                <span>
                  {LEDGER_TEXT[row.kind] ?? row.kind}
                  {errandOf.get(row.errand_id) && <span className="muted small"> · {errandOf.get(row.errand_id)!.card.item}</span>}
                  {row.note && row.note !== LEDGER_TEXT[row.kind] && <span className="muted small"> · {row.note}</span>}
                  <span className="muted small"> · {when(row.at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}</span>
                </span>
                <span className={row.amount < 0 ? "minus" : row.amount > 0 ? "plus" : "muted"}>
                  {row.amount > 0 ? "+" : ""}
                  {row.amount}
                </span>
                <span className="muted small">余额 {row.balance}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {tab === "key" && (
        <Identity me={me} phone={phone} keyState={keyState ?? "none"} tick={tick} onChanged={(state) => (setKeyState(state), void refresh())} />
      )}
      {!embed && (
        <label className="check dev-toggle small">
          <input type="checkbox" checked={dev} onChange={(event) => setDev(event.target.checked)} />
          <span>开发者视图：显示每句话的来源、消息类型和豚豚之间的原始消息（A2A）</span>
        </label>
      )}
    </div>
  );
}

function Composer({
  phone,
  offHours,
  canSetClock,
  clock,
  onCreated,
}: {
  phone: Session;
  offHours: boolean;
  canSetClock: boolean;
  clock: string;
  onCreated: () => void;
}) {
  const toast = useToast();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const stop = useRef<(() => void) | null>(null);

  const send = async () => {
    setBusy(true);
    try {
      await phone.post("api/me/errands", { text });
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
      {offHours && (
        <p className="notice small">
          现在是校园时间 {clock}，多数同学这个钟点不接单，发出去很可能没人接。
          {canSetClock && (
            <>
              {" "}
              这是演示环境，可以
              <button
                className="link"
                onClick={() =>
                  void phone
                    .post("api/clock", { time: "11:40" })
                    .then(onCreated)
                    .catch((err: unknown) => toast.error(err))
                }
              >
                把校园时间拨到 11:40（饭点）
              </button>
              再试。
            </>
          )}
        </p>
      )}
    </section>
  );
}

function Rules({ me, phone, screened, onSaved }: { me: Me; phone: Session; screened: Screened; onSaved: () => void }) {
  const toast = useToast();
  const [minFee, setMinFee] = useState(String(me.min_fee));
  const [maxWalk, setMaxWalk] = useState(String(me.max_walk));
  const [accepts, setAccepts] = useState(me.accepts);
  const [hours, setHours] = useState(() => new Set(me.free_hours));
  const fee = Number(minFee);
  const walk = Number(maxWalk);
  const valid = minFee !== "" && Number.isInteger(fee) && fee >= 0 && fee <= 50 && maxWalk !== "" && Number.isInteger(walk) && walk >= 1 && walk <= 60;

  const toggle = (hour: number) => {
    const next = new Set(hours);
    if (next.has(hour)) next.delete(hour);
    else next.add(hour);
    setHours(next);
  };

  const save = async () => {
    try {
      await phone.put("api/me/rules", { min_fee: fee, max_walk: walk, accepts, free_hours: [...hours].sort((a, b) => a - b) });
      onSaved();
    } catch (err) {
      toast.error(err);
    }
  };

  return (
    <section className="card stack rules">
      <p className="muted small">
        这是你私下给豚豚定的规矩。别人来请你帮忙时，豚豚先按它筛：不合适的婉拒，不来打扰你。婉拒的说法和你亲口说不接一模一样，不说是哪一条。
      </p>
      <p className="small" data-screened>
        {screened.total === 0
          ? "最近 24 小时，豚豚还没有替你挡过询问。"
          : `最近 24 小时，豚豚按规矩替你挡下了 ${screened.total} 次询问（${Object.entries(screened.why)
              .map(([why, count]) => `${BLOCKED[why] ?? why} ${count} 次`)
              .join("，")}）。`}
        {screened.external >= 3 && ` 其中 ${screened.external} 次来自外部豚豚；同一只外部豚豚一小时内最多问你 3 次，防它换着价钱试你的底线。`}
      </p>
      <label className="row">
        <span>跑腿费低于</span>
        <input className="input fee-input" type="number" inputMode="numeric" min={0} max={50} value={minFee} onChange={(e) => setMinFee(e.target.value)} />
        <span>分的，差太多就不用问我</span>
      </label>
      <label className="row">
        <span>来回最多走</span>
        <input className="input fee-input" type="number" inputMode="numeric" min={1} max={60} value={maxWalk} onChange={(e) => setMaxWalk(e.target.value)} />
        <span>分钟</span>
      </label>
      <fieldset className="stack">
        <legend>通常有空的钟点（这一项会公开在豚豚的名片上，可以隔开选）</legend>
        <div className="hours">
          {Array.from({ length: 24 }, (_, hour) => (
            <button
              key={hour}
              type="button"
              className={`hour ${hours.has(hour) ? "on" : ""}`}
              aria-pressed={hours.has(hour)}
              aria-label={`${hour} 点`}
              onClick={() => toggle(hour)}
            >
              {hour}
            </button>
          ))}
        </div>
      </fieldset>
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
      {!valid && <p className="muted small">底线填 0 到 50 的整数，最远填 1 到 60 的整数。</p>}
      <button className="btn btn-primary" disabled={!valid} onClick={() => void save()}>
        保存规矩
      </button>
    </section>
  );
}

/** 身份和钥匙：这台设备凭什么能替这位同学点头，钥匙换过没有，怎么交还。 */
function Identity({
  me,
  phone,
  keyState,
  tick,
  onChanged,
}: {
  me: Me;
  phone: Session;
  keyState: KeyState;
  tick: number;
  onChanged: (state: KeyState) => void;
}) {
  const toast = useToast();
  const [history] = useLive<KeyEvent[]>(`api/students/${me.id}/keys`, tick);
  const [busy, setBusy] = useState(false);
  const [sure, setSure] = useState(false);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    try {
      await work();
    } catch (err) {
      toast.error(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card stack">
      <p className="small">
        {keyState === "device" && (
          <>
            这台设备里有{me.name}的钥匙，编号 <code>{me.key_id.slice(0, 8)}</code>。私钥不可导出，服务器只有公钥。 和你交接的同学可以当面对一下这 8
            位，确认回执上的签名出自这台手机。
          </>
        )}
        {keyState === "none" &&
          (canSignHere
            ? "这个浏览器不让存本机钥匙（比如隐私模式）。你点的同意由平台记录见证，并如实标成“平台见证”。"
            : "这个地址不是 https，浏览器不开放本机钥匙。你点的同意由平台记录见证，并如实标成“平台见证”。用 https 地址或本机地址打开就有本机钥匙。")}
        {keyState === "lost" &&
          `${me.name}登记过钥匙 ${me.key_id.slice(0, 8)}，但它不在这台设备里。没有旧钥匙签字，谁也换不了它（包括服务器）。只能交还后重新认领。`}
      </p>
      <div className="row entry">
        {keyState === "device" && (
          <button
            className="btn"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await rotateKey(phone);
                toast.ok("换好了：新钥匙已登记，换钥匙的声明由旧钥匙签过字");
                onChanged("device");
              })
            }
          >
            换一把钥匙
          </button>
        )}
        {!sure ? (
          <button className="btn btn-ghost" disabled={busy} onClick={() => setSure(true)}>
            交还{me.name}
          </button>
        ) : (
          <>
            <button className="btn btn-primary" disabled={busy} onClick={() => void run(() => releaseSeat(phone, me))}>
              确定交还
            </button>
            <button className="btn" disabled={busy} onClick={() => setSure(false)}>
              不交还了
            </button>
          </>
        )}
      </div>
      {sure && (
        <p className="notice small">
          交还后，{me.name}由模拟主人回答；正等你点头的发单、接单都按“不同意”了结，钥匙和恢复码作废。名下有单在办的时候不能交还，要先办完或撤回。
          {keyState === "device" && "交还声明会用这台手机的钥匙签字：只拿到你没锁屏的手机、没有这把钥匙的人交还不了。"}
        </p>
      )}
      <strong className="small">认领和钥匙记录（公开，谁都能查）</strong>
      <ul className="ledger">
        {(history ?? []).map((event, index) => (
          <li key={index}>
            <span>{KEY_EVENT[event.what] ?? event.what}</span>
            <span className="muted small">{event.key_id && <code>{event.key_id.slice(0, 8)}</code>}</span>
            <span className="muted small">{when(event.at).toLocaleString("zh-CN")}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
