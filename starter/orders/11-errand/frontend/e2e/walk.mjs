// 照一个真实同学的路线把手机页走一遍，沿途截图并记下控制台报错。只用来自查，不是自动测试。
//   node orders/11-errand/frontend/e2e/walk.mjs http://127.0.0.1:8111 /tmp/walk
// 走的是：认领、抄恢复码、说题目里那句原话、亲手勾选确认、等人接、确认约定、捎话、确认收货、验回执、
// 打开开发者视图看原始消息、半夜发单没人接后加价重发、用恢复码在“另一台设备”上接回身份。
import { mkdirSync } from "node:fs";
import { chromium } from "playwright";

const [base = "http://127.0.0.1:8111", out = "/tmp/walk"] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
const page = await context.newPage();
const problems = [];
page.on("console", (m) => m.type() === "error" && !/status of 4\d\d/.test(m.text()) && problems.push(`console: ${m.text()}`));
page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
let n = 0;
const shot = async (name) => page.screenshot({ path: `${out}/${String(++n).padStart(2, "0")}-${name}.png`, fullPage: true });
const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const step = async (name, run) => {
  try {
    await run();
    console.log(`ok   ${name}`);
  } catch (err) {
    problems.push(`${name}: ${String(err.message).split("\n")[0]}`);
    console.log(`FAIL ${name}`);
    await shot(`fail-${name}`);
  }
};
const ask = (kind) => page.locator(`[data-ask="${kind}"]`).first();
const agree = async (kind, button) => {
  const card = ask(kind);
  await card.waitFor({ timeout: 120000 });
  for (const box of await card.locator(".consent input[type=checkbox]").all()) await box.check();
  await card.getByRole("button", { name: button }).click();
  await card.waitFor({ state: "detached", timeout: 30000 });
};

await step("入口页在手机上先看到选同学", async () => {
  await page.goto(`${base}/#/`);
  await page.waitForSelector(".people a");
  const top = await page.evaluate(() => document.querySelector("#pick").getBoundingClientRect().top);
  if (top > 200) throw new Error(`“选一位同学”离顶部 ${Math.round(top)} 像素`);
  await shot("home");
});

let code = "";
await step("认领，拿到恢复码", async () => {
  await page.goto(`${base}/#/me/s05`);
  await page.getByRole("button", { name: /我来当/ }).click();
  await page.waitForSelector(".composer");
  await page.waitForFunction(() => /本机钥匙 \w{8}|平台见证/.test(document.body.innerText));
  code = /[A-Z0-9]{4}-[A-Z0-9]{4}/.exec(await page.locator(".recovery").innerText())?.[0] ?? "";
  if (!code) throw new Error("没看到恢复码");
  await shot("claimed");
  await page.getByRole("button", { name: /抄好了/ }).click();
  if (await page.locator(".tour").isVisible()) throw new Error("演示模式默认应该是收起的");
  if (await page.getByText("errand.offer").count()) throw new Error("默认不该看到协议字样");
});

await step("拨到饭点，说题目里的原话", async () => {
  await page.request.post(`${base}/api/clock`, { data: { time: "11:40" }, headers: { Authorization: `Bearer ${await page.evaluate(() => localStorage.getItem("tuntun-session:s05"))}` } });
  await page.locator("#say").fill("谁能帮我带份饭");
  await page.getByRole("button", { name: "交给豚豚" }).click();
  await ask("confirm_card").waitFor({ timeout: 60000 });
  const text = await ask("confirm_card").innerText();
  if (!/豚豚补的/.test(text)) throw new Error("补的项没有标出来");
  if (!/还剩 \d+:\d\d/.test(text)) throw new Error("没有倒计时");
  await shot("card");
  console.log("     任务卡上的提醒：", (await ask("confirm_card").locator(".notes").innerText().catch(() => "")).replace(/\n+/g, " | "));
});

await step("亲手勾选后确认任务卡，等人接，确认约定", async () => {
  const button = ask("confirm_card").getByRole("button", { name: "确认，去找人" });
  if (!(await button.isDisabled())) throw new Error("没勾选就能点确认");
  await agree("confirm_card", "确认，去找人");
  await shot("asking");
  await ask("confirm_terms").waitFor({ timeout: 180000 });
  await shot("terms");
  await agree("confirm_terms", "确认约定");
});

await step("约好之后给对方捎一句话", async () => {
  await page.locator(".say .input").fill("不要辣，谢谢");
  await page.getByRole("button", { name: "捎话" }).click();
  await page.getByText("我主人说：不要辣，谢谢").waitFor({ timeout: 15000 });
  await shot("note");
});

await step("对方送到，确认收货，在手机上验回执", async () => {
  await agree("confirm_delivery", "收到了，放款");
  await page.getByRole("button", { name: "在这台手机上验证" }).first().click();
  await page.waitForSelector(".checks li");
  console.log("     回执：", await page.locator(".receipt [role=status]").first().innerText());
  const bad = await page.locator(".checks li.bad").allInnerTexts();
  if (bad.length) throw new Error(`回执有 ${bad.length} 项没通过：${bad[0]}`);
  await shot("receipt");
});

await step("开发者视图：原始消息展开后不撑宽页面", async () => {
  await page.locator(".dev-toggle input").check();
  await page.getByRole("button", { name: /原始消息/ }).first().click();
  await page.getByText("errand.offer").first().waitFor();
  const px = await overflow();
  await shot("raw");
  if (px > 0) throw new Error(`横向溢出 ${px} 像素`);
  await page.locator(".dev-toggle input").uncheck();
});

await step("半夜发单：先提醒，没人接后说明原因，可以加价重发", async () => {
  const skip = ask("rate");
  if (await skip.count()) await skip.getByRole("button", { name: "跳过" }).click();
  await page.request.post(`${base}/api/clock`, { data: { time: "02:30" }, headers: { Authorization: `Bearer ${await page.evaluate(() => localStorage.getItem("tuntun-session:s05"))}` } });
  await page.reload();
  await page.getByText("多数同学这个钟点不接单").waitFor({ timeout: 15000 });
  await shot("off-hours");
  await page.locator("#say").fill("帮我从二食堂带一份炒饭到宿舍，三点半前，跑腿费 3 分");
  await page.getByRole("button", { name: "交给豚豚" }).click();
  await agree("confirm_card", "确认，去找人");
  const retry = page.getByRole("button", { name: /加到 \d+ 分再问一次/ });
  await retry.waitFor({ timeout: 240000 });
  console.log("     没成的原因：", await page.locator('.errand[data-status="failed"] .notice').first().innerText());
  await shot("nobody");
  await retry.click();
  await ask("confirm_card").waitFor({ timeout: 30000 });
  await shot("retry-card");
  await ask("confirm_card").getByRole("button", { name: "不发了" }).click();
});

await step("各页签", async () => {
  for (const tab of ["我的规矩", "积分流水", "身份和钥匙"]) {
    await page.getByRole("tab", { name: tab }).click();
    await shot(`tab-${tab}`);
    const px = await overflow();
    if (px > 0) throw new Error(`${tab} 横向溢出 ${px} 像素`);
  }
  console.log("     流水：", (await (await page.getByRole("tab", { name: "积分流水" }).click(), page.locator(".ledger").innerText())).replace(/\n+/g, " | ").slice(0, 400));
});

await step("换一台设备：没有恢复码接不了手，有恢复码马上接回，旧设备当场知道", async () => {
  const other = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const second = await other.newPage();
  await second.goto(`${base}/#/me/s05`);
  await second.getByRole("button", { name: /我来当/ }).click();
  await second.locator(".notice[role=alert]").waitFor();
  console.log("     没有恢复码：", await second.locator(".notice[role=alert]").innerText());
  await second.locator(".code-input").fill(code);
  await second.getByRole("button", { name: "用恢复码接回" }).click();
  await second.waitForSelector(".composer");
  await shot("before-lost");
  await page.getByText("凭据失效了").waitFor({ timeout: 20000 });
  await shot("lost");
  await other.close();
});

await step("看板", async () => {
  await page.goto(`${base}/#/board`);
  await page.waitForSelector(".stats");
  await shot("board");
  console.log("     看板：", (await page.locator(".stats").innerText()).replace(/\n+/g, " | "));
});

console.log(problems.length ? `有 ${problems.length} 处问题：\n${problems.join("\n")}` : "全部走通，没有控制台报错");
await browser.close();
process.exit(problems.length ? 1 : 0);
