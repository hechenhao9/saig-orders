import { api, useToast } from "@saig/ui";
import { useCallback, useEffect, useRef, useState } from "react";

/**
 * 听服务端的通知（一条 SSE 长连接）。返回 [第几次有变化, 现在连着没有]。
 * 一个页面只开一条：浏览器对同一个网站最多同时开 6 条连接，三台手机同屏时每台只能占一条。
 */
export function useEvents(url: string | null): [number, boolean] {
  const [tick, setTick] = useState(0);
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    if (!url) return;
    const source = new EventSource(url);
    let timer: number | undefined;
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false); // 浏览器会自己重连
    source.onmessage = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setTick((n) => n + 1), 60); // audit: ok（把一连串通知合成一次重拉，不是假装思考）
    };
    return () => {
      window.clearTimeout(timer);
      source.close();
    };
  }, [url]);
  return [tick, connected];
}

/**
 * 拉一份数据；``tick`` 变了就重拉。通知只说“有变化了”，数据总是整份重拉，所以断线重连后不会漏状态。
 * 返回 [数据, 立即重拉]。
 */
export function useLive<T>(path: string | null, tick = 0): [T | null, () => Promise<void>] {
  const toast = useToast();
  const [data, setData] = useState<T | null>(null);
  const latest = useRef(0);

  const refresh = useCallback((): Promise<void> => {
    if (!path) return Promise.resolve();
    const ticket = ++latest.current;
    // 只认最后一次请求，慢的旧结果不覆盖新的
    return api.get<T>(path).then(
      (fresh) => void (ticket === latest.current && setData(fresh)),
      (err: unknown) => void (ticket === latest.current && toast.error(err)),
    );
  }, [path, toast]);

  useEffect(() => void refresh(), [refresh, tick]);

  return [data, refresh];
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
