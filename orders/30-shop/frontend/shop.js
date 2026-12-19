// 顾客看到的店铺页：服务器模式从 /api/public/<id> 取数据；导出的静态网页用内嵌数据 + 浏览器内小助手。
(function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const STATIC = !!window.STATIC_SHOP;
  const params = new URLSearchParams(location.search);
  const sid = STATIC ? window.STATIC_SHOP.id : (params.get('id') || location.pathname.split('/').filter(Boolean).pop());
  const SRC = {products: '商品价目', 'products.free_of': '商品备注', 'products.contains': '商品备注', 'products.facts': '商品备注',
    days: '出摊时间', time: '出摊时间', time_end: '出摊时间', location: '出摊地点', payment: '付款方式', delivery: '外送说明',
    reservation: '预订说明', facts: '店主原话', story: '店主说', wechat: '联系方式', phone: '联系方式', promo: '优惠说明',
    time_note: '店主备注', signature: '招牌', name: '店名'};
  let shop = null;
  let lastQ = '';

  function setTheme(cat) {
    const t = ShopArt.theme(cat);
    const r = document.documentElement.style;
    r.setProperty('--bg', t.bg); r.setProperty('--main', t.main); r.setProperty('--dark', t.dark);
    r.setProperty('--soft', t.soft); r.setProperty('--acc', t.acc);
  }

  function status(s) {
    const at = params.get('at') ? new Date(params.get('at')) : new Date();
    const wd = at.getDay() || 7;
    const hm = at.toTimeString().slice(0, 5);
    const el = $('#status');
    if (!s.days || !s.time_start) { el.textContent = '出摊时间见下方'; return; }
    const names = ['', '周一', '周二', '周三', '周四', '周五', '周六', '周日'];
    if (s.days.includes(wd)) {
      if (hm >= s.time_start && hm < s.time_end) { el.textContent = `出摊中 · ${s.time_end} 收摊`; el.className = 'status on'; return; }
      if (hm < s.time_start) { el.textContent = `今天 ${s.time_start} 出摊`; el.className = 'status soon'; return; }
    }
    let next = null;
    for (let i = 1; i <= 7; i++) { const d = ((wd - 1 + i) % 7) + 1; if (s.days.includes(d)) { next = d; break; } }
    el.textContent = next ? `今天已收摊或不出摊 · 下次 ${names[next]} ${s.time_start}` : '出摊时间见下方';
    el.className = 'status';
  }

  function render(s) {
    shop = s;
    document.title = `${s.name} · 黎黄陂路市集`;
    setTheme(s.category);
    $('#banner').innerHTML = ShopArt.banner(s.category);
    $('#name').textContent = s.name;
    $('#cat').textContent = s.category_label;
    $('#tagline').textContent = s.tagline || '';
    status(s);
    const pay = Object.entries(s.payment || {});
    const yes = pay.filter(([, v]) => v).map(([k]) => k), no = pay.filter(([, v]) => !v).map(([k]) => k);
    const rows = [];
    if (s.location) rows.push(['pin', '出摊地点', esc(s.location)]);
    if (s.days_text || s.time_start) rows.push(['clock', '出摊时间', esc(`${s.days_text || ''} ${s.time_start ? s.time_start + '–' + s.time_end : ''}`.trim()) + (s.time_note ? `<span class="k">${esc(s.time_note)}</span>` : '')]);
    if (pay.length) rows.push(['pay', '付款方式', esc(yes.join(' / ') || '—') + (no.length ? `<span class="k">不支持：${esc(no.join('、'))}</span>` : '')]);
    const extra = [];
    if (s.delivery !== null && s.delivery !== undefined) extra.push(s.delivery ? `可配送（${s.delivery_note}）` : '不配送，到摊购买');
    if (s.reservation !== null && s.reservation !== undefined) extra.push(s.reservation ? `可预订（${s.reservation_note}）` : '不接受预订');
    if (extra.length) rows.push(['truck', '配送与预订', esc(extra.join('；'))]);
    if (s.promo) rows.push(['gift', '店主写的优惠', esc(s.promo)]);
    if (s.wechat) rows.push(['chat', '店主微信（虚构）', `${esc(s.wechat)}`, `<button class="copy" data-copy="${esc(s.wechat)}">复制</button>`]);
    $('#info').innerHTML = rows.map(([i, k, v, tail]) => `<li><span class="ico">${ShopArt.ui(i)}</span><span><span class="k">${k}</span><span class="v">${v}</span></span>${tail || ''}</li>`).join('');
    $('#features').innerHTML = (s.features || []).map(f => `<span class="chip">${esc(f)}</span>`).join('');
    $('#pcount').textContent = `${(s.products || []).length} 样`;
    $('#products').innerHTML = (s.products || []).map(p => {
      const tags = [...(p.free_of || []).map(x => `<span class="tag free">不含${esc(x)}</span>`),
        ...(p.options || []).map(x => `<span class="tag free">可做${esc(x)}</span>`),
        ...(p.contains || []).map(x => `<span class="tag has">含${esc(x)}</span>`)].join('');
      const price = p.price_max ? `${p.price}–${p.price_max}` : `${p.price}`;
      return `<article class="prod"><div class="art">${ShopArt.icon(p.icon, s.category, p.name)}<span class="lbl">示意图</span></div>
        <div class="body"><h3>${esc(p.name)}</h3><div class="price">¥${esc(price)} <small>/ ${esc(p.unit)}</small></div>
        <p>${esc(p.desc)}</p><div class="tags">${tags}</div></div></article>`;
    }).join('');
    if (s.story) {
      $('#story-card').hidden = false;
      $('#story').textContent = s.story;
      $('#owner').textContent = `— ${s.owner || (s.owner_note || '').replace('虚构摊主·', '') || '店主'}（虚构摊主）`;
    }
    $('#views').textContent = s.views ?? '–';
    $('#shield').innerHTML = ShopArt.ui('shield', 14);
    $('#i-bot').innerHTML = ShopArt.ui('bot');
    $('#i-share').innerHTML = ShopArt.ui('share');
    $('#engine').textContent = s.llm && s.llm.enabled ? `大模型润色：${s.llm.model}` : (STATIC ? '离线引擎（网页内运行）' : '离线引擎');
    const q = [];
    if (s.products && s.products[0]) q.push(`${s.products[0].name}多少钱`);
    q.push('最便宜的是哪个', '几点出摊', '在哪里', '能微信付吗', '能预订吗', '能送吗');
    if (['coffee', 'tea', 'bakery', 'food'].includes(s.category)) q.splice(2, 0, '有没有不含奶的');
    $('#quick').innerHTML = q.map(x => `<button type="button">${esc(x)}</button>`).join('');
    // 分享
    $('#url').textContent = s.url || location.href;
    if (STATIC) $('#qr').innerHTML = window.STATIC_QR || '';
    else $('#qr').innerHTML = `<img src="/api/shops/${encodeURIComponent(sid)}/qr.svg" alt="店铺二维码，扫码打开 ${esc(s.name)}">`;
    if (STATIC) $('#b-poster').remove(); else $('#b-poster').href = `/api/shops/${encodeURIComponent(sid)}/poster.png?download=1`;
    if (location.hash.length > 1) { const el = document.getElementById(location.hash.slice(1)); if (el) el.scrollIntoView(); }
  }

  function addMsg(text, who, extra = {}) {
    const d = document.createElement('div');
    d.className = `m ${who}${extra.unknown ? ' unk' : ''}`;
    d.textContent = text;
    if (extra.grounded && extra.grounded.length) {
      const src = document.createElement('span');
      src.className = 'src';
      src.textContent = '依据：' + [...new Set(extra.grounded.map(g => SRC[g] || g))].join('、') + (extra.by === 'llm' ? ' · AI 回答（' + (extra.model || '') + '）' : (extra.polished ? ' · 大模型润色' : ''));
      d.appendChild(src);
    }
    if (extra.unknown) {
      const b = document.createElement('button');
      b.className = 'leave'; b.type = 'button'; b.textContent = '留言给店主';
      b.addEventListener('click', () => leaveForm(d, extra.q));
      d.appendChild(b);
    }
    $('#msgs').appendChild(d);
    $('#msgs').scrollTop = 1e6;
    return d;
  }

  function leaveForm(box, q) {
    if (box.querySelector('.leave-form')) return;
    if (STATIC) {
      const p = document.createElement('p');
      p.textContent = shop.wechat ? `这是离线网页，请加店主微信 ${shop.wechat} 留言。` : '这是离线网页，请到摊位当面问店主。';
      box.appendChild(p); return;
    }
    const f = document.createElement('form');
    f.className = 'leave-form';
    f.innerHTML = `<label class="sr" for="lv-t">留言内容</label><textarea id="lv-t" rows="2" required>${esc(q || '')}</textarea>
      <label class="sr" for="lv-n">称呼</label><input id="lv-n" placeholder="怎么称呼你（选填）">
      <label class="sr" for="lv-c">联系方式</label><input id="lv-c" placeholder="微信或手机号（选填，方便店主回复）">
      <button type="submit">发送给店主</button>`;
    f.addEventListener('submit', async e => {
      e.preventDefault();
      const r = await fetch(`/api/public/${encodeURIComponent(sid)}/message`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({text: f.querySelector('#lv-t').value, name: f.querySelector('#lv-n').value, contact: f.querySelector('#lv-c').value, question: q})});
      f.replaceWith(Object.assign(document.createElement('p'), {textContent: r.ok ? '已留言，店主在「留言箱」里能看到。' : '留言失败，请稍后再试。'}));
    });
    box.appendChild(f);
  }

  async function ask(q) {
    q = q.trim();
    if (!q) return;
    lastQ = q;
    addMsg(q, 'me');
    // 先放「正在查」占位；回答回来填回这一问的下面，连续提问时顺序不会错位
    const ph = addMsg('正在查店里的资料…', 'bot');
    ph.style.opacity = '.6'; ph.setAttribute('aria-busy', 'true');
    let a = null;
    if (!STATIC) {
      try {
        const r = await fetch(`/api/public/${encodeURIComponent(sid)}/ask`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({q, history: (window.__h || []).slice(-6)})});
        if (r.ok) a = await r.json();
        window.__h = (window.__h || []).concat([{role: 'user', content: q}, {role: 'assistant', content: a ? a.answer : ''}]);
        window.dispatchEvent(new Event('ai-called'));
      } catch (e) { a = null; }
    }
    if (!a) a = ShopAgent.answer(shop, q);
    ph.replaceWith(addMsg(a.answer, 'bot', {...a, q}));
  }

  function open(id) {
    const el = $(id); el.hidden = false;
    const f = el.querySelector('input, button'); if (f) f.focus();
  }
  document.addEventListener('click', e => {
    const c = e.target.closest('[data-close]');
    if (c) c.closest('.sheet').hidden = true;
    if (e.target.classList.contains('sheet')) e.target.hidden = true;
    const cp = e.target.closest('[data-copy]');
    if (cp) { navigator.clipboard && navigator.clipboard.writeText(cp.dataset.copy); cp.textContent = '已复制'; }
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') document.querySelectorAll('.sheet').forEach(s => (s.hidden = true)); });
  $('#b-ask').addEventListener('click', () => {
    open('#chat');
    if (!$('#msgs').children.length) addMsg(`你好，我是「${shop.name}」的小助手。下面的问题可以直接点，也可以自己打字问。`, 'bot');
  });
  $('#b-share').addEventListener('click', () => open('#share'));
  $('#b-copy').addEventListener('click', () => { navigator.clipboard && navigator.clipboard.writeText($('#url').textContent); $('#b-copy').textContent = '已复制'; });
  $('#quick').addEventListener('click', e => { if (e.target.tagName === 'BUTTON') ask(e.target.textContent); });
  $('#ask-form').addEventListener('submit', e => { e.preventDefault(); ask($('#q').value); $('#q').value = ''; });

  window.ShopPage = {ask, openChat: () => $('#b-ask').click(), openShare: () => open('#share')};

  if (STATIC) render(window.STATIC_SHOP);
  else {
    fetch(`/api/public/${encodeURIComponent(sid)}`).then(r => r.json()).then(s => {
      render(s);
      if (!params.has('noview')) fetch(`/api/public/${encodeURIComponent(sid)}/view`, {method: 'POST'}).then(r => r.json()).then(v => ($('#views').textContent = v.views));
    });
  }
})();
