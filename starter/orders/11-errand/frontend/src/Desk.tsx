import { useState } from "react";
import { useLive } from "./live";
import type { World } from "./types";

const DEFAULT = ["s05", "s01", "s03"]; // 沈星河发单；林小满、陈可乐是离二食堂和东3舍最近的两位

/**
 * 三机同屏：三位同学的手机并排放，每一格都是完整的手机页面（各有各的实时连接和本机钥匙）。
 * 在左边发一单，右边两台会跳出请求；在这里点和在真手机上点完全一样。
 */
export function Desk() {
  const [world] = useLive<World>("api/world");
  const [ids, setIds] = useState(DEFAULT);
  const base = window.location.href.split("#")[0]!;

  return (
    <div className="stack">
      <p className="muted">
        <a href="#/">返回</a> · 三格里的同学都由你来扮演，豚豚会等你点。没放在这里的同学由“模拟主人”按各自的作息和底线回答，页面上会标明。
      </p>
      <div className="desk">
        {ids.map((id, index) => (
          <div key={index} className="device">
            <select
              className="input"
              value={id}
              aria-label={`第 ${index + 1} 台手机是谁`}
              onChange={(event) => setIds(ids.map((old, i) => (i === index ? event.target.value : old)))}
            >
              {world?.students
                .filter((s) => !s.external)
                .map((student) => (
                  <option key={student.id} value={student.id} disabled={ids.includes(student.id) && student.id !== id}>
                    {student.name}（{student.dorm}）
                  </option>
                ))}
            </select>
            <iframe title={`第 ${index + 1} 台手机`} src={`${base}#/me/${id}?embed=1`} key={id} />
          </div>
        ))}
      </div>
    </div>
  );
}
