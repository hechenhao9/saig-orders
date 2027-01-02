import qrcode from "qrcode-generator";
import { useMemo } from "react";
import { useEvents, useLive } from "./live";
import { claimedHere } from "./session";
import type { World } from "./types";

/** 把一个网址画成二维码（SVG）。 */
function Qr({ url }: { url: string }) {
  const svg = useMemo(() => {
    const code = qrcode(0, "M");
    code.addData(url);
    code.make();
    return code.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
  }, [url]);
  return <div className="qr" role="img" aria-label="用手机扫码打开" dangerouslySetInnerHTML={{ __html: svg }} />;
}

/** 入口：选一位虚构同学当自己；或者打开三机同屏、全校看板。 */
export function Home() {
  const [tick] = useEvents(null);
  const [world] = useLive<World>("api/world", tick);
  const here = window.location.href.split("#")[0]!;
  const local = ["localhost", "127.0.0.1"].includes(window.location.hostname);
  const mine = new Set(claimedHere());

  return (
    <div className="stack home">
      <section className="card stack">
        <h2>每位同学有一只豚豚，豚豚之间互相说话，替主人找人帮忙</h2>
        <p className="muted">
          你对豚豚说一句话，它整理成任务卡，去问顺路的同学的豚豚；对方的豚豚先按主人的规矩筛，再问主人。
          花钱和见面的每一步都要主人亲手确认，并用只存在主人手机里的钥匙签名。全部同学都是虚构的，积分是虚拟的。
        </p>
        <div className="row entry">
          <a className="btn btn-primary wide-only" href="#/desk">
            三台手机同屏看全过程
          </a>
          <a className="btn btn-primary narrow-only" href="#pick">
            选一位同学开始
          </a>
          <a className="btn" href="#/board">
            全校看板和接入说明
          </a>
        </div>
      </section>

      <section className="card join wide-only">
        <div className="stack">
          <h2>用自己的手机加入</h2>
          <p className="muted">扫码后选一位同学认领。两三个人各拿一台手机，就是真正的多端协作：一个人发单，另一个人的手机上会跳出请求。</p>
          {local && <p className="notice">现在是本机地址，手机扫了打不开。用局域网地址或线上地址打开这一页再扫。</p>}
        </div>
        <Qr url={`${here}#/`} />
      </section>

      <section className="card stack" id="pick">
        <h2>选一位同学</h2>
        <p className="muted small">一位同学同一时间只能由一台设备来当。没人当的同学由“模拟主人”按各自的作息和底线回答，页面上都会标明。</p>
        {!world && <p className="muted">正在加载…</p>}
        <ul className="people">
          {world?.students
            .filter((s) => !s.external)
            .map((student) => (
              <li key={student.id}>
                <a className="person" href={`#/me/${student.id}`}>
                  <strong>{student.name}</strong>
                  <span className="muted small">
                    {student.dorm} · {student.bio}
                  </span>
                  <span className="row chips">
                    {mine.has(student.id) ? (
                      <span className="badge badge-ok">这台设备在当</span>
                    ) : student.claimed ? (
                      <span className="badge">别的设备在当</span>
                    ) : (
                      <span className="badge">模拟主人</span>
                    )}
                    {student.rating !== null && <span className="badge">{student.rating} 星</span>}
                    {student.done > 0 && <span className="badge">帮过 {student.done} 单</span>}
                  </span>
                </a>
              </li>
            ))}
        </ul>
      </section>
    </div>
  );
}
