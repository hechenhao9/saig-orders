/* Model warm-up notice and progress helpers shared by the public-safety pages.
   - On load: polls /api/warm and shows a bar "模型预热中…" until the server reports ready.
   - SAIGBusy(el, label): live "label… 已 N 秒" text while a long request runs; returns stop().
   - SAIGChunks(items, size, send, onPart): posts a long batch in small parts so rows appear as they finish. */
(function () {
  const bar = document.createElement('div');
  bar.style.cssText = 'position:fixed;left:50%;top:58px;transform:translateX(-50%);z-index:900;background:#1d4ed8;color:#fff;padding:7px 16px;border-radius:999px;font:13px/1.4 "Microsoft YaHei","PingFang SC",sans-serif;box-shadow:0 4px 14px #0004;display:none';
  async function poll() {
    try {
      const w = await (await fetch('/api/warm')).json();
      if (w.ready) { bar.remove(); window.SAIGWarm = w; return; }
      bar.textContent = `模型预热中，已 ${Math.round(w.elapsed)} 秒（只在启动时一次，完成后每张图不到 1 秒）`;
      bar.style.display = 'block';
    } catch (e) { bar.remove(); return; }
    setTimeout(poll, 1000);
  }
  addEventListener('DOMContentLoaded', () => { document.body.appendChild(bar); poll(); });
  window.SAIGBusy = function (el, label) {
    const t0 = Date.now();
    const draw = () => { el.textContent = `${label}… 已 ${Math.round((Date.now() - t0) / 1000)} 秒`; };
    draw();
    const h = setInterval(draw, 500);
    return () => clearInterval(h);
  };
  window.SAIGChunks = async function (items, size, send, onPart) {
    const all = {rows: [], s: 0};
    for (let i = 0; i < items.length; i += size) {
      const r = await send(items.slice(i, i + size));
      all.rows.push(...r.rows);
      all.s = Math.round((all.s + (r.s || 0)) * 10) / 10;
      onPart(all, Math.min(i + size, items.length), items.length);
    }
    return all;
  };
})();
