/* SAIG 共用界面层：明暗主题切换（左下角按钮，快捷键 Alt+T）。说明见 ui.css。 */
(function () {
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
