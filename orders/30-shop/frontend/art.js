// 程序绘制的示意图（不是照片，也不是 AI 生成）：按类目配色 + 按商品名选图形。
(function (root) {
  const THEMES = {  // 背景, 主色, 深色, 浅色, 点缀
    coffee: {bg: '#f6efe6', main: '#8a5a3b', dark: '#3e2a1f', soft: '#ead9c6', acc: '#d9a066'},
    tea: {bg: '#eef6ec', main: '#4f8a5b', dark: '#24412b', soft: '#d3e8d2', acc: '#e9c46a'},
    bakery: {bg: '#fbf1e6', main: '#c27a3a', dark: '#4a2e17', soft: '#f3dcc2', acc: '#e9b872'},
    food: {bg: '#fdf0ea', main: '#c4472d', dark: '#4a1d12', soft: '#f6d5c9', acc: '#f2a541'},
    jewelry: {bg: '#eef2f5', main: '#4c6a7d', dark: '#1e2c36', soft: '#d6e0e7', acc: '#b9c7d2'},
    plant: {bg: '#eef5ea', main: '#4d8a3c', dark: '#20391a', soft: '#d5e8cb', acc: '#c97b4a'},
    craft: {bg: '#eff0f8', main: '#4b55a0', dark: '#1f2350', soft: '#d9dcf1', acc: '#e0a33a'},
    other: {bg: '#f7efe9', main: '#a65a3a', dark: '#3b2016', soft: '#ecd6c9', acc: '#d9a066'},
  };
  const theme = cat => THEMES[cat] || THEMES.other;

  // 每个图形都画在 0..100 的画布里
  const SHAPES = {
    cup: t => `<path d="M28 38h40v22a20 20 0 0 1-20 20h0a20 20 0 0 1-20-20z" fill="${t.main}"/>
      <path d="M68 44h6a9 9 0 0 1 0 18h-7" fill="none" stroke="${t.main}" stroke-width="5"/>
      <rect x="24" y="80" width="48" height="5" rx="2.5" fill="${t.dark}"/>
      <path d="M40 18c-4 6 4 9 0 15M50 14c-4 7 4 11 0 18M60 18c-4 6 4 9 0 15" stroke="${t.acc}" stroke-width="3.5" fill="none" stroke-linecap="round"/>
      <rect x="28" y="44" width="40" height="6" fill="${t.soft}" opacity=".55"/>`,
    bowl: t => `<path d="M16 48h68a34 30 0 0 1-68 0z" fill="${t.main}"/>
      <rect x="36" y="78" width="28" height="6" rx="3" fill="${t.dark}"/>
      <path d="M24 46c8-10 18-12 26-6s18 4 26-4" stroke="${t.acc}" stroke-width="5" fill="none" stroke-linecap="round"/>
      <path d="M62 14l-14 30M72 16l-16 28" stroke="${t.dark}" stroke-width="3.5" stroke-linecap="round"/>`,
    ball: t => `<ellipse cx="50" cy="80" rx="34" ry="6" fill="${t.soft}"/>
      <circle cx="34" cy="62" r="15" fill="${t.main}"/><circle cx="66" cy="62" r="15" fill="${t.main}"/><circle cx="50" cy="42" r="15" fill="${t.acc}"/>
      <g fill="${t.bg}"><circle cx="30" cy="58" r="1.8"/><circle cx="38" cy="64" r="1.8"/><circle cx="62" cy="58" r="1.8"/><circle cx="70" cy="66" r="1.8"/><circle cx="46" cy="38" r="1.8"/><circle cx="54" cy="44" r="1.8"/></g>`,
    cookie: t => `<circle cx="50" cy="52" r="30" fill="${t.acc}"/><circle cx="50" cy="52" r="30" fill="none" stroke="${t.main}" stroke-width="4"/>
      <g fill="${t.dark}"><circle cx="40" cy="42" r="4"/><circle cx="60" cy="46" r="3.5"/><circle cx="46" cy="62" r="4"/><circle cx="64" cy="64" r="3"/><circle cx="34" cy="56" r="2.5"/></g>`,
    plate: t => `<ellipse cx="50" cy="62" rx="38" ry="16" fill="${t.soft}"/><ellipse cx="50" cy="58" rx="38" ry="16" fill="#fff" stroke="${t.main}" stroke-width="3"/>
      <rect x="30" y="44" width="40" height="16" rx="5" fill="${t.acc}"/><rect x="30" y="44" width="40" height="5" rx="2.5" fill="${t.main}"/>
      <path d="M36 54h28" stroke="${t.bg}" stroke-width="2" stroke-dasharray="3 3"/>`,
    ring: t => `<circle cx="50" cy="58" r="24" fill="none" stroke="${t.main}" stroke-width="8"/>
      <circle cx="50" cy="58" r="24" fill="none" stroke="${t.acc}" stroke-width="2" stroke-dasharray="4 6"/>
      <path d="M40 30l10-12 10 12-10 8z" fill="${t.soft}" stroke="${t.dark}" stroke-width="2.5" stroke-linejoin="round"/>`,
    earring: t => `<g fill="none" stroke="${t.main}" stroke-width="4" stroke-linecap="round"><path d="M34 18v14"/><path d="M66 18v14"/></g>
      <circle cx="34" cy="16" r="4" fill="${t.dark}"/><circle cx="66" cy="16" r="4" fill="${t.dark}"/>
      <path d="M34 34l-10 22 10 18 10-18z" fill="${t.soft}" stroke="${t.main}" stroke-width="3" stroke-linejoin="round"/>
      <path d="M66 34l-10 22 10 18 10-18z" fill="${t.soft}" stroke="${t.main}" stroke-width="3" stroke-linejoin="round"/>`,
    chain: t => `<path d="M14 40c10 30 62 30 72 0" fill="none" stroke="${t.main}" stroke-width="3" stroke-dasharray="7 4"/>
      <g fill="none" stroke="${t.main}" stroke-width="4">${[0, 1, 2, 3, 4].map(i => `<ellipse cx="${26 + i * 12}" cy="${60 + (i === 2 ? 4 : i % 2 ? 2 : -2)}" rx="7" ry="5"/>`).join('')}</g>
      <rect x="40" y="70" width="20" height="10" rx="3" fill="${t.acc}" stroke="${t.dark}" stroke-width="2"/>`,
    plant: t => `<path d="M30 62h40l-5 24H35z" fill="${t.acc}"/><rect x="27" y="58" width="46" height="8" rx="3" fill="${t.main}" opacity=".85"/>
      <g fill="${t.main}"><path d="M50 58c-14-6-18-18-14-28 10 4 16 14 14 28z"/><path d="M50 58c14-6 18-18 14-28-10 4-16 14-14 28z"/>
      <path d="M50 58c-4-12 0-26 0-34 4 8 4 22 0 34z" fill="${t.dark}"/><path d="M50 58c-16 2-26-4-28-12 10-2 20 2 28 12z"/><path d="M50 58c16 2 26-4 28-12-10-2-20 2-28 12z"/></g>`,
    cactus: t => `<path d="M30 66h40l-5 20H35z" fill="${t.acc}"/>
      <rect x="42" y="20" width="16" height="48" rx="8" fill="${t.main}"/><path d="M42 48h-8a6 6 0 0 1-6-6v-10" stroke="${t.main}" stroke-width="8" fill="none" stroke-linecap="round"/>
      <path d="M58 40h8a6 6 0 0 0 6-6v-6" stroke="${t.main}" stroke-width="8" fill="none" stroke-linecap="round"/>
      <g stroke="${t.dark}" stroke-width="1.5"><path d="M50 26v4M50 40v4M50 54v4"/></g><circle cx="50" cy="18" r="4" fill="${t.acc}"/>`,
    pot: t => `<path d="M26 40h48l-7 42H33z" fill="${t.acc}"/><rect x="22" y="34" width="56" height="10" rx="3" fill="${t.main}"/>
      <path d="M34 56c6-6 10 6 16 0s10 6 16 0" stroke="${t.bg}" stroke-width="3" fill="none"/><circle cx="50" cy="68" r="4" fill="${t.dark}"/>`,
    bag: t => `<path d="M24 38h52l-4 46H28z" fill="${t.soft}" stroke="${t.main}" stroke-width="3"/>
      <path d="M38 38v-8a12 12 0 0 1 24 0v8" fill="none" stroke="${t.main}" stroke-width="4"/>
      <path d="M34 72V56l8-8 8 8 8-8 8 8v16z" fill="${t.main}"/><rect x="44" y="62" width="6" height="10" fill="${t.acc}"/>`,
    shirt: t => `<path d="M36 18l14 8 14-8 20 12-8 14-8-4v44H32V40l-8 4-8-14z" fill="${t.main}"/>
      <path d="M44 22l6 12 6-12" fill="none" stroke="${t.bg}" stroke-width="3"/><g fill="${t.acc}"><circle cx="50" cy="46" r="2.5"/><circle cx="50" cy="58" r="2.5"/><circle cx="50" cy="70" r="2.5"/></g>`,
    tag: t => `<circle cx="34" cy="30" r="12" fill="none" stroke="${t.dark}" stroke-width="4"/>
      <path d="M40 40l8 8" stroke="${t.dark}" stroke-width="4"/><rect x="44" y="44" width="36" height="36" rx="10" transform="rotate(10 62 62)" fill="${t.main}"/>
      <path d="M52 64l8-10 8 10-8 10z" fill="${t.acc}" transform="rotate(10 62 62)"/>`,
    tool: t => `<rect x="20" y="58" width="60" height="18" rx="5" fill="${t.soft}" stroke="${t.main}" stroke-width="3"/>
      <path d="M30 67h34" stroke="${t.main}" stroke-width="2.5" stroke-dasharray="4 3"/><path d="M66 14l12 12-30 30-14 2 2-14z" fill="${t.main}"/><path d="M62 18l12 12" stroke="${t.acc}" stroke-width="4"/>`,
    box: t => `<path d="M20 36l30-14 30 14v34L50 84 20 70z" fill="${t.soft}" stroke="${t.main}" stroke-width="3" stroke-linejoin="round"/>
      <path d="M20 36l30 14 30-14M50 50v34" stroke="${t.main}" stroke-width="3" fill="none"/><path d="M34 29l30 14" stroke="${t.acc}" stroke-width="5"/>`,
  };

  function icon(kind, cat, label) {
    const t = theme(cat);
    const f = SHAPES[kind] || SHAPES.box;
    return `<svg viewBox="0 0 100 100" role="img" aria-label="${label || '商品示意图'}（程序绘制）" xmlns="http://www.w3.org/2000/svg">
      <circle cx="50" cy="54" r="44" fill="${t.soft}" opacity=".7"/>${f(t)}</svg>`;
  }

  // 店铺头图：黎黄陂路老街区的拱窗立面 + 梧桐叶（程序绘制）
  function banner(cat) {
    const t = theme(cat);
    let arches = '';
    for (let i = 0; i < 9; i++) {
      const x = 8 + i * 48;
      arches += `<path d="M${x} 150v-44a16 16 0 0 1 32 0v44z" fill="${t.dark}" opacity=".9"/>
        <path d="M${x + 16} 92v58M${x} 120h32" stroke="${t.main}" stroke-width="2" opacity=".6"/>`;
    }
    const leaves = [[30, 20, 1], [380, 14, 1.3], [300, 40, .8], [120, 10, .9], [420, 60, .7]].map(([x, y, s]) =>
      `<g transform="translate(${x} ${y}) scale(${s})" opacity=".35"><path d="M0 18L6 4l4 8 6-12 4 12 6-6-2 14 8 2-14 8 2 8-10-6-10 6 2-8-14-8 8-2z" fill="${t.acc}"/></g>`).join('');
    return `<svg viewBox="0 0 440 160" preserveAspectRatio="xMidYMax slice" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
      <rect width="440" height="160" fill="${t.main}"/>
      <rect y="80" width="440" height="80" fill="${t.dark}" opacity=".25"/>
      <path d="M0 86h440" stroke="${t.dark}" stroke-width="4" opacity=".5"/>
      ${arches}${leaves}
      <rect y="150" width="440" height="10" fill="${t.dark}"/></svg>`;
  }

  const UI = {  // 小图标（行内 SVG，不用 emoji）
    pin: '<path d="M12 22s7-7.2 7-12.5A7 7 0 0 0 5 9.5C5 14.8 12 22 12 22z"/><circle cx="12" cy="9.5" r="2.5"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    chat: '<path d="M4 5h16v11H9l-5 4z"/>',
    pay: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M3 10h18"/>',
    truck: '<path d="M3 7h11v9H3zM14 10h4l3 3v3h-7"/><circle cx="7" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>',
    cal: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',
    share: '<circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="18" cy="18" r="2.5"/><path d="M8.3 11l7.4-3.8M8.3 13l7.4 3.8"/>',
    bot: '<rect x="5" y="8" width="14" height="11" rx="3"/><path d="M12 4v4M9 13h.01M15 13h.01"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    gift: '<rect x="4" y="9" width="16" height="11" rx="1"/><path d="M4 13h16M12 9v11M12 9c-3 0-5-1-5-3s3-2 5 3c2-5 5-5 5-3s-2 3-5 3z"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>',
    shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
  };
  const ui = (name, size = 18) => `<svg class="ui-ico" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${UI[name]}</svg>`;

  root.ShopArt = {THEMES, theme, icon, banner, ui};
})(typeof window !== 'undefined' ? window : globalThis);
