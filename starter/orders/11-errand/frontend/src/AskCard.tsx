import { SourceTag, Spinner, useToast } from "@saig/ui";
import { useId, useState } from "react";
import { answer, type Answer, type KeyState } from "./actions";
import { clockText, useSecondsLeft } from "./alerts";
import { useDevView } from "./prefs";
import type { Phone } from "./session";
import type { Ask, Card, ErrandDetail, Place, Profile } from "./types";
import { termsFromOffer, type Shown } from "./verify";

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
  confirm_delivery: "有问题",
  rate: "跳过",
};

const DISPUTES = [
  ["not_received", "没收到"],
  ["wrong_item", "东西不对"],
  ["other", "别的问题"],
] as const;

const GUESSED: Record<string, string> = { item: "要带什么", pickup: "去哪取", dropoff: "送到哪", deadline: "最晚时间", fee: "跑腿费", goods: "代垫" };

/** 过了时限会怎样。每一种待办不一样，说清楚，主人才知道要不要赶。 */
const WHEN_LATE: Record<Ask["kind"], string> = {
  confirm_card: "不确认，这张卡自动收起，什么都不会发出去",
  accept_offer: "不回，按“不接”办，对方的豚豚去问别人",
  confirm_terms: "不确认，按“不同意”办，对方放下这一单",
  confirm_delivery: "不确认也不提异议，按约定自动放款",
  rate: "",
};

const whole = (text: string, min: number, max: number) => {
  const n = Number(text);
  return text.trim() !== "" && Number.isInteger(n) && n >= min && n <= max ? n : null;
};

/**
 * 一条要主人拿主意的事。卡片上先把事实列清楚（带什么、从哪到哪、几点前、多少钱），再是豚豚的那句话。
 * 花钱和见面各有一个勾选框，默认不勾：必须主人自己勾上才能点同意，豚豚和页面都不会替他勾。
 * 点同意时，手机先核对服务器给的授权原文就是这张卡片上的内容，再用本机钥匙签名。
 */
export function AskCard({
  ask,
  phone,
  keyState,
  errand,
  people,
  places,
  onDone,
}: {
  ask: Ask;
  phone: Phone;
  keyState: KeyState;
  errand: ErrandDetail | undefined;
  people: Map<string, Profile>;
  places: Place[];
  onDone: () => void;
}) {
  const toast = useToast();
  const uid = useId();
  const payload = ask.payload;
  const offer = payload.offer;
  const terms = payload.terms;
  const [spend, setSpend] = useState(false);
  const [meet, setMeet] = useState(false);
  const [card, setCard] = useState<Card | null>(payload.card ?? null);
  const [feeText, setFeeText] = useState(String(card?.fee ?? offer?.fee ?? ""));
  const [goodsText, setGoodsText] = useState(String(card?.goods ?? 0));
  const [stars, setStars] = useState(5);
  const [comment, setComment] = useState("");
  const [disputing, setDisputing] = useState(false);
  const [reason, setReason] = useState<(typeof DISPUTES)[number][0]>("not_received");
  const [busy, setBusy] = useState<string | null>(null);
  const [refusal, setRefusal] = useState("");
  const [dev] = useDevView();
  const left = useSecondsLeft(ask.expires_at);
  const [note, setNote] = useState("");

  const name = (id: string | undefined) => (id ? (people.get(id)?.name ?? "外部豚豚的主人") : "");
  const fee = whole(feeText, 1, 50);
  const goods = whole(goodsText, 0, 50);
  const editing = ask.kind === "confirm_card" && card !== null;
  const countering = ask.kind === "accept_offer" && fee !== null && fee !== offer?.fee;
  const numbersOk = ask.kind === "confirm_card" ? fee !== null && goods !== null && fee + goods <= 50 : ask.kind !== "accept_offer" || fee !== null;
  const cardOk = !editing || (card.item.trim().length > 0 && /^\d\d:\d\d$/.test(card.deadline));

  // 这一步动用多少积分：屏幕上显示的、勾选框上写的、手机签名前核对的，是同一个数
  const amount =
    ask.kind === "confirm_card"
      ? (fee ?? 0) + (goods ?? 0)
      : ask.kind === "accept_offer"
        ? (fee ?? 0)
        : ask.kind === "confirm_terms"
          ? (terms?.fee ?? 0) + (terms?.goods ?? 0)
          : (terms?.fee ?? 0) + (payload.spent ?? 0);
  const heldGoods = ask.kind === "confirm_card" ? (goods ?? 0) : ask.kind === "confirm_terms" ? (terms?.goods ?? 0) : 0;
  const shownCard = editing ? { ...card, item: card.item.trim(), note: card.note.trim(), fee: fee ?? 0, goods: goods ?? 0 } : undefined;
  // 接单这一步要签的是“我答应之后的那一版约定”。约定里的每一项这张卡片上都有，手机自己拼出来算指纹，
  // 签名前拿它和服务器给的原文对：服务器想让我签一版不一样的约定（换了东西、地点、时间、钱），对不上就不签。
  const requester = payload.requester ?? "";
  const shownNow = async (): Promise<Shown> => {
    const mine = ask.kind === "accept_offer" && offer && fee !== null ? await termsFromOffer(ask.errand_id, requester, ask.student_id, offer, fee) : terms;
    return { amount, card: shownCard, requester: ask.student_id, terms: mine };
  };
  const guessed = new Set(errand?.guessed ?? []);
  const mark = (key: string) => guessed.has(key) && <em className="guess">豚豚补的</em>;

  const needSpend = ask.scope.includes("spend");
  const needMeet = ask.scope.includes("meet");
  const ready = (!needSpend || spend) && (!needMeet || meet);

  const submit = async (body: Answer, label: string) => {
    setBusy(label);
    setRefusal("");
    try {
      await answer(phone, ask, body, body.decision === "decline" ? null : await shownNow());
      onDone();
    } catch (err) {
      if (err instanceof Error && err.name === "WontSign") setRefusal(err.message);
      else toast.error(err);
      onDone(); // 待办可能已经过期或被别人先接了：重拉一次，卡片会自己消失
    } finally {
      setBusy(null);
    }
  };

  const approve = () => {
    if (ask.kind === "rate") return submit({ decision: "approve", stars, comment: comment.trim() }, "approve");
    if (ask.kind === "confirm_card") return submit({ decision: "approve", spend, meet, card: shownCard }, "approve");
    return submit({ decision: countering ? "counter" : "approve", spend, meet, fee: countering ? (fee ?? undefined) : undefined }, "approve");
  };

  const pickups = places.filter((p) => p.kind).map((p) => p.name);
  const dorms = places.filter((p) => !p.kind).map((p) => p.name);
  const edit = (patch: Partial<Card>) => card && setCard({ ...card, ...patch });

  return (
    <section className="card ask stack" data-ask={ask.kind} aria-label={TITLE[ask.kind]}>
      <div className="row ask-head">
        <strong>{TITLE[ask.kind]}</strong>
        {ask.persona ? <Spinner label="豚豚在组织语言" /> : dev && ask.provenance && <SourceTag provenance={ask.provenance} />}
      </div>
      {left !== null && WHEN_LATE[ask.kind] && (
        <p className={`countdown small ${left <= 20 && ask.kind !== "confirm_delivery" ? "is-urgent" : ""}`} role="timer" aria-live="off">
          <strong>还剩 {clockText(left)}</strong>
          <span className="muted">。{WHEN_LATE[ask.kind]}</span>
        </p>
      )}

      {editing && (
        <div className="stack card-edit">
          <p className="muted small">这是豚豚整理的任务卡，发出去之前每一项都可以改。你改成什么，发出去、签名的就是什么。</p>
          {errand && errand.notes.length > 0 && (
            <ul className="notes">
              {errand.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          )}
          {errand && errand.guessed.length > 0 && (
            <p className="notice small">你没说的这几项是豚豚补的，请看一眼：{errand.guessed.map((key) => GUESSED[key] ?? key).join("、")}</p>
          )}
          <label className="field">
            <span>带什么{mark("item")}</span>
            <input className="input" value={card.item} maxLength={60} onChange={(e) => edit({ item: e.target.value })} />
          </label>
          <div className="field-pair">
            <label className="field">
              <span>去哪取{mark("pickup")}</span>
              <select className="input" value={card.pickup} onChange={(e) => edit({ pickup: e.target.value })}>
                {pickups.map((place) => (
                  <option key={place}>{place}</option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>送到哪（只到一楼大厅）{mark("dropoff")}</span>
              <select className="input" value={card.dropoff} onChange={(e) => edit({ dropoff: e.target.value })}>
                {dorms.map((place) => (
                  <option key={place}>{place}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="field-pair three">
            <label className="field">
              <span>最晚几点前{mark("deadline")}</span>
              <input className="input" type="time" value={card.deadline} onChange={(e) => edit({ deadline: e.target.value })} />
            </label>
            <label className="field">
              <span>跑腿费（分）{mark("fee")}</span>
              <input
                className="input"
                type="number"
                inputMode="numeric"
                min={1}
                max={50}
                value={feeText}
                aria-invalid={fee === null}
                onChange={(e) => setFeeText(e.target.value)}
              />
            </label>
            <label className="field">
              <span>请对方先垫（分）{mark("goods")}</span>
              <input
                className="input"
                type="number"
                inputMode="numeric"
                min={0}
                max={50}
                value={goodsText}
                aria-invalid={goods === null}
                onChange={(e) => setGoodsText(e.target.value)}
              />
            </label>
          </div>
          <label className="field">
            <span>补充要求（口味、忌口）</span>
            <input className="input" value={card.note} maxLength={120} onChange={(e) => edit({ note: e.target.value })} />
          </label>
          {errand?.code && (
            <p className="muted small">
              取件码 <code>{errand.code}</code> 不在任务卡上，只在成交后发给接单的那一位。
            </p>
          )}
          <p className="small">
            {(goods ?? 0) > 0
              ? `东西钱由对方先垫，最多 ${goods} 分；送到后按实际垫的数连跑腿费一起给，多冻结的退回。`
              : "不请对方垫钱：东西钱你们另外说好，或者本来就不用花钱（比如取快递）。"}
          </p>
        </div>
      )}

      {ask.kind === "accept_offer" && offer && (
        <dl className="facts">
          <Fact label="谁">{name(payload.requester ?? offer.requester)}</Fact>
          <Fact label="带什么">
            {offer.item}
            {offer.note && `（${offer.note}）`}
          </Fact>
          <Fact label="路线">
            {offer.pickup} → {offer.dropoff}一楼大厅{payload.detour !== undefined && `，你来回约 ${payload.detour} 分钟`}
          </Fact>
          <Fact label="最晚">{offer.deadline} 前</Fact>
          <Fact label="跑腿费">{offer.fee} 分</Fact>
          <Fact label="要你先垫">{offer.goods > 0 ? `最多 ${offer.goods} 分，送到后按实际垫的数还你` : "不用垫钱"}</Fact>
        </dl>
      )}

      {(ask.kind === "confirm_terms" || ask.kind === "confirm_delivery") && terms && (
        <dl className="facts">
          <Fact label="谁来办">{name(terms.helper)}</Fact>
          <Fact label="带什么">{terms.item}</Fact>
          <Fact label="路线">
            {terms.pickup} → {terms.handoff}
          </Fact>
          <Fact label="最晚">{terms.deadline} 前</Fact>
          <Fact label="跑腿费">
            {terms.fee} 分{ask.kind === "confirm_terms" && (payload.extra ?? 0) > 0 && `（比你出的多 ${payload.extra} 分）`}
          </Fact>
          {ask.kind === "confirm_terms" && <Fact label="代垫上限">{terms.goods > 0 ? `${terms.goods} 分` : "不用垫钱"}</Fact>}
          {ask.kind === "confirm_delivery" && terms.goods > 0 && (
            <Fact label="对方实际垫了">
              {payload.spent ?? 0} 分（上限 {terms.goods} 分）
            </Fact>
          )}
          {ask.kind === "confirm_terms" && <Fact label="不确认会怎样">送到后 {terms.auto_release_minutes} 分钟内你不确认也不提异议，自动放款</Fact>}
        </dl>
      )}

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
            aria-invalid={fee === null}
            aria-label="我想要的跑腿费"
          />
          <span>分{countering && <span className="muted">（对方出 {offer?.fee} 分，这算还价，要对方主人同意）</span>}</span>
        </label>
      )}

      {ask.kind === "rate" && (
        <>
          <div className="row stars" role="radiogroup" aria-label="评分">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} className="star" role="radio" aria-checked={stars === n} aria-label={`${n} 星`} onClick={() => setStars(n)}>
                {n <= stars ? "★" : "☆"}
              </button>
            ))}
          </div>
          <label className="field">
            <span>想说的话（可不写，对方看得到）</span>
            <input className="input" value={comment} maxLength={100} onChange={(e) => setComment(e.target.value)} />
          </label>
        </>
      )}

      {(needSpend || needMeet) && (
        <div className="stack consent">
          {needSpend && (
            <label className="check" htmlFor={`${uid}-spend`}>
              <input id={`${uid}-spend`} type="checkbox" checked={spend} onChange={(event) => setSpend(event.target.checked)} />
              <span>
                {ask.kind === "confirm_delivery"
                  ? `我同意把 ${amount} 分付给对方${(payload.spent ?? 0) > 0 ? `（跑腿费 ${terms?.fee} + 代垫 ${payload.spent}）` : ""}`
                  : `我同意为这单冻结 ${amount} 分${heldGoods > 0 ? `（跑腿费 ${amount - heldGoods} + 代垫上限 ${heldGoods}）` : ""}`}
              </span>
            </label>
          )}
          {needMeet && (
            <label className="check" htmlFor={`${uid}-meet`}>
              <input id={`${uid}-meet`} type="checkbox" checked={meet} onChange={(event) => setMeet(event.target.checked)} />
              <span>我同意在一楼大厅和对方当面交接</span>
            </label>
          )}
          <p className="muted small">
            {keyState === "device"
              ? "点同意时，这台手机先核对服务器给的授权原文就是上面这些内容，再用只存在本机的钥匙签名。服务器没有这把钥匙，替你点不了。"
              : "这台设备没有本机钥匙，这次同意由平台记录见证，并会如实标成“平台见证”，不会冒充你的签名。"}
          </p>
        </div>
      )}

      {refusal && (
        <p className="notice" role="alert">
          {refusal}
        </p>
      )}

      {disputing ? (
        <div className="stack dispute">
          <fieldset className="row">
            <legend>哪里有问题</legend>
            {DISPUTES.map(([value, label]) => (
              <label key={value} className="check">
                <input type="radio" name={`${uid}-dispute`} checked={reason === value} onChange={() => setReason(value)} />
                <span>{label}</span>
              </label>
            ))}
          </fieldset>
          <label className="field">
            <span>补一句话给处理的人看（可不写，对方也看得到）</span>
            <input className="input" value={note} maxLength={100} placeholder="比如：少了一份汤；放在大厅没找到" onChange={(e) => setNote(e.target.value)} />
          </label>
          <p className="muted small">提出异议后，这笔积分继续冻结，既不给对方也不退给你，等人工处理。东西后来到了，你随时可以回来确认收货。</p>
          <div className="row ask-actions">
            <button
              className="btn btn-primary"
              disabled={busy !== null}
              onClick={() => void submit({ decision: "decline", dispute: reason, comment: note.trim() }, "decline")}
            >
              {busy === "decline" && <Spinner />}
              提出异议
            </button>
            <button className="btn" disabled={busy !== null} onClick={() => setDisputing(false)}>
              返回
            </button>
          </div>
        </div>
      ) : (
        <div className="row ask-actions">
          <button className="btn btn-primary" disabled={!ready || !numbersOk || !cardOk || busy !== null} onClick={() => void approve()}>
            {busy === "approve" && <Spinner />}
            {countering ? `还价 ${fee} 分` : APPROVE[ask.kind]}
          </button>
          {ask.kind === "confirm_delivery" ? (
            !payload.disputed && (
              <button className="btn" disabled={busy !== null} onClick={() => setDisputing(true)}>
                {DECLINE[ask.kind]}
              </button>
            )
          ) : (
            <button className="btn" disabled={busy !== null} onClick={() => void submit({ decision: "decline" }, "decline")}>
              {busy === "decline" && <Spinner />}
              {DECLINE[ask.kind]}
            </button>
          )}
        </div>
      )}
      {!numbersOk && <p className="muted small">跑腿费填 1 到 50 的整数；代垫填 0 到 50 的整数，两样加起来不超过 50。</p>}
      {!cardOk && <p className="muted small">“带什么”和“最晚几点前”不能空着。</p>}
      {numbersOk && cardOk && !ready && <p className="muted small">先把上面的勾选框亲手勾上，才能同意。</p>}
    </section>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
