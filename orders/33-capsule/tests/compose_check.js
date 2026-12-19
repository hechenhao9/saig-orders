// node tests/compose_check.js < conversations.json  -> composer results + self-checks as JSON (used by pytest and evaluate.py)
const C = require("../frontend/composer.js");
let raw = "";
process.stdin.on("data", (d) => (raw += d));
process.stdin.on("end", () => {
  const convs = JSON.parse(raw);
  const out = convs.map((c) => {
    const t0 = process.hrtime.bigint();
    const r = C.compose(c.answers || {}, c.follow || {}, { date: "2026-12-18" });
    const ms = Number(process.hrtime.bigint() - t0) / 1e6;
    const sections = r.sections.map((s) => {
      const segs = r.segs.filter((x) => x.sec === s.key);
      const back = segs.filter((x) => x.src === "user" || x.src === "adj").map((x) => (x.src === "adj" ? x.orig : x.t)).join("");
      const cleaned = s.core.map((x) => (x.src === "adj" ? x.orig : x.t)).join("");
      return { key: s.key, original: s.original, cleaned, from_letter: back, removed: s.removed,
        glue: segs.filter((x) => x.src === "glue").map((x) => x.t), adj: segs.filter((x) => x.src === "adj").map((x) => [x.orig, x.t]) };
    });
    return { id: c.id, letter: r.header + "\n" + r.body + "\n" + r.sign, body: r.body, stats: r.stats, removed_filler_chars: r.removedFillers,
      sections, glue_lexicon: C.GLUE, ad_safe: C.adSafe(r.segs.filter((x) => x.src === "glue").map((x) => x.t).join("")), compose_ms: ms };
  });
  console.log(JSON.stringify(out));
});
