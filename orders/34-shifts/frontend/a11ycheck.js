// Small in-page accessibility checker (no external library). Used by the 帮助 panel and by tools/shot34.py.
'use strict';
const A11yCheck = (() => {
  const rendered = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const hiddenFromAT = el => !!el.closest('[hidden],[aria-hidden="true"]') || (el.closest('dialog') && !el.closest('dialog').open);
  function textOf(el) {
    let t = '';
    el.childNodes.forEach(n => {
      if (n.nodeType === 3) t += n.textContent;
      else if (n.nodeType === 1 && !n.matches('[aria-hidden="true"]')) t += n.tagName === 'IMG' ? (n.getAttribute('alt') || '') : textOf(n);
    });
    return t.replace(/\s+/g, ' ').trim();
  }
  function name(el) {
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = lb.split(/\s+/).map(id => { const x = document.getElementById(id); return x ? textOf(x) : ''; }).join(' ').trim(); if (t) return t; }
    const al = (el.getAttribute('aria-label') || '').trim(); if (al) return al;
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) {
      if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l && textOf(l)) return textOf(l); }
      const wrap = el.closest('label'); if (wrap && textOf(wrap)) return textOf(wrap);
      if (el.type === 'submit' || el.type === 'button') return el.value || '';
      return (el.getAttribute('title') || '').trim();
    }
    return textOf(el) || (el.getAttribute('title') || '').trim();
  }
  function rgb(s) { const m = s.match(/[\d.]+/g); return m ? m.map(Number) : [0, 0, 0, 0]; }
  function lum([r, g, b]) { const f = c => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); }
  function bgOf(el) {
    for (let e = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.backgroundImage && cs.backgroundImage !== 'none') return null;
      const c = rgb(cs.backgroundColor);
      if ((c[3] ?? 1) > 0.95) return c;
    }
    return [255, 255, 255, 1];
  }
  function run(root = document) {
    const rules = [];
    const issues = [];
    let checked = 0;
    function rule(nm, els, test) {
      let bad = 0;
      els.forEach(el => { checked++; const m = test(el); if (m) { bad++; issues.push(`${nm}：${m}`); } });
      rules.push({name: nm, count: els.length, issues: bad});
    }
    rule('页面语言 lang', [document.documentElement], el => (el.lang ? '' : '<html> 缺少 lang'));
    rule('页面标题', [document.documentElement], () => (document.title.trim() ? '' : '缺少 <title>'));
    rule('主要区域 main', [document.documentElement], () => (document.querySelectorAll('main').length === 1 ? '' : 'main 数量不是 1'));
    rule('页眉与导航地标', [document.documentElement], () => (document.querySelector('header') && document.querySelector('nav') ? '' : '缺少 header 或 nav'));
    rule('跳到主要内容链接', [document.documentElement], () => {
      const a = document.querySelector('a.skip-link'); if (!a) return '缺少跳转链接';
      return document.querySelector(a.getAttribute('href')) ? '' : '跳转目标不存在';
    });
    const ctrls = $$all(root, 'button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=checkbox], [role=tab]').filter(e => !hiddenFromAT(e));
    rule('按钮和链接都有可读名称', ctrls.filter(e => !/^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName)), el => (name(el) ? '' : `<${el.tagName.toLowerCase()}${el.id ? ' #' + el.id : ''}> 没有名称`));
    rule('输入框都有标签', ctrls.filter(e => /^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName)), el => (name(el) ? '' : `<${el.tagName.toLowerCase()}${el.id ? ' #' + el.id : ''}> 没有标签`));
    rule('图片有替代文字', $$all(root, 'img, svg[role=img]'), el => (el.tagName === 'IMG' ? (el.hasAttribute('alt') ? '' : '图片缺少 alt') : (name(el) ? '' : 'svg 缺少名称')));
    const hs = $$all(root, 'h1,h2,h3,h4,h5,h6').filter(e => !hiddenFromAT(e));
    let prev = 0;
    rule('标题层级不跳级', hs, el => { const l = +el.tagName[1]; const bad = prev && l > prev + 1; const m = bad ? `“${textOf(el).slice(0, 12)}” 从 h${prev} 跳到 h${l}` : ''; prev = l; return m; });
    rule('页面有 h1', [document.documentElement], () => (hs.some(h => h.tagName === 'H1') ? '' : '没有 h1'));
    const tables = $$all(root, 'table').filter(e => !hiddenFromAT(e));
    rule('表格有标题 caption', tables, el => (el.querySelector('caption') || el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') ? '' : '表格缺少 caption'));
    rule('表头 th 标明 scope', $$all(root, 'th').filter(e => !hiddenFromAT(e)), el => (el.getAttribute('scope') ? '' : `表头“${textOf(el).slice(0, 10)}”缺少 scope`));
    const ids = {};
    $$all(document, '[id]').forEach(e => { ids[e.id] = (ids[e.id] || 0) + 1; });
    rule('id 不重复', Object.keys(ids).map(k => ({k, n: ids[k]})), x => (x.n > 1 ? `id “${x.k}” 重复 ${x.n} 次` : ''));
    rule('不使用正数 tabindex', $$all(root, '[tabindex]'), el => (+el.getAttribute('tabindex') > 0 ? 'tabindex > 0' : ''));
    rule('有屏幕阅读器播报区 aria-live', [document.documentElement], () => (document.querySelector('[aria-live]') ? '' : '缺少 aria-live 区域'));
    const textEls = $$all(root, 'body *').filter(el => {
      if (!rendered(el) || hiddenFromAT(el) || el.closest('.sr-only')) return false;
      return [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    });
    rule('文字对比度 ≥ 4.5:1（大字 ≥ 3:1）', textEls, el => {
      const cs = getComputedStyle(el);
      if (el.matches(':disabled') || el.closest(':disabled')) return '';
      const bg = bgOf(el); if (!bg) return '';
      let fg = rgb(cs.color); const a = fg[3] ?? 1;
      fg = [0, 1, 2].map(i => fg[i] * a + bg[i] * (1 - a));
      const L1 = lum(fg), L2 = lum(bg);
      const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
      const px = parseFloat(cs.fontSize), bold = +cs.fontWeight >= 700;
      const need = (px >= 24 || (bold && px >= 18.66)) ? 3 : 4.5;
      return ratio + 1e-6 >= need ? '' : `“${textOf(el).slice(0, 14)}” 对比度 ${ratio.toFixed(2)}`;
    });
    return {checked, rules, issues, ok: issues.length === 0, at: new Date().toISOString()};
  }
  function $$all(root, sel) { return [...root.querySelectorAll(sel)]; }
  return {run, name};
})();
