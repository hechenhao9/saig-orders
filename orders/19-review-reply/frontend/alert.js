// 差评即时提醒：任何店主页面引入这个脚本，新差评 / 紧急评价一进来就弹横幅 + 提示音 + 系统通知。
(function () {
  if (window.__reviewAlert) return; window.__reviewAlert = true;
  const box = document.createElement('div');
  box.id = 'rv-alerts';
  box.style.cssText = 'position:fixed;right:16px;top:64px;z-index:90;display:flex;flex-direction:column;gap:8px;max-width:380px';
  document.addEventListener('DOMContentLoaded', () => document.body.appendChild(box));
  if (document.body) document.body.appendChild(box);
  const escH = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function tone() {
    try { const c = new (window.AudioContext || window.webkitAudioContext)();
      [0, .32, .64].forEach(t => { const o = c.createOscillator(), g = c.createGain(); o.connect(g); g.connect(c.destination);
        o.frequency.value = t === .32 ? 660 : 880; g.gain.setValueAtTime(.25, c.currentTime + t); g.gain.exponentialRampToValueAtTime(.001, c.currentTime + t + .28);
        o.start(c.currentTime + t); o.stop(c.currentTime + t + .3); }); } catch (e) {}
  }
  function show(r) {
    const el = document.createElement('a');
    el.href = '/admin/reviews?id=' + r.id;
    el.style.cssText = 'display:block;text-decoration:none;color:#fff;background:' + (r.urgent ? '#9b1c1c' : '#c62828') + ';border-radius:12px;padding:10px 14px;box-shadow:0 8px 24px rgba(0,0,0,.25);font-size:14px;line-height:1.5';
    el.innerHTML = `<b>${r.urgent ? '⚠ 紧急差评' : '新差评'}</b> · ${escH(r.platform)}${r.stars ? ' · ' + r.stars + '星' : ''}<br>${escH(r.text.slice(0, 60))}<br><span style="opacity:.85;font-size:12px">点这里去回复 →</span>`;
    box.prepend(el);
    setTimeout(() => el.remove(), 60000);
    tone();
    if ('Notification' in window && Notification.permission === 'granted') {
      try { new Notification((r.urgent ? '紧急差评：' : '新差评：') + r.platform, {body: r.text.slice(0, 80), tag: 'rv' + r.id}); } catch (e) {}
    }
    window.dispatchEvent(new CustomEvent('review-alert', {detail: r}));
  }
  document.addEventListener('click', () => { if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission(); }, {once: true});
  function open() {
    const es = new EventSource('/api/admin/reviews-stream');
    es.onmessage = ev => { try { const m = JSON.parse(ev.data); if (m.kind === 'review_alert') show(m.review); else window.dispatchEvent(new CustomEvent('review-replied', {detail: m})); } catch (e) {} };
    es.onerror = () => { es.close(); setTimeout(open, 3000); };
  }
  open();
})();
