/* 明暗主题切换：默认跟随系统，点按钮后记在本机（localStorage saig-theme，与其他题共用）。 */
(function () {
  var KEY = 'saig-theme', root = document.documentElement;
  function sys() { return window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'; }
  function apply(t) { root.setAttribute('data-theme', t); var b = document.getElementById('saig-theme'); if (b) b.textContent = t === 'dark' ? '☀ 浅色' : '☾ 深色'; }
  var saved = null; try { saved = localStorage.getItem(KEY); } catch (e) {}
  apply(saved || sys());
  function mount() {
    if (document.getElementById('saig-theme')) return;
    var b = document.createElement('button'); b.id = 'saig-theme'; b.className = 'theme-btn'; b.type = 'button'; b.title = '切换明暗主题';
    b.onclick = function () { var t = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'; try { localStorage.setItem(KEY, t); } catch (e) {} apply(t); };
    var h = document.querySelector('header'); (h || document.body).appendChild(b); apply(root.getAttribute('data-theme'));
    if (!h) { b.style.position = 'fixed'; b.style.right = '10px'; b.style.top = '10px'; b.style.zIndex = 9999; b.style.background = '#111827'; }
  }
  document.addEventListener('keydown', function (e) { if (e.altKey && (e.key === 't' || e.key === 'T')) { var b = document.getElementById('saig-theme'); if (b) b.click(); } });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
})();
