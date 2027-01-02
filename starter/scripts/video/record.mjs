/**
 * 演示视频流水线：按每题的 video.mjs 驱动真实浏览器把主流程点一遍，边点边录。
 *
 *   node scripts/video/record.mjs 07                      # 录本机正在跑的这道题
 *   node scripts/video/record.mjs 07 --base https://域名/07-trace/    # 录线上的
 *   node scripts/video/record.mjs 07 --mobile             # 手机竖屏
 *
 * 先把这道题跑起来（npm run build 之后 uv run python -m saigkit.run 07），配好真实的大模型。
 * 第一次用先装浏览器：npx playwright install chromium
 *
 * 三条规矩：
 * 1. 画面全是真实点击、真实接口、真实大模型，没有摆拍。“评委体验”怎么走，视频就怎么录。
 * 2. 旁白里的每个数字必须原样出现在当时的页面上，对不上就中止、不出片（见 lib.mjs）。
 * 3. 字幕直接显示在画面里；同时另存字幕文件和逐句时间表，之后配音按时间表对齐。
 *
 * video.mjs 可以只写 steps（一段），也可以写 parts 分几段录：每段有自己的窗口大小，比如一段宽屏看全局、
 * 一段手机竖屏看细节，录完缩放到同一块画布上拼成一支。步骤里可以用 ui.terminal(命令, 参数) 在画面里
 * 真的运行一条命令并显示输出（比如让第三方脚本接进来），它的输出也参加数字核对。
 *
 * 产物在 video-out/<题>/：demo.webm（有 ffmpeg 时还有 demo.mp4）、demo.srt、narration.json。
 */
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { chromium } from "playwright";
import { parseOrderToml } from "../../packages/ui/src/order.ts";
import { fill, holdMs, missingNumbers, toSrt } from "./lib.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");

function findOrder(key) {
  const slug = readdirSync(join(ROOT, "orders")).find((name) => name === key || name.startsWith(`${key}-`));
  if (!slug) throw new Error(`没有这道题：${key}`);
  const meta = parseOrderToml(readFileSync(join(ROOT, "orders", slug, "order.toml"), "utf8"));
  return { slug, ...meta, dir: join(ROOT, "orders", slug) };
}

/** 页面里内嵌的子页面（iframe），按出现顺序。 */
function embedded(page) {
  return page.frames().filter((frame) => frame !== page.mainFrame());
}

/** 注入页面的字幕条和鼠标指针（录屏里默认看不到鼠标）。只在录制时存在，不进产品代码。 */
function overlay({ scale, css }) {
  if (window.top !== window) {
    // 内嵌的子页面没有自己的字幕和鼠标，只把鼠标位置报给最外层页面
    const report = (kind) => (e) => {
      const at = window.frameElement.getBoundingClientRect();
      window.top.__cursor?.(kind, e.clientX * scale + at.left, e.clientY * scale + at.top);
    };
    for (const kind of ["mousemove", "mousedown", "mouseup"]) document.addEventListener(kind, report(kind), true);
    return;
  }
  const ready = () => {
    // 整页放大着录：布局还是原来的大小，字按放大后的像素渲染，是清楚的，不是录完再拉大
    if (scale !== 1) document.documentElement.style.zoom = String(scale);
    if (css) document.head.append(Object.assign(document.createElement("style"), { textContent: css }));
    const caption = document.createElement("div");
    caption.id = "__caption";
    caption.style.cssText =
      "position:fixed;left:0;right:0;bottom:28px;margin:0 auto;width:fit-content;max-width:86%;padding:10px 18px;" +
      "border-radius:10px;background:rgba(0,0,0,.78);color:#fff;font:500 20px/1.5 system-ui,'PingFang SC'," +
      "'Microsoft YaHei',sans-serif;text-align:center;z-index:2147483647;pointer-events:none;display:none";
    const cursor = document.createElement("div");
    cursor.style.cssText =
      "position:fixed;left:0;top:0;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;" +
      "background:rgba(255,80,60,.55);border:2px solid #fff;box-shadow:0 0 0 1px rgba(0,0,0,.3);" +
      "z-index:2147483647;pointer-events:none;transition:transform .12s";
    document.body.append(caption, cursor);
    const show = (text) => {
      caption.textContent = text;
      caption.style.display = text ? "block" : "none";
    };
    window.__setCaption = (text) => {
      sessionStorage.setItem("__caption", text);
      // 打开着的对话框盖在所有东西上面，字幕和鼠标要挪进去才看得见
      (document.querySelector("dialog[open]") ?? document.body).append(caption, cursor);
      show(text);
    };
    show(sessionStorage.getItem("__caption") ?? ""); // 刷新页面后字幕还在
    window.__cursor = (kind, x, y) => {
      if (kind === "mousemove") Object.assign(cursor.style, { left: `${x / scale}px`, top: `${y / scale}px` });
      else cursor.style.transform = kind === "mousedown" ? "scale(.6)" : "";
    };
    for (const kind of ["mousemove", "mousedown", "mouseup"]) {
      document.addEventListener(kind, (e) => window.__cursor(kind, e.clientX, e.clientY), true);
    }
  };
  if (document.body) ready();
  else document.addEventListener("DOMContentLoaded", ready);
}

/** 给 video.mjs 用的动作：比直接调 Playwright 多了“看得见的鼠标移动”和“像人一样打字”。 */
function helpers(page, scale = 1) {
  /** 元素中心在整个窗口里的位置。整页放大着录时，内嵌页面里的元素要自己折算（浏览器驱动算出来的位置是偏的）。 */
  const centre = (locator) =>
    locator.evaluate((el, zoom) => {
      const box = el.getBoundingClientRect();
      let x = box.x + box.width / 2;
      let y = box.y + box.height / 2;
      const frame = el.ownerDocument.defaultView.frameElement;
      if (frame) {
        const at = frame.getBoundingClientRect();
        x = (x + frame.clientLeft) * zoom + at.x;
        y = (y + frame.clientTop) * zoom + at.y;
      }
      return { x, y };
    }, scale);
  return {
    async click(locator) {
      await locator.scrollIntoViewIfNeeded();
      await locator.waitFor({ state: "visible" });
      if (scale === 1) {
        const box = await locator.boundingBox();
        if (box) await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 24 });
        await page.waitForTimeout(250);
        await locator.click();
        return;
      }
      for (let tries = 0; tries < 100 && !(await locator.isEnabled()); tries++) await page.waitForTimeout(100);
      // 贴着窗口边的元素可能被固定在顶部的页眉盖住，挪到窗口中间再点
      await locator.evaluate((el) => {
        const box = el.getBoundingClientRect();
        if (box.top < 90 || box.bottom > window.innerHeight - 90) el.scrollIntoView({ block: "center" });
      });
      await page.waitForTimeout(150); // 等滚动和排版停稳
      const at = await centre(locator);
      await page.mouse.move(at.x, at.y, { steps: 24 });
      await page.waitForTimeout(250);
      const now = await centre(locator); // 鼠标移过去的这一会儿页面可能又动了，按此刻的位置点
      await page.mouse.click(now.x, now.y);
    },
    async type(locator, text) {
      await this.click(locator);
      await locator.press("ControlOrMeta+a"); // 输入框里原来有字就选中，打字时直接盖掉
      await locator.pressSequentially(text, { delay: 55 });
    },
    pause: (ms) => page.waitForTimeout(ms),
  };
}

/** 在画面里开一个“终端”面板，真的运行一条命令，把它的输出一行行显示出来。命令结束后返回全部输出。 */
async function terminal(page, command, args, options = {}) {
  await page.evaluate(
    (title) => {
      const panel = document.createElement("div");
      panel.id = "__terminal";
      panel.style.cssText =
        "position:fixed;inset:6% 8% 17%;padding:18px 22px;border-radius:12px;background:#0f1419;color:#d8dee9;" +
        "font:15px/1.6 ui-monospace,'SFMono-Regular',Menlo,Consolas,'Noto Sans Mono CJK SC',monospace;" +
        "box-shadow:0 18px 60px rgba(0,0,0,.45);z-index:2147483646;overflow:hidden;display:flex;flex-direction:column";
      const head = document.createElement("div");
      head.textContent = `$ ${title}`;
      head.style.cssText = "color:#8fbcbb;margin-bottom:10px;white-space:pre-wrap;word-break:break-all";
      const body = document.createElement("pre");
      body.style.cssText = "margin:0;flex:1;overflow:hidden;white-space:pre-wrap;word-break:break-all;font:inherit";
      panel.append(head, body);
      document.body.append(panel);
      window.__terminalWrite = (text) => {
        body.textContent += text;
        body.scrollTop = body.scrollHeight;
      };
    },
    options.title ?? [command, ...args].join(" "),
  );
  let output = "";
  let queue = Promise.resolve();
  const child = spawn(command, args, { cwd: options.cwd ?? ROOT, env: { ...process.env, ...options.env } });
  const write = (chunk) => {
    const text = chunk.toString("utf8");
    output += text;
    queue = queue.then(() => page.evaluate((t) => window.__terminalWrite(t), text)).catch(() => undefined);
  };
  child.stdout.on("data", write);
  child.stderr.on("data", write);
  const code = await new Promise((done) => child.on("close", done));
  await queue;
  if (code !== 0 && !options.allowFailure) throw new Error(`录制中运行的命令失败了（退出码 ${code}）：${output.slice(-400)}`);
  return output;
}

/** 录一段。每段有自己的浏览器窗口大小（比如一段宽屏、一段手机竖屏）。返回这一段的视频和逐句时间。 */
async function recordPart(browser, part, index, { base: site, raw, colorScheme }) {
  // scale 大于 1 时窗口按倍数开大、整页同倍放大：布局不变，录下来的字是清楚的
  const scale = part.scale ?? 1;
  const base = part.viewport ?? { width: 1280, height: 720 };
  const even = (n) => Math.round((n * scale) / 2) * 2;
  const size = { width: even(base.width), height: even(base.height) };
  const context = await browser.newContext({
    viewport: size,
    deviceScaleFactor: 1,
    isMobile: Boolean(part.mobile),
    hasTouch: false,
    locale: "zh-CN",
    colorScheme: part.colorScheme ?? colorScheme ?? "light",
    recordVideo: { dir: raw, size },
  });
  await context.addInitScript(overlay, { scale, css: part.css ?? "" });
  const page = await context.newPage();
  const started = Date.now();
  const ui = { ...helpers(page, scale), terminal: (command, args, options) => terminal(page, command, args, options), context, browser };
  const cues = [];

  // 字幕换一条，上一条就在这一刻结束：字幕文件里的时间和画面上看到的一致（命令运行期间挂着的那条也算）
  let showing = null;
  const caption = async (text) => {
    const now = Date.now() - started;
    if (showing) cues.push({ start: showing.start, end: now, text: showing.text });
    showing = text ? { start: now, text } : null;
    await page.evaluate((t) => window.__setCaption(t), text);
  };
  const say = async (text) => {
    await caption(text);
    await page.waitForTimeout(holdMs(text));
  };

  let failure = null;
  try {
    await page.goto(site);
    for (const [at, step] of part.steps.entries()) {
      const where = `第 ${index + 1} 段第 ${at + 1} 步`;
      if (step.before) await caption(step.before);
      const produced = step.do ? await step.do(page, ui) : undefined;
      if (!step.say) continue;
      const values = {};
      for (const [name, selector] of Object.entries(step.read ?? {})) {
        // 写成 [第几个内嵌页面, 选择器] 就到那个内嵌页面里读（比如多台手机同屏的页面）
        const [scope, css] = Array.isArray(selector) ? [embedded(page)[selector[0]], selector[1]] : [page, selector];
        values[name] = await scope.locator(css).first().innerText({ timeout: 10_000 });
      }
      const text = fill(step.say, values);
      // 核对时把字幕条自己排除在外，否则旁白永远“出现在页面上”
      const ownText = await page.evaluate(() => {
        const caption = document.getElementById("__caption");
        const shown = caption.textContent;
        caption.textContent = "";
        const all = document.body.innerText;
        caption.textContent = shown;
        return all;
      });
      const embeddedText = await Promise.all(embedded(page).map((frame) => frame.locator("body").innerText()));
      // 这一步里运行过命令的话，命令的输出也算“画面上的内容”（它就显示在终端面板里）
      const pageText = [ownText, ...embeddedText, typeof produced === "string" ? produced : ""].join("\n");
      const missing = missingNumbers(text, pageText, step.allow);
      if (missing.length) {
        throw new Error(`${where}的旁白“${text}”里有页面上找不到的数字：${missing.join("、")}。不出片。`);
      }
      console.log(`✓ ${where}  ${text}`);
      await say(text);
      if (step.after) await step.after(page, ui);
    }
    await caption("");
    await page.waitForTimeout(800);
  } catch (err) {
    failure = err;
  }
  const webm = join(raw, `part-${index + 1}.webm`);
  await context.close(); // 关掉才会开始把视频写完
  if (failure) throw failure;
  await page.video().saveAs(webm); // 等视频真的写完再往下走（机器忙的时候会晚几秒）
  return { webm, cues, size };
}

const ffmpeg = (...args) => execFileSync("ffmpeg", ["-y", "-loglevel", "error", ...args]);

function seconds(file) {
  const out = execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file]);
  return Number(out.toString().trim());
}

async function main() {
  const args = process.argv.slice(2);
  const key = args.find((a) => !a.startsWith("--"));
  if (!key) throw new Error("用法：node scripts/video/record.mjs <题号> [--base 网址] [--mobile]");
  const order = findOrder(key);
  const baseAt = args.indexOf("--base");
  const base = baseAt >= 0 ? args[baseAt + 1] : `http://127.0.0.1:${order.port}/`;
  const mobile = args.includes("--mobile");

  const { default: script } = await import(pathToFileURL(join(order.dir, "video.mjs")).href);
  // 一支视频可以分几段录，每段窗口大小不同（video.mjs 里写 parts）；只写 steps 的就是一段
  const parts = script.parts ?? [{ steps: script.steps, mobile, viewport: mobile ? { width: 390, height: 844 } : script.viewport }];
  const out = join(ROOT, "video-out", order.slug);
  const raw = join(out, "raw");
  rmSync(out, { recursive: true, force: true });
  mkdirSync(raw, { recursive: true });
  const hasFfmpeg = spawnSync("ffmpeg", ["-version"]).status === 0;
  if (parts.length > 1 && !hasFfmpeg) throw new Error("这支视频分了几段录，要用 ffmpeg 拼起来。先装 ffmpeg。");

  const browser = await chromium.launch();
  const recorded = [];
  try {
    for (const [index, part] of parts.entries()) {
      recorded.push(await recordPart(browser, part, index, { base, raw, colorScheme: script.colorScheme }));
    }
  } catch (err) {
    await browser.close();
    rmSync(out, { recursive: true, force: true }); // 半截视频不留，免得被误用
    throw err;
  }
  await browser.close();

  const webm = join(out, "demo.webm");
  const mp4 = join(out, "demo.mp4");
  let cues = recorded[0].cues;
  if (recorded.length === 1) {
    renameSync(recorded[0].webm, webm);
    if (hasFfmpeg) ffmpeg("-i", webm, "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4);
  } else {
    // 各段缩放到同一块画布上（比画布窄的居中、两边留深色），再首尾相接；字幕时间按前面各段的实际长度往后推
    const canvas = script.canvas ?? recorded[0].size;
    const pieces = [];
    let offset = 0;
    cues = [];
    for (const [index, part] of recorded.entries()) {
      const piece = join(raw, `piece-${index + 1}.mp4`);
      const fit =
        `scale=${canvas.width}:${canvas.height}:force_original_aspect_ratio=decrease,` +
        `pad=${canvas.width}:${canvas.height}:(ow-iw)/2:(oh-ih)/2:color=0x14171c,setsar=1,fps=25`;
      ffmpeg("-i", part.webm, "-vf", fit, "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", piece);
      pieces.push(piece);
      cues.push(...part.cues.map((cue) => ({ ...cue, start: cue.start + offset, end: cue.end + offset })));
      offset += Math.round(seconds(piece) * 1000);
    }
    const list = join(raw, "pieces.txt");
    writeFileSync(list, pieces.map((piece) => `file '${piece}'`).join("\n"), "utf8");
    ffmpeg("-f", "concat", "-safe", "0", "-i", list, "-c", "copy", "-movflags", "+faststart", mp4);
  }
  rmSync(raw, { recursive: true });
  writeFileSync(join(out, "demo.srt"), toSrt(cues), "utf8");
  writeFileSync(join(out, "narration.json"), JSON.stringify({ order: order.slug, base, cues }, null, 2), "utf8");
  console.log(`\n已录好：${recorded.length === 1 ? webm : mp4}`);
  if (recorded.length === 1) console.log(hasFfmpeg ? `已转成 mp4：${mp4}` : "没有找到 ffmpeg，只有 webm。装好 ffmpeg 后重录，或自己转码。");
}

main().catch((err) => {
  console.error(`\n✗ ${err.message}`);
  process.exit(1);
});
