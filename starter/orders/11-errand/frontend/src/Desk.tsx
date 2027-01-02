import { useEffect, useState } from "react";
import { useLive } from "./live";
import type { World } from "./types";

const FIRST = "s05"; // 沈星河发单

function nearby(world: World | null): string[] {
  const all = (world?.students ?? []).filter((s) => !s.external);
  const first = all.find((s) => s.id === FIRST);
  if (!world || !first) return [FIRST];
  const hour = Number(world.clock.slice(0, 2));
  const score = (s: (typeof all)[number]) => (s.dorm === first.dorm ? 2 : 0) + (s.free_hours.includes(hour) ? 1 : 0);
  const others = all.filter((s) => s.id !== FIRST).sort((a, b) => score(b) - score(a) || a.id.localeCompare(b.id));
  return [FIRST, ...others.slice(0, 2).map((s) => s.id)];
}

function useWide(): boolean {
  const query = "(min-width: 900px)";
  const [wide, setWide] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const sync = () => setWide(media.matches);
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);
  return wide;
}

/**
 * 三机同屏：三位同学的手机并排放，每一格都是完整的手机页面（各有各的实时连接和本机钥匙）。
 * 在左边发一单，右边两台会跳出请求；在这里点和在真手机上点完全一样。
 */
export function Desk() {
  const [world] = useLive<World>("api/world");
  const [picked, setPicked] = useState<string[] | null>(null);
  // 另外两台默认放和发单人同一栋楼、这会儿通常有空的两位：豚豚最先问的多半就是他们，演示时请求会跳到这两台上
  const ids = picked ?? nearby(world);
  const setIds = setPicked;
  const base = window.location.href.split("#")[0]!;
  const wide = useWide();
  if (!world) return <p className="muted">正在加载…</p>;
  // 手机上放不下三台并排；而且每一格一打开就会认领一位同学，在手机上等于一下占掉三位
  if (!wide)
    return (
      <section className="card stack">
        <h2>三机同屏要在电脑上看</h2>
        <p className="muted">这个页面把三位同学的手机并排放在一块屏幕上，屏幕太窄放不下。你现在拿的就是一台手机：直接选一位同学来当就行。</p>
        <a className="btn btn-primary" href="#/">
          去选一位同学
        </a>
      </section>
    );

  return (
    <div className="stack">
      <p className="muted">
        <a href="#/">返回</a> · 三格里的同学都由你来扮演：每一格打开时就在这台设备上认领了那位同学，各有各的会话和钥匙，豚豚会等你点。
        没放在这里的同学由“模拟主人”按各自的作息和底线回答，页面上会标明。第一次用，点左边那台的“填个例子”再“交给豚豚”。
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
              {world.students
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
