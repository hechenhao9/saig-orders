/** 录制脚本里不碰浏览器的部分：旁白填空、数字核对、停留时长、字幕文件。单独放出来方便测试。 */

/** 把旁白里的 {名字} 换成从页面上读到的值；有没读到的就报错，不带着空洞出片。 */
export function fill(say, values = {}) {
  return say.replace(/\{(\w+)\}/g, (_, key) => {
    if (!(key in values)) throw new Error(`旁白里的 {${key}} 没有对应的 read`);
    return String(values[key]).trim();
  });
}

/** 文字里出现的所有数字（含小数），按出现顺序。 */
export function numbersIn(text) {
  return text.match(/\d+(?:\.\d+)?/g) ?? [];
}

/**
 * 旁白里说了、但此刻页面上找不到的数字。
 * 规则很死：旁白里的每个数字都必须原样出现在当前页面上，否则不出片。
 * 2026 年的教训是视频里念的数字和评委自己点出来的对不上；与其事后核对，不如录的时候就卡住。
 * 确实不来自页面的数字（比如“第 2 步”）写进这一步的 allow 里。
 */
export function missingNumbers(say, pageText, allow = []) {
  const onPage = new Set(numbersIn(pageText));
  const allowed = new Set(allow.map(String));
  return numbersIn(say).filter((n) => !onPage.has(n) && !allowed.has(n));
}

/** 一句旁白在画面上停多久：按每秒 4.5 个字的语速算，最少 2.5 秒，配音时念得完。 */
export function holdMs(text) {
  return Math.max(2500, Math.round((text.length / 4.5) * 1000));
}

function stamp(ms) {
  const pad = (n, width = 2) => String(n).padStart(width, "0");
  const s = Math.floor(ms / 1000);
  return `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)},${pad(ms % 1000, 3)}`;
}

/** 字幕文件（SRT）。cues: [{ start, end, text }]，时间是毫秒。 */
export function toSrt(cues) {
  return cues.map((cue, i) => `${i + 1}\n${stamp(cue.start)} --> ${stamp(cue.end)}\n${cue.text}\n`).join("\n");
}
