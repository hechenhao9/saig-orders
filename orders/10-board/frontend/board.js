/* #10 shared front-end: API helper with pairing code, live updates (SSE), offline schematic map. */
const B = (() => {
  const qs = new URLSearchParams(location.search);
  const key = qs.get('k') || localStorage.getItem('saig10_pair') || '';
  if (qs.get('k')) localStorage.setItem('saig10_pair', qs.get('k'));
  const H = () => (key ? {'x-pair': key} : {});
  async function api(path, opt = {}) {
    opt.headers = Object.assign({'content-type': 'application/json'}, H(), opt.headers || {});
    if (opt.body && typeof opt.body !== 'string') opt.body = JSON.stringify(opt.body);
    const r = await fetch(path, opt);
    if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(m); }
    return r.json();
  }
  const k = (u) => key ? u + (u.includes('?') ? '&' : '?') + 'k=' + encodeURIComponent(key) : u;
  function live(onChange) {
    let es, last = '';
    const open = () => {
      es = new EventSource(k('/api/events'));
      es.onmessage = (e) => { if (e.data !== last) { last = e.data; onChange(JSON.parse(e.data)); } };
      es.onerror = () => { es.close(); setTimeout(open, 3000); };
    };
    open();
  }
  const pad = (n) => String(n).padStart(2, '0');
  function t(ts, full) {
    const d = new Date(ts * 1000);
    const hm = pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
    return full ? (d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + hm : hm;
  }
  function ago(ts) {
    const s = Date.now() / 1000 - ts;
    if (s < 60) return '刚刚'; if (s < 3600) return Math.floor(s / 60) + ' 分钟前';
    if (s < 86400) return Math.floor(s / 3600) + ' 小时前'; return Math.floor(s / 86400) + ' 天前';
  }
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const LVN = ['提示', '一般', '较高', '高'];
  const ST = {'待复核': 'st-p', '确认': 'st-c', '误报': 'st-f', '已处置': 'st-d'};
  const snap = (n) => k('/snap/' + encodeURIComponent(n));

  // ---- offline schematic map (fictional layout; no tiles, no network) ----
  const BASE = `
  <defs>
    <pattern id="g" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M40 0H0V40" fill="none" stroke="#e8ecf2" stroke-width="1"/></pattern>
    <radialGradient id="pulse"><stop offset="0" stop-color="#ef4444" stop-opacity=".45"/><stop offset="1" stop-color="#ef4444" stop-opacity="0"/></radialGradient>
  </defs>
  <rect width="1000" height="640" fill="#f6f8fb"/><rect width="1000" height="640" fill="url(#g)"/>
  <path d="M790 0 C850 200 930 380 1000 520 L1000 0 Z" fill="#cfe3f7"/>
  <text x="930" y="120" fill="#5b8bc0" font-size="22" font-weight="600" transform="rotate(62 930 120)">长 江</text>
  <path d="M735 0 C795 200 875 380 950 640 L1000 640 L1000 520 C930 380 850 200 790 0Z" fill="#dff0dc"/>
  <text x="812" y="232" fill="#4f8a4a" font-size="17">江滩公园</text>
  <g fill="#eceff4" stroke="#dde2ea">
    <rect x="30" y="30" width="250" height="150" rx="6"/><rect x="320" y="30" width="130" height="150" rx="6"/>
    <rect x="510" y="30" width="190" height="150" rx="6"/><rect x="30" y="220" width="230" height="140" rx="6"/>
    <rect x="320" y="220" width="130" height="140" rx="6"/><rect x="520" y="220" width="170" height="90" rx="6"/>
    <rect x="30" y="410" width="250" height="180" rx="6"/><rect x="420" y="410" width="150" height="180" rx="6"/>
    <rect x="700" y="420" width="140" height="170" rx="6"/>
  </g>
  <rect x="300" y="420" width="110" height="90" rx="10" fill="#fdf3d8" stroke="#ecd9a3"/><text x="322" y="530" font-size="16" fill="#9a7b2f">市民广场</text>
  <rect x="40" y="440" width="220" height="140" rx="6" fill="#efe9f7" stroke="#ddd2ee"/><text x="110" y="575" font-size="16" fill="#7c6aa0">老旧小区</text>
  <rect x="40" y="40" width="160" height="100" rx="6" fill="#e9f1fb" stroke="#d3e1f3"/><text x="90" y="100" font-size="16" fill="#5d7ea6">中学</text>
  <g fill="none" stroke="#fff" stroke-linecap="round">
    <path d="M0 200 C300 196 520 204 760 200" stroke-width="22"/><path d="M0 385 C300 380 560 392 870 385" stroke-width="22"/>
    <path d="M735 0 C795 200 875 380 950 640" stroke-width="20"/><path d="M300 0 V640" stroke-width="18"/>
    <path d="M560 330 L690 560" stroke-width="14"/>
  </g>
  <g fill="none" stroke="#cfd6e1" stroke-linecap="round">
    <path d="M0 200 C300 196 520 204 760 200" stroke-width="1"/><path d="M0 385 C300 380 560 392 870 385" stroke-width="1"/>
    <path d="M300 0 V640" stroke-width="1"/>
  </g>
  <path d="M485 60 V370" stroke="#f3d7b4" stroke-width="16" stroke-linecap="round"/>
  <path d="M485 60 V370" stroke="#e7b77d" stroke-width="1.5" stroke-dasharray="6 6"/>
  <g font-size="17" fill="#7b8494">
    <text x="60" y="193">中山大道</text><text x="60" y="378">解放大道</text><text x="306" y="625">京汉路</text>
    <text x="495" y="90" fill="#b07a3a">步行街</text><text x="600" y="470" transform="rotate(60 600 470)">黎黄陂路</text>
    <text x="655" y="40" transform="rotate(70 655 40)">沿江大道</text>
  </g>
  <g transform="translate(286 248)"><rect width="28" height="20" rx="4" fill="#2f6fde"/><text x="14" y="15" font-size="13" fill="#fff" text-anchor="middle" font-weight="700">M</text></g>
  <rect x="0" y="592" width="1000" height="48" fill="#ffffffcc"/>
  <text x="14" y="612" font-size="14" fill="#9aa3b2">未标定点位（新接入的摄像头先放这里，可拖到实际位置）</text>
  <text x="986" y="630" font-size="14" fill="#9aa3b2" text-anchor="end">示意图 · 虚构点位，不代表真实布控</text>`;
  const LVC = ['#16a34a', '#e8b500', '#f07a1a', '#d93025'];
  function map(svg, {onPick, editable, labels = true, dark = false}) {
    svg.setAttribute('viewBox', '0 0 1000 640');
    svg.innerHTML = BASE + '<g class="cams"></g>';
    if (dark) svg.classList.add('dark');
    const g = svg.querySelector('.cams');
    let drag = null;
    function pt(e) { const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); }
    if (editable) {
      svg.addEventListener('pointermove', (e) => { if (!drag) return; const p = pt(e); drag.x = Math.round(p.x); drag.y = Math.round(p.y); drag.el.setAttribute('transform', `translate(${drag.x} ${drag.y})`); drag.moved = true; });
      svg.addEventListener('pointerup', () => { if (drag && drag.moved) editable(drag.name, drag.x, drag.y); drag = null; });
    }
    return function render(cams, sel, hi) {
      g.innerHTML = '';
      for (const c of cams) {
        const pend = c.pending || 0, tot = c.total || 0;
        const col = pend ? LVC[Math.max(1, c.max_level || 1)] : (tot ? '#16a34a' : '#9aa3b2');
        const el = document.createElementNS('http://www.w3.org/2000/svg', 'g');
        el.setAttribute('transform', `translate(${c.x} ${c.y})`);
        el.setAttribute('class', 'cam' + (c.name === sel ? ' sel' : '') + (c.name === hi ? ' hi' : ''));
        el.innerHTML = (pend ? `<circle r="36" fill="url(#pulse)" class="pulse"/>` : '') +
          (c.name === sel || c.name === hi ? `<circle r="26" fill="none" stroke="#2563eb" stroke-width="3"/>` : '') +
          `<circle r="19" fill="${col}" stroke="#fff" stroke-width="3"/>` +
          `<text y="6" text-anchor="middle" font-size="16" font-weight="700" fill="#fff">${tot}</text>` +
          (labels ? `<text y="40" text-anchor="middle" font-size="17" class="lbl">${esc(c.name)}${pend ? ' · 待' + pend : ''}</text>` : '');
        el.style.cursor = 'pointer';
        el.addEventListener('pointerdown', (e) => { if (editable && e.altKey) { drag = {el, name: c.name, x: c.x, y: c.y}; e.preventDefault(); } });
        el.addEventListener('click', () => { if (!drag || !drag.moved) onPick && onPick(c.name); });
        const tt = document.createElementNS('http://www.w3.org/2000/svg', 'title');
        tt.textContent = `${c.name}（${c.location || ''}）\n今日提示 ${tot} 条，待复核 ${pend} 条`;
        el.appendChild(tt);
        g.appendChild(el);
      }
    };
  }
  return {api, k, live, t, ago, esc, LVN, ST, snap, map, key};
})();
