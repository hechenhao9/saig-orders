import { useCallback, useEffect, useRef, useState } from "react";
import type { Ask } from "./types";

/**
 * 有新的待办时提醒主人。待办是限时的（别人在等回话），只在页面里多一张卡片，主人切到别的应用就错过了。
 * 三样一起上，哪样能用就用哪样：标签页标题上加数字；页面在后台时发系统通知（要主人点过“开启提醒”）；
 * 响一声、震一下（浏览器要求主人先和页面有过交互，否则不出声，这里不强求）。
 */

const TITLE: Record<Ask["kind"], string> = {
  confirm_card: "豚豚整理好了任务卡，等你确认",
  accept_offer: "有同学想请你帮忙",
  confirm_terms: "有人愿意接，等你确认约定",
  confirm_delivery: "对方说送到了，等你确认收货",
  rate: "给对方打个分",
};

type Permission = "granted" | "denied" | "default" | "unsupported";

const permissionNow = (): Permission => (typeof Notification === "undefined" ? "unsupported" : Notification.permission);

function chime(): void {
  try {
    const Audio = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Audio) return;
    const context = new Audio();
    const gain = context.createGain();
    gain.connect(context.destination);
    gain.gain.setValueAtTime(0.0001, context.currentTime);
    [660, 880].forEach((pitch, index) => {
      const tone = context.createOscillator();
      const start = context.currentTime + index * 0.18;
      tone.frequency.value = pitch;
      tone.connect(gain);
      gain.gain.exponentialRampToValueAtTime(0.12, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.16);
      tone.start(start);
      tone.stop(start + 0.17);
    });
    window.setTimeout(() => void context.close(), 800); // audit: ok（两声响完后释放音频设备）
  } catch {
    // 浏览器不让出声（主人还没碰过页面）：还有标题和通知
  }
}

/** 返回 [通知权限, 去申请权限]。``who`` 是这台设备在当的同学，写在通知里，三机同屏时分得清是谁的。 */
export function useAskAlerts(asks: Ask[] | undefined, who: string, quiet: boolean): [Permission, () => void] {
  const [permission, setPermission] = useState<Permission>(permissionNow);
  const seen = useRef<Set<number> | null>(null);
  const base = useRef(document.title);

  useEffect(() => {
    if (!asks) return;
    const ids = new Set(asks.map((ask) => ask.id));
    const fresh = seen.current ? asks.filter((ask) => !seen.current!.has(ask.id) && ask.kind !== "rate") : [];
    seen.current = ids;
    if (!quiet) document.title = asks.length > 0 ? `（${asks.length}）${base.current}` : base.current;
    if (fresh.length === 0 || quiet) return;
    chime();
    navigator.vibrate?.(120);
    if (document.hidden && permissionNow() === "granted") {
      const first = fresh[0]!;
      const note = new Notification(`${who}：${TITLE[first.kind]}`, { body: first.prompt, tag: `tuntun-ask-${first.id}` });
      note.onclick = () => (window.focus(), note.close());
    }
  }, [asks, who, quiet]);

  useEffect(() => {
    const title = base.current;
    return () => void (document.title = title);
  }, []);

  const enable = useCallback(() => {
    if (typeof Notification === "undefined") return;
    void Notification.requestPermission().then(setPermission);
  }, []);
  return [permission, enable];
}

/** 离 ``until`` 还有几秒（每秒更新）；没有期限时是 null。 */
export function useSecondsLeft(until: string | null | undefined): number | null {
  const target = until ? Date.parse(until.endsWith("Z") || until.includes("+") ? until : `${until}Z`) : NaN;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!Number.isFinite(target)) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [target]);
  return Number.isFinite(target) ? Math.max(0, Math.round((target - now) / 1000)) : null;
}

export const clockText = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
