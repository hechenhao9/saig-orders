/* SAIG 共用界面层：明暗主题切换（左下角按钮，快捷键 Alt+T）。说明见 ui.css。 */
(function () {
  // 朗读声音（common/ui/voice.js）：会出声的页面自动换成本机神经网络人声
  if ("speechSynthesis" in window && !document.querySelector('script[src*="/_ui/voice.js"]')) {
    var vs = document.createElement("script"); vs.src = "/_ui/voice.js"; document.head.appendChild(vs);
  }

  var KEY = "saig-theme";            // "light" | "dark"，不设则按页面原生配色
  var root = document.documentElement;

  function lum(c) {                   // 读 rgb()/rgba() 的亮度，透明当白色
    var m = /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?/.exec(c || "");
    if (!m || (m[4] !== undefined && +m[4] === 0)) return 1;
    return (0.2126 * m[1] + 0.7152 * m[2] + 0.0722 * m[3]) / 255;
  }
  function nativeTheme() {
    if (root.dataset.nativeTheme) return root.dataset.nativeTheme;
    var b = document.body ? getComputedStyle(document.body).backgroundColor : "";
    var bg = lum(b) === 1 && b.indexOf("rgba(0, 0, 0, 0)") === 0 ? getComputedStyle(root).backgroundColor : b;
    return (root.dataset.nativeTheme = lum(bg) < 0.45 ? "dark" : "light");
  }
  function current() { return localStorage.getItem(KEY) || nativeTheme(); }
  function apply() {
    var want = current();
    if (want !== nativeTheme()) root.setAttribute("data-theme-flip", ""); else root.removeAttribute("data-theme-flip");
    root.setAttribute("data-theme", want);
    var b = document.querySelector(".saig-theme-btn");
    if (b) {
      b.textContent = want === "dark" ? "☀" : "☾";
      b.title = want === "dark" ? "切换到亮色（Alt+T）" : "切换到暗色（Alt+T）";
      b.setAttribute("aria-label", b.title);
    }
  }
  function toggle() { localStorage.setItem(KEY, current() === "dark" ? "light" : "dark"); apply(); }
  window.saigTheme = { toggle: toggle, current: current };

  // 公安题页面（#01–#10）用 /common/theme.js 的 CSS 变量暗色主题，那里已有切换按钮，这里不再重复
  if (document.querySelector('script[src*="/common/theme.js"]')) return;

  function init() {
    if (!document.querySelector(".saig-theme-btn")) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "saig-theme-btn"; b.setAttribute("data-keep-color", "");
      b.addEventListener("click", toggle);
      document.body.appendChild(b);
    }
    apply();
  }
  // 手机页面底部常有固定的标签栏（如「豚豚 / 日记 / 我的」），把主题按钮和右下角 AI 状态条抬到它上面，避免挡住
  function liftAboveBottomBars() {
    var H = window.innerHeight, W = window.innerWidth, lift = 0, bars = [];
    var els = document.body ? document.body.getElementsByTagName("*") : [];
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.classList.contains("saig-theme-btn") || el.id === "aib" || el.closest("#aib")) continue;
      var cs = getComputedStyle(el);
      if (cs.position !== "fixed" && cs.position !== "sticky") continue;
      var r = el.getBoundingClientRect();
      if (r.width > W * 0.6 && r.height > 0 && r.height < H * 0.4 && r.bottom > H * 0.6) bars.push(r);
    }
    // 底部可能叠着几层（标签栏、输入框、快捷语），逐层往上找连续的一摞
    for (var changed = true; changed;) {
      changed = false;
      for (var j = 0; j < bars.length; j++) {
        if (bars[j].bottom >= H - lift - 4 && bars[j].top < H - lift - 1) { lift = H - bars[j].top; changed = true; }
      }
    }
    var off = lift ? Math.round(lift + 8) + "px" : "";
    var b = document.querySelector(".saig-theme-btn"); if (b) b.style.bottom = off;
    var a = document.getElementById("aib"); if (a) a.style.bottom = off;
  }
  window.addEventListener("resize", liftAboveBottomBars);
  [300, 1200, 3000].forEach(function (t) { setTimeout(liftAboveBottomBars, t); });

  document.addEventListener("keydown", function (e) { if (e.altKey && (e.key === "t" || e.key === "T")) toggle(); });
  window.addEventListener("storage", function (e) { if (e.key === KEY) apply(); });   // 多标签页同步
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();

/* 细节体验：加载进度条、出错提示、断网提示。不改页面自己的逻辑，只在 fetch 外面包一层观察。
   - 请求超过 0.3 秒没回来：顶部走细进度条，回来后收起；
   - 后端连不上或返回 500：右上角提示“没有完成，请重试”，6 秒内同类提示只出一次，页面原有的提示照常；
   - 点按钮发起的请求超过 0.3 秒：按钮转圈、暂不可重复点；
   - 浏览器断网 / 恢复：各提示一次。 */
(function () {
  if (window.__saigFeedback || !window.fetch) return;
  window.__saigFeedback = true;
  var bar, box, inflight = 0, timer = null, lastToast = {};

  function ready(fn) { if (document.body) fn(); else document.addEventListener("DOMContentLoaded", fn); }
  function progress(on) {
    ready(function () {
      if (!bar) { bar = document.createElement("div"); bar.className = "saig-progress"; bar.setAttribute("aria-hidden", "true"); document.body.appendChild(bar); }
      if (on) { bar.className = "saig-progress"; void bar.offsetWidth; bar.className = "saig-progress on"; }
      else if (bar.className.indexOf(" on") > 0) { bar.className = "saig-progress done"; }
    });
  }
  function toast(text, kind, ms) {
    var now = Date.now();
    if (lastToast[text] && now - lastToast[text] < 6000) return;
    lastToast[text] = now;
    ready(function () {
      if (!box) { box = document.createElement("div"); box.className = "saig-toasts"; box.setAttribute("role", "status"); box.setAttribute("aria-live", "polite"); document.body.appendChild(box); }
      var t = document.createElement("div"), msg = document.createElement("span"), x = document.createElement("button");
      t.className = "saig-toast " + (kind || ""); msg.textContent = text; x.textContent = "×"; x.setAttribute("aria-label", "关闭提示");
      function close() { t.className += " out"; setTimeout(function () { t.remove(); }, 260); }
      x.addEventListener("click", close); t.appendChild(msg); t.appendChild(x); box.appendChild(t);
      setTimeout(close, ms || 5000);
    });
  }
  window.saigToast = toast;

  var QUIET = /\/api\/(tts|llm)|\/health/;       // 自带兜底的接口不打扰用户
  var nativeFetch = window.fetch.bind(window);
  // 按钮点下去后请求超过 0.3 秒：按钮上转圈并暂时不能再点，防止重复提交，请求回来立即恢复
  var clicked = null, clickedAt = 0;
  document.addEventListener("click", function (e) {
    var b = e.target && e.target.closest && e.target.closest("button,.btn,input[type=submit]");
    if (b && !b.classList.contains("saig-theme-btn")) { clicked = b; clickedAt = Date.now(); }
  }, true);
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || "";
    inflight++;
    var btn = clicked && Date.now() - clickedAt < 80 ? clicked : null;      // 这次请求是刚才那次点击发起的
    clicked = null;
    var busyTimer = btn && setTimeout(function () { btn.classList.add("saig-busy"); btn.setAttribute("aria-busy", "true"); }, 300);
    if (!timer) timer = setTimeout(function () { if (inflight > 0) progress(true); }, 300);
    function settle() {
      if (btn) { clearTimeout(busyTimer); btn.classList.remove("saig-busy"); btn.removeAttribute("aria-busy"); }
      inflight = Math.max(0, inflight - 1);
      if (inflight === 0) { clearTimeout(timer); timer = null; progress(false); }
    }
    return nativeFetch(input, init).then(function (r) {
      settle();
      if (r.status === 500 && !QUIET.test(url)) toast("服务器处理出错，这一步没有完成，请重试一次。", "err");
      return r;
    }, function (e) {
      settle();
      if (!(e && e.name === "AbortError") && !QUIET.test(url)) toast(navigator.onLine === false ? "网络已断开，这一步没有完成。" : "连不上本机服务，请确认程序还在运行后重试。", "err");
      throw e;
    });
  };
  window.addEventListener("offline", function () { toast("网络已断开。已保存的数据都在本机数据库里，不会丢。", "err", 8000); });
  window.addEventListener("online", function () { toast("网络已恢复。", "ok", 3000); });
})();
