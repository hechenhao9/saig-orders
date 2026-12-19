/* First-open guide shared by all order pages: SAIGGuide('key', [{sel:'#id', text:'...'}, ...]).
   Shown once per browser (localStorage); the "?" button in the corner shows it again. */
(function () {
  const css = `.sg-mask{position:fixed;inset:0;z-index:999;pointer-events:none}
  .sg-hole{position:fixed;border-radius:10px;box-shadow:0 0 0 9999px #0009;border:3px solid #facc15;transition:all .25s;pointer-events:none}
  .sg-box{position:fixed;z-index:1000;background:#fff;color:#111827;border-radius:12px;padding:14px 16px;width:320px;box-shadow:0 10px 30px #0005;font:14px/1.6 "Microsoft YaHei","PingFang SC",sans-serif}
  .sg-box b{display:block;margin-bottom:4px}.sg-box .r{display:flex;gap:8px;justify-content:flex-end;margin-top:10px}
  .sg-box button{border:1px solid #d1d5db;background:#fff;border-radius:7px;padding:5px 12px;cursor:pointer}
  .sg-box button.p{background:#2563eb;color:#fff;border-color:#2563eb}
  .sg-help{position:fixed;left:14px;bottom:14px;z-index:998;width:34px;height:34px;border-radius:50%;border:0;background:#111827;color:#fff;font-size:17px;cursor:pointer;box-shadow:0 2px 8px #0004}`;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  window.SAIGGuide = function (key, steps) {
    const k = 'saig_guide_' + key;
    const help = document.createElement('button'); help.className = 'sg-help'; help.textContent = '?'; help.title = '操作引导';
    document.body.appendChild(help);
    let i = 0, hole, box;
    function close() { hole && hole.remove(); box && box.remove(); localStorage.setItem(k, '1'); }
    function show() {
      close(); const s = steps[i], el = s.sel && document.querySelector(s.sel);
      hole = document.createElement('div'); hole.className = 'sg-hole'; box = document.createElement('div'); box.className = 'sg-box';
      let r = el ? el.getBoundingClientRect() : {left: innerWidth / 2 - 1, top: innerHeight / 2 - 1, width: 2, height: 2};
      if (el && (r.bottom > innerHeight || r.top < 0)) { el.scrollIntoView({block: 'center'}); r = el.getBoundingClientRect(); }
      Object.assign(hole.style, {left: r.left - 6 + 'px', top: r.top - 6 + 'px', width: r.width + 12 + 'px', height: r.height + 12 + 'px'});
      box.innerHTML = `<b>${i + 1} / ${steps.length}　${s.title || ''}</b>${s.text}<div class="r"><button data-a="x" title="也可以按 Esc">跳过引导</button>${i ? '<button data-a="b">上一步</button>' : ''}<button class="p" data-a="n">${i < steps.length - 1 ? '下一步' : '开始使用'}</button></div>`;
      document.body.append(hole, box);
      const bw = 320, bh = box.offsetHeight;
      let x = r.left + r.width + 16, y = r.top;
      if (x + bw > innerWidth - 10) x = Math.max(10, r.left - bw - 16);
      if (x < 10 || (r.width > innerWidth * 0.6)) { x = Math.min(Math.max(10, r.left), innerWidth - bw - 10); y = r.bottom + 14; }
      if (y + bh > innerHeight - 10) y = Math.max(10, r.top - bh - 14);
      Object.assign(box.style, {left: x + 'px', top: y + 'px'});
      box.onclick = (e) => { const a = e.target.dataset.a; if (a === 'x') close(); if (a === 'b') { i--; show(); } if (a === 'n') { if (++i >= steps.length) close(); else show(); } };
    }
    help.onclick = () => { i = 0; show(); };
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && box && box.isConnected) close(); });
    if (!localStorage.getItem(k)) setTimeout(show, 600);
  };
})();
