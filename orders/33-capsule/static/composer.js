/* 成文引擎（确定性，离线）：信的正文只用用户自己的话拼起来，
 * 只允许加三类东西：①称呼与连接词（固定词表 GLUE）②“我→你”人称调整（只在“问未来的你/希望你”两段）③标点。
 * 每个字都带来源标记，用来做“原话对照”高亮和“原话保留率”计算。浏览器和 Node（测试/评测）共用这一份代码。 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.Composer = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const QUESTIONS = [
    { key: "now", label: "此刻", ask: "先聊聊现在吧：这阵子你在忙什么？心里在意的是什么？",
      chips: ["在上学", "在上班", "在带孩子", "在换方向", "在照顾家人"],
      ph: "比如：在读研二，在意家里人的身体", follow: "能多说一句吗？比如：为什么在意它？" },
    { key: "proud", label: "难忘的事", ask: "这阵子有没有一件让你骄傲、或者忘不掉的事？",
      chips: ["考过了一场试", "学会了一样新本事", "陪家人出了趟远门", "熬过了一段难的日子"],
      ph: "比如：一个人带团队做完了项目", follow: "那一刻你在想什么？说一句就好。" },
    { key: "ask", label: "想问你", ask: "如果能问十年后的自己一个问题，你想问什么？",
      chips: ["你过得开心吗", "还在做喜欢的事吗", "身边的人都好吗"],
      ph: "比如：你还在画画吗", follow: "为什么想问这个？" },
    { key: "keep", label: "愿你保留", ask: "希望十年后的你，还保留着什么？",
      chips: ["好奇心", "早睡早起的习惯", "对朋友的真心", "说走就走的勇气"],
      ph: "比如：别丢了对什么都好奇的那股劲", follow: "为什么是它？" },
    { key: "thanks", label: "想感谢", ask: "还有，想对谁说声谢谢？",
      chips: ["爸妈", "一直陪着我的朋友", "现在的自己"],
      ph: "比如：谢谢我妈，每天给我留灯", follow: "想谢谢 TA 什么呢？" },
  ];
  const KEYS = QUESTIONS.map((q) => q.key);

  // every glue string the engine may ever add — tests assert nothing outside this list appears
  const GLUE = ["现在的我，", "我", "还记得吗？", "我想问问你：", "我想问问：", "你", "希望那时的你，",
    "希望你", "希望那时的你，还保留着", "愿你还有", "谢谢"];
  const HEADER = "十年后的我：";
  const BANNED = /最(?!近|后|初)|第一|顶级|100%|绝对|首选|唯一|极致|万能|国家级/;

  const FILL = /((?<=^|[，。！？；,.!?;、\s]))((?:嗯+|呃+|额+|唔+|啊+|哎+|那个|就是说|然后呢|然后|怎么说呢|其实吧|你知道吧|反正吧)[，,、\s…\.]+)/g;
  const LEAD_FILL = /^(嗯+|呃+|额+|唔+)/;
  const isContent = (ch) => /[\p{L}\p{N}]/u.test(ch);
  const countContent = (s) => { let n = 0; for (const ch of s) if (isContent(ch)) n++; return n; };

  function clean(original) {
    const s = (original || "").replace(/\r/g, "");
    const ranges = [];
    let m;
    FILL.lastIndex = 0;
    while ((m = FILL.exec(s))) {
      const st = m.index + m[1].length;
      ranges.push([st, st + m[2].length]);
      FILL.lastIndex = st + m[2].length;
    }
    const lm = s.match(LEAD_FILL);
    if (lm && !ranges.some((r) => r[0] === 0)) ranges.push([0, lm[0].length]);
    ranges.sort((a, b) => a[0] - b[0]);
    const orig = [];
    let pos = 0, kept = "";
    for (const [a, b] of ranges) {
      if (a < pos) continue;
      if (a > pos) { orig.push({ t: s.slice(pos, a), kind: "kept" }); kept += s.slice(pos, a); }
      orig.push({ t: s.slice(a, b), kind: "removed" });
      pos = b;
    }
    if (pos < s.length) { orig.push({ t: s.slice(pos), kind: "kept" }); kept += s.slice(pos); }
    let cleaned = kept.replace(/\s*\n+\s*/g, "，").replace(/[ \t\u3000]+/g, " ").trim();
    const bang = /[!！]\s*$/.test(cleaned);
    cleaned = cleaned.replace(/^[，。！？；,.!?;、…~～\s]+/, "").replace(/[，。！？；,.!?;、…~～\s]+$/, "");
    const removed = orig.filter((o) => o.kind === "removed").map((o) => o.t);
    return { cleaned, orig, removed, bang };
  }

  // indices of 我 that refer to the future self and become 你 (only in ask / keep sections)
  function personIdx(key, t) {
    const idx = new Set();
    let m;
    const fut = /(十年后|未来|那时候|那时|以后|将来|到时候)的我(?!们)/g;
    while ((m = fut.exec(t))) idx.add(m.index + m[0].length - 1);
    if (key === "ask") {
      if (/^我(?=还|是不是|有没有|会不会|能不能|过得|现在|已经|结婚|成家|成为|变成|在|会|能|是|有|当|住|做|身体|开心|快乐|幸福|后悔|实现|找到)/.test(t)) idx.add(0);
      const r = /(问问?|想知道)(十年后的)?我(?!们)/g;
      while ((m = r.exec(t))) idx.add(m.index + m[0].length - 1);
    } else if (key === "keep") {
      const r = /(希望|愿|祝)我(?!们)/g;
      while ((m = r.exec(t))) idx.add(m.index + m[0].length - 1);
      if (/^我(?=还|能|会|依然|仍|一直|永远|继续|保持|别|不要|要)/.test(t)) idx.add(0);
    }
    return idx;
  }
  function textToSegs(t, idx) {
    const segs = [];
    let buf = "";
    [...t].forEach((ch, i) => {
      if (idx.has(i)) { if (buf) segs.push({ t: buf, src: "user" }); buf = ""; segs.push({ t: "你", src: "adj", orig: "我" }); }
      else buf += ch;
    });
    if (buf) segs.push({ t: buf, src: "user" });
    return segs;
  }

  const VERB = /^(在|正|刚|每|还|已|要|准|开|天天|一直|忙|带|读|考|学|做|当|跑|写|画|照顾|陪|找|上|换|练|拿|去|搬|种|养|生|买|结|辞|升|毕)/;
  const QSTART = /^(还|是不是|有没有|会不会|能不能|过得|现在|已经|结婚|成家|在|会|能|是|有|当|住|做|身体|开心|快乐|幸福|后悔|实现|找到|变成|成为)/;
  const KEEPVERB = /^(还|能|会|保持|保留|继续|一直|依然|仍|永远|有|爱|喜欢|敢|守住|留着|相信|坚持|记着)/;

  function tiersFor(key, t) {
    const uniq = (arr) => arr.filter((x, i) => arr.indexOf(x) === i);
    if (key === "now") return /^我/.test(t) ? [""] : uniq(["现在的我，", VERB.test(t) ? "我" : "", ""]);
    if (key === "proud") {
      const base = /^我/.test(t) || !VERB.test(t) ? "" : "我";
      return uniq(["还记得吗？" + base, base, ""]);
    }
    if (key === "ask") {
      if (/^(我?想问|问问|我想知道)/.test(t)) return [""];
      if (/你/.test(t)) return ["我想问问：", ""];
      return uniq(["我想问问你：", QSTART.test(t) ? "你" : ""]);
    }
    if (key === "keep") {
      if (/^(希望|愿|祝|别|不要|要|一定|记得|请|千万)/.test(t) || /你/.test(t)) return [""];
      if (KEEPVERB.test(t)) return ["希望那时的你，", "希望你"];
      return ["希望那时的你，还保留着", "愿你还有"];
    }
    if (key === "thanks") return /谢|感恩/.test(t) ? [""] : ["谢谢"];
    return [""];
  }
  function endPunct(key, t, bang) {
    if (bang) return "！";
    if (key === "ask") return "？";
    if (/(吗|冇|呢|么|没|不|啥|什么|怎么样|如何|多少|几岁|哪儿|哪里|对吧)$/.test(t)) return "？";
    return "。";
  }

  function buildSection(q, main, extra) {
    const SKIP = /^(没啥|没什么|没有|没|无|不知道|不清楚|跳过|算了|暂时没有|还没想好|想不出来|pass)$/i;
    const a = clean(main), b = clean(extra || "");
    if (SKIP.test(a.cleaned)) a.cleaned = "";
    if (SKIP.test(b.cleaned)) b.cleaned = "";
    if (!countContent(a.cleaned) && !countContent(b.cleaned)) return null;
    let text = a.cleaned;
    let bang = a.bang;
    if (countContent(b.cleaned)) {
      const sep = q.key === "ask" ? (/[?？]$/.test(text) || !text ? "" : "？") : "，";
      text = text ? text + sep + b.cleaned : b.cleaned;
      bang = b.bang;
    }
    const idx = personIdx(q.key, text);
    const tvis = [...text].map((ch, i) => (idx.has(i) ? "你" : ch)).join("");
    return {
      key: q.key, label: q.label, ask: q.ask, original: [main || "", extra || ""].filter(Boolean).join(" / "),
      orig: a.orig.concat(b.orig.length ? [{ t: " / ", kind: "sep" }] : [], b.orig),
      removed: a.removed.concat(b.removed),
      core: textToSegs(text, idx), tiers: tiersFor(q.key, tvis), end: endPunct(q.key, tvis, bang), tier: 0,
    };
  }
  function sectionSegs(sec) {
    const pre = sec.tiers[sec.tier];
    const segs = [];
    if (pre) segs.push({ t: pre, src: "glue" });
    sec.core.forEach((s) => segs.push(Object.assign({}, s)));
    segs.push({ t: sec.end, src: "punct" });
    return segs;
  }
  function stats(segs) {
    let user = 0, glue = 0, adj = 0, other = 0;
    for (const s of segs) {
      const n = countContent(s.t);
      if (s.src === "user" || s.src === "edit") user += n;
      else if (s.src === "glue") glue += n;
      else if (s.src === "adj") adj += n;
      else if (s.src !== "punct" && s.src !== "br") other += n;
    }
    const total = user + glue + adj + other;
    return { userChars: user, glueChars: glue, adjChars: adj, otherChars: other, totalChars: total,
      retention: total ? user / total : 0 };
  }
  const PARAS = [["now", "proud"], ["ask"], ["keep", "thanks"]];
  function assemble(sections) {
    const segs = [];
    PARAS.forEach((keys) => {
      const ss = sections.filter((s) => keys.includes(s.key));
      if (!ss.length) return;
      if (segs.length) segs.push({ t: "\n", src: "br" });
      ss.forEach((s) => sectionSegs(s).forEach((x) => segs.push(Object.assign({ sec: s.key }, x))));
    });
    return segs;
  }

  function dateCN(d) { return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`; }

  /** answers: {now:"", proud:"", ...}; follow: {now:"" ...} (optional follow-up replies). */
  function compose(answers, follow, opts) {
    opts = opts || {};
    const target = opts.target == null ? 0.85 : opts.target;
    const sections = [];
    QUESTIONS.forEach((q) => {
      const s = buildSection(q, (answers || {})[q.key], (follow || {})[q.key]);
      if (s) sections.push(s);
    });
    // start with the warmest wording, then drop optional glue where it weighs most until ≥ target
    let segs = assemble(sections), st = stats(segs);
    while (st.retention < target) {
      let best = null, gain = 0;
      sections.forEach((s) => {
        if (s.tier >= s.tiers.length - 1) return;
        const g = countContent(s.tiers[s.tier]) - countContent(s.tiers[s.tier + 1]);
        if (g > gain) { gain = g; best = s; }
      });
      if (!best) break;
      best.tier++;
      segs = assemble(sections); st = stats(segs);
    }
    const now = opts.date ? new Date(opts.date) : new Date();
    return {
      header: HEADER, sign: `—— ${dateCN(now)}，现在的我`, sections, segs,
      body: segs.map((s) => s.t).join(""), stats: st,
      removedFillers: sections.reduce((n, s) => n + s.removed.reduce((k, r) => k + countContent(r), 0), 0),
    };
  }

  /** User (or optional LLM) edited the body: keep source tags of surviving chars, tag new chars as newSrc. */
  function rediff(baseSegs, newText, newSrc) {
    const a = [], tags = [];
    baseSegs.forEach((s) => [...s.t].forEach((ch) => { a.push(ch); tags.push(s); }));
    const b = [...newText];
    const n = a.length, m = b.length;
    const W = m + 1, dp = new Uint32Array((n + 1) * (m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
      dp[i * W + j] = a[i] === b[j] ? dp[(i + 1) * W + j + 1] + 1 : Math.max(dp[(i + 1) * W + j], dp[i * W + j + 1]);
    const out = [];
    let i = 0, j = 0;
    const push = (ch, src, extra) => {
      if (ch === "\n") { out.push({ t: "\n", src: "br" }); return; }
      const last = out[out.length - 1];
      const s = !isContent(ch) && src !== "adj" ? "punct" : src;
      if (last && last.src === s && s !== "adj" && (last.sec || null) === ((extra && extra.sec) || null)) last.t += ch;
      else out.push(Object.assign({ t: ch, src: s }, extra || {}));
    };
    while (j < m) {
      if (i < n && a[i] === b[j]) { const tg = tags[i]; push(b[j], tg.src, tg.src === "adj" ? { orig: tg.orig, sec: tg.sec } : { sec: tg.sec }); i++; j++; }
      else if (i < n && dp[(i + 1) * W + j] >= dp[i * W + j + 1]) i++;
      else { push(b[j], newSrc || "edit"); j++; }
    }
    return out;
  }

  function adSafe(s) { return !BANNED.test(s); }

  return { QUESTIONS, KEYS, GLUE, HEADER, BANNED, compose, rediff, stats, clean, countContent, adSafe, dateCN };
});
