import { ApiError, useToast } from "@saig/ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { open, sessionOf, type Phone } from "./session";

/**
 * 听服务端的通知（一条 SSE 长连接）。返回 [第几次有变化, 现在连着没有]。
 * 带 ``phone`` 时先用会话换一张一次性的票（凭据不进网址，网址会留在日志和历史记录里），
 * 断线后换新票重连。不带时只收全校看板的动静。
 * 一个页面只开一条：浏览器对同一个网站最多同时开 6 条连接，三台手机同屏时每台只能占一条。
 */
export function useEvents(phone: Phone | null, enabled = true): [number, boolean] {
  const [tick, setTick] = useState(0);
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    if (!enabled) return;
    let source: EventSource | null = null;
    let timer: number | undefined;
    let retry: number | undefined;
    let stopped = false;
    let wait = 1000;

    const connect = async () => {
      let url = "api/events";
      if (phone) {
        try {
          url += `?ticket=${encodeURIComponent((await phone.post<{ ticket: string }>("api/me/events-ticket")).ticket)}`;
        } catch (err) {
          if (err instanceof ApiError && err.status === 401) return; // 会话没了：页面会回到认领那一步
          return again();
        }
      }
      if (stopped) return;
      source = new EventSource(url);
      source.onopen = () => {
        wait = 1000;
        setConnected(true);
        setTick((n) => n + 1); // 断线期间可能漏了通知：连上就整份重拉一次
      };
      source.onerror = () => {
        source?.close(); // 票只能用一次，浏览器自带的重连会拿旧票去撞墙，所以自己来
        again();
      };
      source.onmessage = () => {
        window.clearTimeout(timer);
        timer = window.setTimeout(() => setTick((n) => n + 1), 60); // audit: ok（把一连串通知合成一次重拉，不是假装思考）
      };
    };
    const again = () => {
      setConnected(false);
      if (stopped) return;
      retry = window.setTimeout(() => void connect(), wait); // audit: ok（断线重连的退避）
      wait = Math.min(wait * 2, 15_000);
    };
    void connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      window.clearTimeout(retry);
      source?.close();
    };
  }, [phone, enabled]);
  return [tick, connected];
}

/**
 * 拉一份数据；``tick`` 变了就重拉。通知只说“有变化了”，数据总是整份重拉，所以断线重连后不会漏状态。
 * ``phone`` 为空时拉公开内容。返回 [数据, 立即重拉]。
 */
export function useLive<T>(path: string | null, tick = 0, phone: Phone | null = null): [T | null, () => Promise<T | null>] {
  const toast = useToast();
  const [data, setData] = useState<T | null>(null);
  const latest = useRef(0);

  const refresh = useCallback((): Promise<T | null> => {
    if (!path) return Promise.resolve(null);
    const ticket = ++latest.current;
    // 只认最后一次请求，慢的旧结果不覆盖新的
    return (phone ?? open).get<T>(path).then(
      (fresh) => {
        if (ticket === latest.current) setData(fresh);
        return fresh;
      },
      (err: unknown) => {
        const gone = err instanceof ApiError && err.status === 401; // 会话没了不用报错，页面会回到认领
        if (ticket === latest.current && !gone) toast.error(err);
        return null;
      },
    );
  }, [path, phone, toast]);

  useEffect(() => void refresh(), [refresh, tick]);

  return [data, refresh];
}

/** 这台设备现在有没有认领着这位同学（认领、交还、被接手时会变）。 */
export function useSession(studentId: string): boolean {
  const [held, setHeld] = useState(() => sessionOf(studentId) !== null);
  useEffect(() => {
    const check = () => setHeld(sessionOf(studentId) !== null);
    check();
    window.addEventListener("tuntun-session", check);
    window.addEventListener("storage", check);
    return () => {
      window.removeEventListener("tuntun-session", check);
      window.removeEventListener("storage", check);
    };
  }, [studentId]);
  return held;
}

/** 地址栏 # 后面的路径，如 "/me/s05"。 */
export function useRoute(): string {
  const [route, setRoute] = useState(() => window.location.hash.slice(1) || "/");
  useEffect(() => {
    const onChange = () => setRoute(window.location.hash.slice(1) || "/");
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
