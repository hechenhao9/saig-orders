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
 * 产物在 video-out/<题>/：demo.webm（有 ffmpeg 时还有 demo.mp4）、demo.srt、narration.json。
 */
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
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
function overlay() {
  if (window.top !== window) {
    // 内嵌的子页面没有自己的字幕和鼠标，只把鼠标位置报给最外层页面
    const report = (kind) => (e) => {
      const at = window.frameElement.getBoundingClientRect();
      window.top.__cursor?.(kind, e.clientX + at.left, e.clientY + at.top);
    };
    for (const kind of ["mousemove", "mousedown", "mouseup"]) document.addEventListener(kind, report(kind), true);
    return;
  }
  const ready = () => {
    const caption = document.createElement("div");
    caption.id = "__caption";
    caption.style.cssText =
      "position:fixed;left:50%;bottom:28px;transform:translateX(-50%);max-width:86vw;padding:10px 18px;" +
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
      if (kind === "mousemove") Object.assign(cursor.style, { left: `${x}px`, top: `${y}px` });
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
function helpers(page) {
  return {
    async click(locator) {
      await locator.scrollIntoViewIfNeeded();
      const box = await locator.boundingBox();
      if (box) await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 24 });
      await page.waitForTimeout(250);
      await locator.click();
    },
    async type(locator, text) {
      await this.click(locator);
      await locator.press("ControlOrMeta+a"); // 输入框里原来有字就选中，打字时直接盖掉
      await locator.pressSequentially(text, { delay: 55 });
    },
    pause: (ms) => page.waitForTimeout(ms),
  };
}

async function main() {
  const args = process.argv.slice(2);
  const key = args.find((a) => !a.startsWith("--"));
  if (!key) throw new Error("用法：node scripts/video/record.mjs <题号> [--base 网址] [--mobile]");
  const order = findOrder(key);
  const baseAt = args.indexOf("--base");
  const base = baseAt >= 0 ? args[baseAt + 1] : `http://127.0.0.1:${order.port}/`;
  const size = args.includes("--mobile") ? { width: 390, height: 844 } : { width: 1280, height: 720 };

  const { default: script } = await import(pathToFileURL(join(order.dir, "video.mjs")).href);
  const out = join(ROOT, "video-out", order.slug);
  const raw = join(out, "raw");
  rmSync(out, { recursive: true, force: true });
  mkdirSync(raw, { recursive: true });

  const browser = await chromium.launch();
  const context = await browser.newContext({
    viewport: size,
    deviceScaleFactor: 1,
    isMobile: args.includes("--mobile"),
    hasTouch: false,
    locale: "zh-CN",
    colorScheme: script.colorScheme ?? "light",
    recordVideo: { dir: raw, size },
  });
  await context.addInitScript(overlay);
  const page = await context.newPage();
  const started = Date.now();
  const ui = helpers(page);
  const cues = [];

  const say = async (text) => {
    const start = Date.now() - started;
    await page.evaluate((t) => window.__setCaption(t), text);
    await page.waitForTimeout(holdMs(text));
    cues.push({ start, end: Date.now() - started, text });
  };

  let failure = null;
  try {
    await page.goto(base);
    for (const [index, step] of script.steps.entries()) {
      const where = `第 ${index + 1} 步`;
      if (step.before) await page.evaluate((t) => window.__setCaption(t), step.before);
      if (step.do) await step.do(page, ui);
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
      const pageText = [ownText, ...embeddedText].join("\n");
      const missing = missingNumbers(text, pageText, step.allow);
      if (missing.length) {
        throw new Error(`${where}的旁白“${text}”里有页面上找不到的数字：${missing.join("、")}。不出片。`);
      }
      console.log(`✓ ${where}  ${text}`);
      await say(text);
    }
    await page.evaluate(() => window.__setCaption(""));
    await page.waitForTimeout(800);
  } catch (err) {
    failure = err;
  }
  const webm = join(out, "demo.webm");
  await context.close(); // 关掉才会开始把视频写完
  if (!failure) await page.video().saveAs(webm); // 等视频真的写完再往下走（机器忙的时候会晚几秒）
  await browser.close();

  if (failure) {
    rmSync(out, { recursive: true, force: true }); // 半截视频不留，免得被误用
    throw failure;
  }

  rmSync(raw, { recursive: true });
  writeFileSync(join(out, "demo.srt"), toSrt(cues), "utf8");
  writeFileSync(join(out, "narration.json"), JSON.stringify({ order: order.slug, base, cues }, null, 2), "utf8");
  console.log(`\n已录好：${webm}`);

  if (spawnSync("ffmpeg", ["-version"]).status === 0) {
    const mp4 = join(out, "demo.mp4");
    execFileSync(
      "ffmpeg",
      ["-y", "-loglevel", "error", "-i", webm, "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4],
    );
    console.log(`已转成 mp4：${mp4}`);
  } else {
    console.log("没有找到 ffmpeg，只有 webm。装好 ffmpeg 后重录，或自己转码。");
  }
}

main().catch((err) => {
  console.error(`\n✗ ${err.message}`);
  process.exit(1);
});
