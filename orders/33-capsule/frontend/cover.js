/* 程序生成插画（本机绘制 SVG，不调用任何在线模型）。
 * 场景：江滩天际线（汉口风格剪影，钟楼 + 江 + 桥）/ 海边 / 山野；季节配色 + 昼/黄昏/夜。
 * 画面右下角始终带“程序生成插画”标识。 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.Cover = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const PAL = {
    spring: { day: ["#ffd6e0", "#fff3e6", "#9ad0a8", "#f49ab0"], dusk: ["#f7a8b8", "#ffe0c2", "#7fb58f", "#e07a95"], night: ["#2b2f5e", "#6b5b95", "#3e6b55", "#f2b5c8"] },
    summer: { day: ["#8fd3f4", "#e6f7ff", "#3aa6a0", "#ffd166"], dusk: ["#ff9a76", "#ffe3b3", "#2f8f8a", "#ffb347"], night: ["#14213d", "#2a4d7a", "#1f6f6b", "#ffe8a3"] },
    autumn: { day: ["#ffcf8b", "#fff1dc", "#c8743a", "#e9a03b"], dusk: ["#f08a5d", "#ffd3a5", "#9b4d2b", "#f6c667"], night: ["#2d1e3e", "#6a3f5c", "#5b3a29", "#f6c667"] },
    winter: { day: ["#bcd4ee", "#f4f8ff", "#7b93b5", "#ffffff"], dusk: ["#a3a8d8", "#f3d9e6", "#5f6f9a", "#ffe2ec"], night: ["#0f1b3d", "#33407a", "#2c3a63", "#e8eeff"] },
  };
  const SEASON_CN = { spring: "春", summer: "夏", autumn: "秋", winter: "冬" };
  const MOOD_CN = { day: "晴日", dusk: "黄昏", night: "星夜" };
  const SCENE_CN = { jiang: "江滩天际线", sea: "海边", hill: "山野" };

  function rng(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function hash(s) { let h = 2166136261; for (const ch of s || "") { h ^= ch.codePointAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }

  function pick(text, month) {
    const t = text || "";
    let scene = "jiang";
    if (/海|沙滩|岛|潮|渔/.test(t)) scene = "sea";
    else if (/山|爬山|森林|草原|露营|徒步|田野|星星/.test(t) && !/江|汉口|武汉|长江|江滩|过早|热干面/.test(t)) scene = "hill";
    let season = month == null ? "winter" : ["winter", "winter", "spring", "spring", "spring", "summer", "summer", "summer", "autumn", "autumn", "autumn", "winter"][month];
    if (/雪|过年|春节|围巾|冬/.test(t)) season = "winter";
    else if (/樱|花开|毕业|开学|春天/.test(t)) season = "spring";
    else if (/夏天|游泳|西瓜|高考|蝉|暑假/.test(t)) season = "summer";
    else if (/秋天|桂花|丰收|中秋|落叶/.test(t)) season = "autumn";
    let mood = "day";
    if (/星|夜|月亮|梦|凌晨/.test(t)) mood = "night";
    else if (/累|难|熬|辛苦|想念|放弃|哭/.test(t)) mood = "dusk";
    return { scene, season, mood, seed: hash(t) % 100000 };
  }

  function describe(c) { return `${SEASON_CN[c.season]}·${MOOD_CN[c.mood]}·${SCENE_CN[c.scene]}`; }

  function svg(c, opt) {
    opt = opt || {};
    const W = opt.w || 800, H = opt.h || 500;
    const p = (PAL[c.season] || PAL.winter)[c.mood] || PAL.winter.day;
    const r = rng(c.seed || 1);
    const night = c.mood === "night";
    const id = ["cv", c.scene, c.season, c.mood, c.seed || 1, W, opt.uid || ""].join("_");
    const hz = H * 0.62; // horizon
    let s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" preserveAspectRatio="xMidYMid slice" role="img" aria-label="程序生成插画：${describe(c)}">`;
    s += `<defs><linearGradient id="${id}s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${p[0]}"/><stop offset="1" stop-color="${p[1]}"/></linearGradient>`;
    s += `<linearGradient id="${id}w" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${p[2]}" stop-opacity=".85"/><stop offset="1" stop-color="${p[2]}"/></linearGradient>`;
    s += `<radialGradient id="${id}g"><stop offset="0" stop-color="${p[3]}" stop-opacity=".9"/><stop offset="1" stop-color="${p[3]}" stop-opacity="0"/></radialGradient></defs>`;
    s += `<rect width="${W}" height="${H}" fill="url(#${id}s)"/>`;
    // stars / sun / moon
    if (night) for (let i = 0; i < 70; i++) s += `<circle cx="${(r() * W).toFixed(1)}" cy="${(r() * hz * 0.8).toFixed(1)}" r="${(r() * 1.6 + 0.4).toFixed(2)}" fill="#fff" opacity="${(0.4 + r() * 0.6).toFixed(2)}"/>`;
    const sx = W * (0.2 + r() * 0.6), sy = hz * (night ? 0.28 : c.mood === "dusk" ? 0.72 : 0.38);
    s += `<circle cx="${sx}" cy="${sy}" r="${H * 0.22}" fill="url(#${id}g)"/>`;
    s += night ? `<circle cx="${sx}" cy="${sy}" r="${H * 0.055}" fill="#fdf6d8"/><circle cx="${sx + H * 0.022}" cy="${sy - H * 0.012}" r="${H * 0.05}" fill="${p[0]}"/>`
      : `<circle cx="${sx}" cy="${sy}" r="${H * 0.065}" fill="${p[3]}" opacity=".95"/>`;
    // clouds
    for (let i = 0; i < 4; i++) {
      const cx = r() * W, cy = hz * (0.15 + r() * 0.45), cw = 60 + r() * 90;
      s += `<g fill="#fff" opacity="${night ? 0.08 : 0.55}"><ellipse cx="${cx}" cy="${cy}" rx="${cw}" ry="${cw * 0.22}"/><ellipse cx="${cx + cw * 0.3}" cy="${cy - cw * 0.12}" rx="${cw * 0.45}" ry="${cw * 0.22}"/></g>`;
    }
    const ink = night ? "#0d1329" : c.mood === "dusk" ? "#4a2f45" : "#3c4a66";
    if (c.scene === "jiang") {
      // far skyline
      let x = 0, far = "";
      while (x < W) { const bw = 18 + r() * 38, bh = 30 + r() * 110; far += `<rect x="${x.toFixed(1)}" y="${(hz - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}"/>`; x += bw + r() * 6; }
      s += `<g fill="${ink}" opacity=".35">${far}</g>`;
      // near row of old-town buildings + a clock tower (generic silhouette)
      let near = ""; x = 0;
      const tx = W * (0.55 + r() * 0.2);
      while (x < W) {
        const bw = 30 + r() * 50, bh = 25 + r() * 55;
        if (Math.abs(x - tx) > 70) near += `<rect x="${x.toFixed(1)}" y="${(hz - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}"/>`;
        x += bw;
      }
      const th = H * 0.36;
      near += `<rect x="${tx - 34}" y="${hz - 70}" width="68" height="70"/><rect x="${tx - 18}" y="${hz - th}" width="36" height="${th}"/>` +
        `<rect x="${tx - 22}" y="${hz - th - 8}" width="44" height="12"/><path d="M${tx - 14} ${hz - th - 8} L${tx} ${hz - th - 48} L${tx + 14} ${hz - th - 8}Z"/>`;
      s += `<g fill="${ink}" opacity=".85">${near}</g>`;
      s += `<circle cx="${tx}" cy="${hz - th + 26}" r="10" fill="${p[1]}" opacity=".9"/><path d="M${tx} ${hz - th + 26} v-7 M${tx} ${hz - th + 26} h5" stroke="${ink}" stroke-width="2"/>`;
      if (night) for (let i = 0; i < 40; i++) s += `<rect x="${(r() * W).toFixed(1)}" y="${(hz - r() * 90).toFixed(1)}" width="3" height="4" fill="#ffe29a" opacity=".8"/>`;
      // river
      s += `<rect y="${hz}" width="${W}" height="${H - hz}" fill="url(#${id}w)"/>`;
      for (let i = 0; i < 26; i++) { const wy = hz + 6 + r() * (H - hz - 10), wx = r() * W; s += `<rect x="${wx.toFixed(1)}" y="${wy.toFixed(1)}" width="${(20 + r() * 60).toFixed(1)}" height="2" rx="1" fill="#fff" opacity="${(0.15 + r() * 0.3).toFixed(2)}"/>`; }
      // bridge: deck + piers + truss
      const by = hz + (H - hz) * 0.35;
      let br = `<rect x="0" y="${by}" width="${W * 0.5}" height="7"/>`;
      for (let i = 0; i < 6; i++) { const px = i * W * 0.09 + 10; br += `<rect x="${px}" y="${by}" width="9" height="${H - by}"/>`; }
      for (let i = 0; i < 12; i++) { const px = i * W * 0.04; br += `<path d="M${px} ${by} l${W * 0.02} -18 l${W * 0.02} 18" fill="none" stroke="${ink}" stroke-width="2"/>`; }
      s += `<g fill="${ink}" opacity=".7">${br}</g>`;
      // small ferry
      const fx = W * (0.62 + r() * 0.25), fy = hz + (H - hz) * 0.62;
      s += `<path d="M${fx - 40} ${fy} h80 l-12 14 h-56z" fill="${ink}" opacity=".8"/><rect x="${fx - 20}" y="${fy - 14}" width="34" height="14" fill="${ink}" opacity=".8"/>`;
    } else if (c.scene === "sea") {
      s += `<rect y="${hz}" width="${W}" height="${H - hz}" fill="url(#${id}w)"/>`;
      for (let k = 0; k < 4; k++) {
        const y0 = hz + 12 + k * 22; let d = `M0 ${y0}`;
        for (let x = 0; x <= W; x += 40) d += ` q20 ${-6 - r() * 4} 40 0`;
        s += `<path d="${d}" fill="none" stroke="#fff" stroke-width="2" opacity="${0.5 - k * 0.1}"/>`;
      }
      s += `<path d="M0 ${H} L0 ${H * 0.86} Q${W * 0.3} ${H * 0.8} ${W * 0.55} ${H * 0.9} T${W} ${H * 0.88} L${W} ${H}Z" fill="${p[3]}" opacity=".85"/>`;
      const lx = W * 0.82;
      s += `<path d="M${lx - 14} ${hz + 10} L${lx - 8} ${hz - 110} h16 L${lx + 14} ${hz + 10}Z" fill="#fff"/><rect x="${lx - 9}" y="${hz - 80}" width="18" height="12" fill="#d94f4f"/><rect x="${lx - 9}" y="${hz - 40}" width="18" height="12" fill="#d94f4f"/><rect x="${lx - 11}" y="${hz - 124}" width="22" height="14" fill="${ink}"/>`;
      for (let i = 0; i < 5; i++) { const bx = r() * W * 0.6 + 40, by2 = hz * (0.3 + r() * 0.4); s += `<path d="M${bx} ${by2} q8 -8 16 0 q8 -8 16 0" fill="none" stroke="${ink}" stroke-width="2"/>`; }
    } else {
      for (let k = 0; k < 3; k++) {
        let d = `M0 ${H}`; const base = hz - 40 + k * 45;
        for (let x = 0; x <= W; x += 50) d += ` L${x} ${(base - r() * (90 - k * 25)).toFixed(1)}`;
        d += ` L${W} ${H}Z`;
        s += `<path d="${d}" fill="${k === 2 ? p[2] : ink}" opacity="${[0.3, 0.55, 0.95][k]}"/>`;
      }
      for (let i = 0; i < 14; i++) { const x = r() * W, y = H - 20 - r() * 60, h = 28 + r() * 30; s += `<path d="M${x} ${y - h} l12 ${h} h-24z" fill="${ink}" opacity=".85"/>`; }
      s += `<path d="M${W * 0.5} ${H} Q${W * 0.45} ${H * 0.86} ${W * 0.56} ${H * 0.78}" stroke="${p[1]}" stroke-width="10" fill="none" opacity=".6"/>`;
    }
    if (c.season === "winter") for (let i = 0; i < 50; i++) s += `<circle cx="${(r() * W).toFixed(1)}" cy="${(r() * H).toFixed(1)}" r="${(1 + r() * 2.2).toFixed(1)}" fill="#fff" opacity=".8"/>`;
    if (c.season === "spring") for (let i = 0; i < 26; i++) s += `<ellipse cx="${(r() * W).toFixed(1)}" cy="${(r() * H).toFixed(1)}" rx="4" ry="2.4" fill="#ffc0d0" transform="rotate(${(r() * 180).toFixed(0)} 0 0)" opacity=".85"/>`;
    if (c.season === "autumn") for (let i = 0; i < 18; i++) s += `<ellipse cx="${(r() * W).toFixed(1)}" cy="${(r() * H).toFixed(1)}" rx="5" ry="3" fill="#e9893b" opacity=".8"/>`;
    if (opt.label !== false) {
      const fs = Math.round(H * 0.032);
      const ly = opt.labelTop ? fs * 0.6 : H - fs * 2.1, lx = opt.labelTop ? W * 0.06 : W - fs * 7.4;
      s += `<g font-family="'PingFang SC','Microsoft YaHei','Noto Sans CJK SC','WenQuanYi Zen Hei',sans-serif" font-size="${fs}"><rect x="${lx}" y="${ly}" width="${fs * 6.9}" height="${fs * 1.6}" rx="${fs * 0.8}" fill="#000" opacity=".45"/><text x="${lx + fs * 3.45}" y="${ly + fs * 1.18}" fill="#fff" text-anchor="middle">程序生成插画</text></g>`;
    }
    return s + "</svg>";
  }

  return { pick, svg, describe, SCENES: Object.keys(SCENE_CN), SEASONS: Object.keys(SEASON_CN), MOODS: Object.keys(MOOD_CN), SCENE_CN, SEASON_CN, MOOD_CN };
});
