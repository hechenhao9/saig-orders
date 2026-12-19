/* Mark印 卡面（CR80 85.6×54 mm，856×540 单位）：正面插画 + 标题 + 开启日；背面二维码 + 轻触说明。
 * 品牌字样只用普通文字，不模仿任何真实标志。 */
(function (root) {
  "use strict";
  const FONT = "'PingFang SC','Microsoft YaHei','Noto Sans CJK SC','WenQuanYi Zen Hei',sans-serif";
  const u8b64 = (s) => btoa(unescape(encodeURIComponent(s)));
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (d) => d.replace(/-/g, ".");

  function front(cover, openDate) {
    const art = root.Cover.svg(cover, { w: 856, h: 540, uid: "front" });
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 856 540" width="856" height="540" font-family="${FONT}">
<defs><clipPath id="cf"><rect width="856" height="540" rx="36"/></clipPath><linearGradient id="fo" x1="0" y1="0" x2="0" y2="1"><stop offset=".45" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".55"/></linearGradient></defs>
<g clip-path="url(#cf)"><image href="data:image/svg+xml;base64,${u8b64(art)}" width="856" height="540" preserveAspectRatio="xMidYMid slice"/>
<rect width="856" height="540" fill="url(#fo)"/>
<rect x="40" y="36" width="54" height="54" rx="14" fill="#fff" opacity=".92"/><text x="67" y="74" font-size="32" text-anchor="middle" fill="#b4472a" font-weight="700">印</text>
<text x="108" y="72" font-size="26" fill="#fff" font-weight="600">Mark印 · 时间胶囊</text>
<text x="44" y="430" font-size="50" fill="#fff" font-weight="700">写给十年后的自己</text>
<text x="46" y="482" font-size="25" fill="#fff" opacity=".92">开启日 ${esc(fmt(openDate))} · 本人口令开启</text></g>
<rect x="1" y="1" width="854" height="538" rx="36" fill="none" stroke="#000" stroke-opacity=".12"/></svg>`;
  }

  function back(qrSvg, url, openDate, id) {
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 856 540" width="856" height="540" font-family="${FONT}">
<rect width="856" height="540" rx="36" fill="#fbf6ec"/><rect x="1" y="1" width="854" height="538" rx="36" fill="none" stroke="#000" stroke-opacity=".12"/>
<rect x="44" y="70" width="400" height="400" rx="22" fill="#fff" stroke="#e8dcc6"/>
<image href="data:image/svg+xml;base64,${u8b64(qrSvg)}" x="64" y="90" width="360" height="360"/>
<g fill="none" stroke="#b4472a" stroke-width="7" stroke-linecap="round"><path d="M500 118 a26 26 0 0 1 0 40"/><path d="M516 104 a46 46 0 0 1 0 68"/><path d="M532 90 a66 66 0 0 1 0 96"/></g>
<circle cx="490" cy="138" r="8" fill="#b4472a"/>
<text x="480" y="240" font-size="38" fill="#2b2a33" font-weight="700">手机轻触或扫码</text>
<text x="480" y="290" font-size="25" fill="#5b5663">打开你的时间胶囊</text>
<text x="480" y="350" font-size="25" fill="#5b5663">开启日 ${esc(fmt(openDate))}</text>
<text x="480" y="392" font-size="25" fill="#5b5663">取信需本人口令</text>
<text x="480" y="456" font-size="20" fill="#8a8494">编号 ${esc(id)} · Mark印</text></svg>`;
  }

  async function toPng(svgText, scale) {
    scale = scale || 2;
    const img = new Image();
    img.src = "data:image/svg+xml;base64," + u8b64(svgText);
    await img.decode();
    const c = document.createElement("canvas");
    c.width = 856 * scale; c.height = 540 * scale;
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    return new Promise((res) => c.toBlob(res, "image/png"));
  }
  function download(blob, name) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  async function writeNfc(url) {
    if (!("NDEFReader" in window)) {
      return { ok: false, msg: window.isSecureContext ? "这台设备/浏览器不支持网页写卡（需安卓 Chrome）。请用下方「手机不支持一键写卡？」的办法。" : "网页写卡需要 https 网址和安卓 Chrome。当前是 http 局域网地址，请用 NFC Tools 等写卡 App 写入上面的网址。" };
    }
    try {
      const w = new NDEFReader();
      await w.write({ records: [{ recordType: "url", data: url }] });
      return { ok: true, msg: "写好了！用手机碰一下卡试试。" };
    } catch (e) {
      return { ok: false, msg: "没写进去：" + (e && e.message ? e.message : e) + "。请把卡贴紧手机背面再试。" };
    }
  }
  root.CardArt = { front, back, toPng, download, writeNfc, u8b64, esc };
})(self);
