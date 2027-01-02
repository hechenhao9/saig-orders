// 照评委的路线把页面走一遍，沿途截图并记下控制台报错。只用来自查，不是自动测试。
//   node orders/11-errand/frontend/e2e/walk.mjs http://127.0.0.1:8111 /tmp/walk
import { chromium } from "playwright";

const [base = "http://127.0.0.1:8111", out = "/tmp/walk"] = process.argv.slice(2);
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
const page = await context.newPage();
const problems = [];
page.on("console", (m) => m.type() === "error" && problems.push(`console: ${m.text()}`));
page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
let n = 0;
const shot = async (name) => page.screenshot({ path: `${out}/${String(++n).padStart(2, "0")}-${name}.png`, fullPage: true });
const wide = async () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

await page.goto(`${base}/#/`);
await page.waitForSelector(".people a");
await shot("home");
await page.goto(`${base}/#/me/s05`);
await page.getByRole("button", { name: /我来当/ }).click();
await page.waitForSelector(".composer");
await page.waitForFunction(() => /本机钥匙 \w{8}|平台见证/.test(document.body.innerText));
await shot("claimed");
await page.getByRole("button", { name: "开始" }).click();
await page.waitForSelector('[data-ask="confirm_card"], .errand', { timeout: 30000 }).catch(() => undefined);
await page.waitForFunction(() => /从头再走一遍/.test(document.body.innerText) || document.querySelector(".tour .failed, .tour [data-state=failed]"), null, { timeout: 180000 }).catch(() => problems.push("tour did not finish in 3 min"));
await shot("tour-done");
console.log("tour text:", (await page.locator(".tour").innerText()).replace(/\n+/g, " | ").slice(0, 600));
const verify = page.getByRole("button", { name: "在这台手机上验证" });
if (await verify.count()) {
  await verify.first().click();
  await page.waitForSelector(".checks li");
  console.log("receipt:", await page.locator(".receipt [role=status]").innerText());
  console.log("failed checks:", await page.locator(".checks li.bad").allInnerTexts());
}
await page.getByRole("button", { name: /原始消息/ }).first().click();
await shot("receipt-raw");
console.log("horizontal overflow px (raw open):", await wide());
for (const tab of ["我的规矩", "积分流水", "身份和钥匙"]) {
  await page.getByRole("tab", { name: tab }).click();
  await shot(`tab-${tab}`);
}
console.log("ledger:", (await page.getByRole("tab", { name: "积分流水" }).click(), await page.locator(".ledger").innerText()).replace(/\n+/g, " | "));
await page.goto(`${base}/#/board`);
await page.waitForSelector(".stats");
await shot("board");
console.log("board stats:", (await page.locator(".stats").innerText()).replace(/\n+/g, " | "));
console.log("problems:", JSON.stringify(problems, null, 1));
await browser.close();
