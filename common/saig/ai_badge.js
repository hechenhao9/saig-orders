/* 右下角「AI」小标：显示当前大模型和调用次数；在运行程序的电脑上点开可填 Key、测试连接。 */
(function () {
  if (window.__aiBadge || /[?&]nobadge/.test(location.search)) return;
  window.__aiBadge = true;
  var local = /^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname);
  var css = document.createElement('style');
  css.textContent =
    '#aib{position:fixed;right:12px;bottom:12px;z-index:2147483000;font:13px/1.3 system-ui,"Microsoft YaHei",sans-serif}' +
    '#aib .pill{display:flex;align-items:center;gap:6px;padding:6px 11px;border-radius:999px;background:#111827;color:#fff;cursor:pointer;box-shadow:0 2px 10px rgba(0,0,0,.25);user-select:none}' +
    '#aib .dot{width:8px;height:8px;border-radius:50%;background:#9ca3af}' +
    '#aib .on .dot{background:#22c55e}#aib .err .dot{background:#ef4444}' +
    '#aib .panel{position:absolute;right:0;bottom:42px;width:330px;background:#fff;color:#111;border-radius:12px;padding:14px;box-shadow:0 8px 30px rgba(0,0,0,.25);display:none}' +
    '#aib .panel.show{display:block}#aib h4{margin:0 0 8px;font-size:15px}' +
    '#aib label{display:block;margin:8px 0 3px;color:#555;font-size:12px}' +
    '#aib input,#aib select{width:100%;box-sizing:border-box;padding:7px;border:1px solid #d1d5db;border-radius:7px;font-size:13px}' +
    '#aib button{margin-top:10px;padding:7px 12px;border:0;border-radius:7px;background:#2563eb;color:#fff;cursor:pointer;font-size:13px}' +
    '#aib .msg{margin-top:8px;font-size:12px;white-space:pre-wrap}#aib .muted{color:#6b7280;font-size:12px}' +
    '#aib a{color:#2563eb}#aib table{width:100%;font-size:11px;border-collapse:collapse;margin-top:6px}#aib td{padding:2px 3px;border-top:1px solid #eee}' +
    '@media print{#aib{display:none}}';
  document.head.appendChild(css);
  var box = document.createElement('div');
  box.id = 'aib';
  box.innerHTML = '<div class="panel"></div><div class="pill"><span class="dot"></span><span class="txt">AI …</span></div>';
  document.body.appendChild(box);
  var pill = box.querySelector('.pill'), panel = box.querySelector('.panel'), txt = box.querySelector('.txt');
  var st = null;

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }

  function refresh() {
    fetch('/api/ai/status').then(function (r) { return r.json(); }).then(function (s) {
      st = s;
      pill.className = 'pill ' + (s.enabled ? (s.fail && !s.ok ? 'err' : 'on') : '');
      txt.textContent = s.enabled ? ('AI · ' + s.model + (s.calls ? ' · ' + s.ok + ' 次' : '')) : 'AI 未接入 · 点此配置';
    }).catch(function () {});
  }

  function render() {
    if (!st) return;
    var h = '<h4>大模型接入</h4>';
    if (st.enabled) {
      h += '<div>当前：<b>' + esc(st.provider_name) + '</b> · ' + esc(st.model) + '</div>' +
        '<div class="muted">看图：' + esc(st.vision_model || '未配置') + '　画图：' + esc(st.image_model || '未配置') + '</div>' +
        '<div class="muted">本次运行调用 ' + st.calls + ' 次，成功 ' + st.ok + (st.last_ms != null ? '，最近一次 ' + st.last_ms + ' ms' : '') + '</div>' +
        (st.last_error ? '<div class="muted" style="color:#b91c1c">最近错误：' + esc(st.last_error) + '</div>' : '');
    } else {
      h += '<div class="muted">没有配置时各功能用本地规则照常运行；配置后由大模型理解和生成，事实仍按本店/本题数据校验。</div>';
    }
    if (local) {
      var opts = Object.keys(st.providers).map(function (k) {
        return '<option value="' + k + '"' + (st.provider === k ? ' selected' : '') + '>' + esc(st.providers[k].name) + '</option>';
      }).join('');
      h += '<label>服务商</label><select id="aib-p">' + opts + '</select>' +
        '<div class="muted" id="aib-sign"></div>' +
        '<label>API Key' + (st.key_hint ? '（已保存 ' + esc(st.key_hint) + '，不改可留空）' : '') + '</label><input id="aib-k" type="password" autocomplete="off">' +
        '<label>模型（留空用推荐）</label><input id="aib-m" placeholder="">' +
        '<button id="aib-save">保存并测试</button> <button id="aib-test" style="background:#4b5563">只测试</button>' +
        '<div class="msg" id="aib-msg"></div>';
    } else {
      h += '<div class="muted" style="margin-top:8px">在运行程序的电脑上可修改配置。</div>';
    }
    h += '<div id="aib-log"></div>';
    panel.innerHTML = h;
    if (local) {
      var sel = panel.querySelector('#aib-p');
      var sign = function () {
        var p = st.providers[sel.value];
        panel.querySelector('#aib-m').placeholder = p.model || '必填';
        panel.querySelector('#aib-sign').innerHTML = p.signup ? '申请 Key：<a href="' + esc(p.signup) + '" target="_blank" rel="noopener">' + esc(p.signup) + '</a>' : '';
      };
      sel.onchange = sign; sign();
      var msg = panel.querySelector('#aib-msg');
      var show = function (r) {
        msg.style.color = r.ok ? '#15803d' : '#b91c1c';
        msg.textContent = r.ok ? ('连接成功，模型 ' + r.model + ' 回复「' + r.reply + '」，' + r.ms + ' ms') : ('失败：' + (r.error || r.detail || '未知错误'));
        refresh(); setTimeout(function () { render(); }, 400);
      };
      panel.querySelector('#aib-test').onclick = function () {
        msg.textContent = '测试中…';
        fetch('/api/ai/test', {method: 'POST'}).then(function (r) { return r.json(); }).then(show);
      };
      panel.querySelector('#aib-save').onclick = function () {
        var key = panel.querySelector('#aib-k').value.trim();
        if (!key && !st.key_hint && sel.value !== 'ollama') { msg.textContent = '请先填 API Key'; return; }
        msg.textContent = '保存并测试中…';
        fetch('/api/ai/config', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({provider: sel.value, key: key || '__keep__', model: panel.querySelector('#aib-m').value})})
          .then(function (r) { return r.json(); }).then(show);
      };
    }
    fetch('/api/ai/calls?n=8').then(function (r) { return r.json(); }).then(function (rows) {
      if (!rows.length) return;
      panel.querySelector('#aib-log').innerHTML = '<div class="muted" style="margin-top:10px">最近调用</div><table>' + rows.map(function (c) {
        return '<tr><td>' + esc(c.ts.slice(11)) + '</td><td>#' + esc(c.order) + '</td><td>' + esc(c.purpose) + '</td><td>' + (c.ok ? '✓' : '✗') + '</td><td>' + c.ms + 'ms</td></tr>';
      }).join('') + '</table>';
    });
  }

  pill.onclick = function () { panel.classList.toggle('show'); if (panel.classList.contains('show')) render(); };
  refresh();
  setInterval(refresh, 8000);
  window.addEventListener('ai-called', refresh);
})();
