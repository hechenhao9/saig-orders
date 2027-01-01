import { useCallback, useSyncExternalStore } from "react";

/**
 * 当前选中的工单记在网址里（#/tickets/12）：刷新不丢，手机的返回键能回到列表，
 * 也可以把某一张工单的链接直接发给别人。用 # 是因为线上挂在子路径下，不需要服务器配合。
 */
const PATTERN = /^#\/tickets\/(\d+)$/;

function subscribe(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

export function parseHash(hash: string): number | null {
  const match = PATTERN.exec(hash);
  return match ? Number(match[1]) : null;
}

export function useSelectedTicket(): [number | null, (id: number | null) => void] {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const select = useCallback((id: number | null) => {
    window.location.hash = id === null ? "" : `#/tickets/${id}`;
  }, []);
  return [parseHash(hash), select];
}
