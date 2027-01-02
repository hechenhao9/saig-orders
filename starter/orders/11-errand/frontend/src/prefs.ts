import { useEffect, useState } from "react";

/**
 * “开发者视图”开关。默认关：同学看到的只有人话。打开后才显示给评委和接入方看的内容：
 * 每句话的来源（大模型还是规则）、互助单消息的类型、A2A 任务状态、豚豚之间的原始消息。
 */
const KEY = "tuntun-dev-view";
const EVENT = "tuntun-dev-view";

function read(): boolean {
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

export function useDevView(): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(read);
  useEffect(() => {
    const sync = () => setOn(read());
    window.addEventListener(EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);
  const set = (next: boolean) => {
    try {
      if (next) window.localStorage.setItem(KEY, "1");
      else window.localStorage.removeItem(KEY);
    } catch {
      // 存不了：只在这次打开期间有效
    }
    setOn(next);
    window.dispatchEvent(new Event(EVENT));
  };
  return [on, set];
}
