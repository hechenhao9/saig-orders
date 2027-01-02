import { api, Empty, useToast } from "@saig/ui";
import { useState } from "react";
import { CampusMap } from "./CampusMap";
import { ErrandCard } from "./ErrandCard";
import { useEvents, useLive } from "./live";
import { STATUS_TEXT, type Board, type ErrandDetail, type World } from "./types";

/** 全校看板：所有互助单、账目是否对得上、授权书是谁签的；点开一单看豚豚之间每条原始消息。 */
export function BoardView() {
  const toast = useToast();
  const [tick] = useEvents("api/events");
  const [world, refreshWorld] = useLive<World>("api/world", tick);
  const [board] = useLive<Board>("api/board", tick);
  const [openId, setOpenId] = useState<string | null>(null);
  const [detail] = useLive<ErrandDetail>(openId ? `api/errands/${openId}` : null, tick);
  const [time, setTime] = useState("11:40");

  const setClock = async (value: string | null) => {
    try {
      await api.post("api/clock", { time: value });
      await refreshWorld();
    } catch (err) {
      toast.error(err);
    }
  };

  if (!world || !board) return <p className="muted">正在加载…</p>;
  const people = new Map(world.students.map((s) => [s.id, s]));
  const stats = board.stats;
  const shown = detail && detail.id === openId ? detail : null;
  const lines = board.errands
    .filter((e) => ["dispatching", "negotiating", "in_progress", "delivered"].includes(e.status))
    .map((e) => ({ from: e.card.pickup, to: e.card.dropoff, tone: "go" as const }));

  return (
    <div className="stack">
      <p className="muted">
        <a href="#/">返回</a> · 这一页给评委和想接入的开发者看：全校正在发生什么，以及豚豚之间到底说了什么。
      </p>
      <section className="stats">
        <div className="card stat">
          <strong>{stats.completed}</strong>
          <span className="muted small">已完成</span>
        </div>
        <div className="card stat">
          <strong>{stats.open}</strong>
          <span className="muted small">进行中</span>
        </div>
        <div className="card stat">
          <strong>{stats.messages}</strong>
          <span className="muted small">条 A2A 消息</span>
        </div>
        <div className="card stat">
          <strong className={stats.ledger_balanced ? "plus" : "minus"}>{stats.ledger_balanced ? "账平" : "账不平"}</strong>
          <span className="muted small">
            钱包 {stats.points_in_wallets} + 冻结 {stats.points_frozen} = 发行 {stats.points_minted}
          </span>
        </div>
        <div className="card stat">
          <strong>
            {stats.mandates.device} / {stats.mandates.custodial}
          </strong>
          <span className="muted small">授权书：手机本机签 / 本站代签</span>
        </div>
      </section>

      <section className="card stack">
        <div className="row">
          <strong>
            校园时间 {world.clock}
            {world.demo_clock && "（演示时间）"}
          </strong>
          <span className="row">
            <input className="input fee-input" type="time" value={time} onChange={(event) => setTime(event.target.value)} aria-label="拨到几点" />
            <button className="btn" onClick={() => void setClock(time)}>
              拨到这个时间
            </button>
            {world.demo_clock && (
              <button className="btn btn-ghost" onClick={() => void setClock(null)}>
                恢复真实时间
              </button>
            )}
          </span>
        </div>
        <p className="muted small">同学们按各自的作息有空。半夜来演示时没人接单是正常的，把时间拨到饭点即可，页面会一直标着“演示”。</p>
        <CampusMap places={world.places} lines={lines} height={260} />
      </section>

      <section className="board-cols">
        <div className="card stack">
          <strong>最近的互助单</strong>
          {board.errands.length === 0 && <Empty title="还没有互助单" hint="去“三台手机同屏”发一单。" />}
          <ul className="errand-list">
            {board.errands.map((errand) => (
              <li key={errand.id}>
                <button className={`errand-row ${openId === errand.id ? "on" : ""}`} onClick={() => setOpenId(errand.id)}>
                  <span>
                    <strong>{people.get(errand.requester_id)?.name ?? errand.requester_id}</strong>：{errand.card.item}，{errand.card.pickup} → {errand.card.dropoff}
                  </span>
                  <span className="muted small">
                    {STATUS_TEXT[errand.status]} · 第 {errand.round} 轮 · {errand.terms?.fee ?? errand.card.fee} 分
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
        <div className="stack">
          {!openId && (
            <div className="card">
              <Empty title="点左边一单" hint="看它问了谁、每条消息的原文和每次主人点头的授权书。" />
            </div>
          )}
          {shown && <ErrandCard errand={shown} me={shown.requester_id} people={people} places={world.places} onChanged={() => undefined} />}
        </div>
      </section>
    </div>
  );
}
