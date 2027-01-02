import { BoardView } from "./BoardView";
import { Desk } from "./Desk";
import { Home } from "./Home";
import { useRoute } from "./live";
import { Phone } from "./Phone";

/** 按地址栏 # 后面的路径分页：/ 入口，/me/编号 手机，/desk 三机同屏，/board 看板。 */
export function App() {
  const route = useRoute();
  const [path, query = ""] = route.split("?");
  const me = /^\/me\/([\w-]+)$/.exec(path ?? "");
  if (me) return <Phone key={me[1]} studentId={me[1]!} embed={query.includes("embed=1")} />;
  if (path === "/desk") return <Desk />;
  if (path === "/board") return <BoardView />;
  return <Home />;
}
