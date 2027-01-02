import { Empty, useToast } from "@saig/ui";
import { useState } from "react";
import { CampusMap } from "./CampusMap";
import { useEvents, useLive } from "./live";
import { claimedHere, phoneOf } from "./session";
import { STATUS_FOR_HELPER, type Board, type World } from "./types";

const CUSTODY: [keyof Board["stats"]["mandates"], string][] = [
  ["device", "主人手机签名"],
  ["external", "外部主人签名"],
  ["witnessed", "平台见证"],
  ["simulated", "模拟主人"],
  ["declared", "对方声明，未签名"],
];

/**
 * 全校看板：公开的那一层。谁都能看，所以只有每张单的起止地点、时间、跑腿费和状态，没有品名、原话和往来消息；
 * 一张单的细节只有它的双方在自己手机上看得到。下半页是给想接进来的开发者的入口。
 */
export function BoardView() {
  const toast = useToast();
  const [tick] = useEvents(null);
  const [world, refreshWorld] = useLive<World>("api/world", tick);
  const [board] = useLive<Board>("api/board", tick);
  const [time, setTime] = useState("11:40");
  const mine = claimedHere();

  const setClock = async (value: string | null) => {
    try {
      await phoneOf(mine[0]!).post("api/clock", { time: value });
      await refreshWorld();
    } catch (err) {
      toast.error(err);
    }
  };

  if (!world || !board) return <p className="muted">正在加载…</p>;
  const people = new Map(world.students.map((s) => [s.id, s]));
  const name = (id: string | null) => (id ? (people.get(id)?.name ?? "外部豚豚的主人") : "");
  const stats = board.stats;
  const signed = CUSTODY.filter(([key]) => (stats.mandates[key] ?? 0) > 0);
  const lines = board.errands
    .filter((e) => ["dispatching", "negotiating", "in_progress", "delivered"].includes(e.status))
    .map((e) => ({ from: e.pickup, to: e.dropoff, tone: "go" as const }));
  const claimed = world.students.filter((s) => !s.external && s.claimed).length;
  const external = world.students.filter((s) => s.external).length;
  const base = window.location.href.split("#")[0]!;

  return (
    <div className="stack">
      <p className="muted">
        <a href="#/">返回</a> · 这一页谁都能看，所以只放公开的内容。一张单带了什么、豚豚之间说了什么，只有它的双方在自己手机上看得到。
      </p>
      <section className="stats">
        <div className="card stat">
          <strong>{stats.completed}</strong>
          <span className="muted small">已完成</span>
        </div>
        <div className="card stat">
          <strong>{stats.open}</strong>
          <span className="muted small">进行中{stats.disputed > 0 && `（其中 ${stats.disputed} 张有异议，等人工处理）`}</span>
        </div>
        <div className="card stat">
          <strong>{stats.failed}</strong>
          <span className="muted small">没办成，积分已退回</span>
        </div>
        <div className="card stat">
          <strong>{stats.messages}</strong>
          <span className="muted small">条 A2A 消息</span>
        </div>
        <div className="card stat">
          <strong className={stats.ledger_balanced ? "plus" : "minus"}>{stats.ledger_balanced ? "账对得上" : "账对不上"}</strong>
          <span className="muted small">
            钱包 {stats.points_in_wallets} + 担保中 {stats.points_frozen} = 发放 {stats.points_minted}
            。三个数分别来自同学表、互助单表和流水里的发放记录，不是同一个数算三遍。
          </span>
        </div>
        <div className="card stat">
          <strong>{Object.values(stats.mandates).reduce((a, b) => a + (b ?? 0), 0)}</strong>
          <span className="muted small">
            次主人点头{signed.length > 0 && `：${signed.map(([key, label]) => `${label} ${stats.mandates[key]}`).join("，")}`}
          </span>
        </div>
      </section>

      <section className="card stack">
        <div className="row">
          <strong>
            校园时间 {world.clock}
            {world.demo_clock && "（演示时间）"}
          </strong>
          {mine.length > 0 ? (
            <span className="row">
              <input className="input time-input" type="time" value={time} onChange={(event) => setTime(event.target.value)} aria-label="拨到几点" />
              <button className="btn" onClick={() => void setClock(time)}>
                拨到这个时间
              </button>
              {world.demo_clock && (
                <button className="btn btn-ghost" onClick={() => void setClock(null)}>
                  恢复真实时间
                </button>
              )}
            </span>
          ) : (
            <span className="muted small">认领一位同学之后才能拨时间</span>
          )}
        </div>
        <p className="muted small">
          同学们按各自的作息有空。半夜来演示时没人接单是正常的，把时间拨到饭点即可，页面会一直标着“演示”。有单在办时不能拨，免得动了别人约好的时间。 现在{" "}
          {claimed} 位同学有真人在当，{world.students.length - claimed - external} 位由模拟主人回答，外部接入的豚豚 {external} 只。
        </p>
        <CampusMap places={world.places} lines={lines} height={260} />
      </section>

      <section className="card stack">
        <strong>最近的互助单</strong>
        {board.errands.length === 0 && <Empty title="还没有互助单" hint="去“三台手机同屏”发一单。" />}
        <ul className="errand-list">
          {board.errands.map((errand) => (
            <li key={errand.id} className="errand-row">
              <span>
                <strong>{name(errand.requester_id)}</strong>：{errand.pickup} → {errand.dropoff}，{errand.deadline} 前
                {errand.helper_id && `，${name(errand.helper_id)}接的`}
              </span>
              <span className="muted small">
                {STATUS_FOR_HELPER[errand.status]} · 第 {errand.round} 轮 · 跑腿费 {errand.fee} 分{errand.frozen > 0 && ` · 担保中 ${errand.frozen} 分`}
              </span>
            </li>
          ))}
        </ul>
      </section>

      <section className="card stack">
        <strong>想让自己的智能体接进来</strong>
        <p className="muted small">
          豚豚之间说的是公开协议 A2A 1.0，加一个互助单扩展。照着协议文档，用任何语言写的智能体都能登记进来、发单或者接单；仓库里的 tools/external_agent.py 和
          tools/external_helper.py 是两个只照文档写的例子。
        </p>
        <ul className="links">
          <li>
            <a href={`${base}protocol/errand/v1`} target="_blank" rel="noreferrer">
              协议文档
            </a>
            <span className="muted small"> 怎么登记、消息长什么样、授权书怎么签、出错怎么报</span>
          </li>
          <li>
            <a href={`${base}a2a/agents`} target="_blank" rel="noreferrer">
              全部豚豚的名片
            </a>
            <span className="muted small"> 每张都有平台的签名；只写主人愿意公开的内容</span>
          </li>
          <li>
            <a href={`${base}.well-known/jwks.json`} target="_blank" rel="noreferrer">
              平台的公钥
            </a>
            <span className="muted small"> 验名片、验平台见证的同意、验完成回执都用它</span>
          </li>
          <li>
            <a href={`${base}docs`} target="_blank" rel="noreferrer">
              接口文档
            </a>
            <span className="muted small"> 页面用的和豚豚之间用的全部接口</span>
          </li>
        </ul>
      </section>
    </div>
  );
}
