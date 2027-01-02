// 三机同屏：三位真人（都由这台浏览器扮演）走完一单，含还价、代垫、互评。用来自查，也用来出 README 里的截图。
//   node orders/11-errand/frontend/e2e/desk.mjs http://127.0.0.1:8111 /tmp/walk
//   node orders/11-errand/frontend/e2e/desk.mjs http://127.0.0.1:8111 /tmp/walk orders/11-errand/screenshots   # 顺便出 5 张截图
// 要求服务是刚启动的空数据（同学都还没被认领）。
import { chromium } from "playwright";

const [base = "http://127.0.0.1:8111", out = "/tmp/walk", shots = ""] = process.argv.slice(2);
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: shots ? 2 : 1, locale: "zh-CN" });
const page = await context.newPage();
const problems = [];
page.on("console", (m) => m.type() === "error" && problems.push(`console: ${m.text()}`));
page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
const shot = (name) => page.screenshot({ path: `${out}/desk-${name}.png`, fullPage: true });
/** README 用的截图：整页，或者只截第几台手机。 */
const keep = async (name, device = -1) => {
  if (!shots) return;
  await page.waitForTimeout(600);
  const target = device < 0 ? page : page.locator(".device").nth(device);
  await target.screenshot({ path: `${shots}/${name}.png` });
};

await page.goto(`${base}/#/desk`);
await page.waitForSelector(".device iframe");
const names = await page.locator(".device select").evaluateAll((els) => els.map((el) => el.selectedOptions[0].textContent));
console.log("phones:", names);
const phone = (i) => page.frameLocator(".device iframe").nth(i);
for (const i of [0, 1, 2]) await phone(i).locator(".composer").waitFor({ timeout: 20000 });
if (shots) {
  // 截图里的校园时间拨到饭点（页面会标“演示”）
  await page.goto(`${base}/#/board`);
  await page.getByRole("button", { name: "拨到这个时间" }).click();
  await page.getByText("（演示时间）").waitFor();
  await page.goto(`${base}/#/desk`);
  for (const i of [0, 1, 2]) await phone(i).locator(".composer").waitFor({ timeout: 20000 });
}
await phone(0).getByRole("button", { name: "填个例子" }).click();
await phone(0).getByRole("button", { name: "交给豚豚" }).click();
const card = phone(0).locator('[data-ask="confirm_card"]');
await card.waitFor({ timeout: 30000 });
await shot("1-card");
await keep("2-任务卡逐项可改", 0);
console.log("card fields:", await card.locator("input, select").evaluateAll((els) => els.map((el) => el.value)));
for (const box of await card.getByRole("checkbox").all()) await box.check();
await card.getByRole("button", { name: "确认，去找人" }).click();
console.log("waiting hint:", await phone(0).locator("[data-waiting]").innerText({ timeout: 10000 }));
// 另外两台里谁先收到请求就由谁接，并还价 1 分
let helper = -1;
for (let t = 0; t < 120 && helper < 0; t++) {
  for (const i of [1, 2]) if (await phone(i).locator('[data-ask="accept_offer"]').count()) helper = i;
  if (helper < 0) await page.waitForTimeout(500);
}
console.log("helper phone:", helper, "asked phones:", await Promise.all([1, 2].map((i) => phone(i).locator('[data-ask="accept_offer"]').count())));
if (helper < 0) {
  await shot("no-offer");
  console.log("requester sees:", (await phone(0).locator(".errand").first().innerText()).slice(0, 500));
  console.log(JSON.stringify(problems));
  await browser.close();
  process.exit(1);
}
const offer = phone(helper).locator('[data-ask="accept_offer"]');
console.log("offer facts:", (await offer.locator(".facts").innerText()).replace(/\n+/g, " | "));
await shot("2-offer");
await offer.scrollIntoViewIfNeeded();
await keep("1-三机同屏");
const fee = offer.getByLabel("我想要的跑腿费");
await fee.fill(String(Number(await fee.inputValue()) + 1));
for (const box of await offer.getByRole("checkbox").all()) await box.check();
await offer.getByRole("button", { name: /还价/ }).click();
const terms = phone(0).locator('[data-ask="confirm_terms"]');
await terms.waitFor({ timeout: 30000 });
console.log("terms facts:", (await terms.locator(".facts").innerText()).replace(/\n+/g, " | "));
console.log("terms consent:", (await terms.locator(".consent").innerText()).replace(/\n+/g, " | ").slice(0, 120));
for (const box of await terms.getByRole("checkbox").all()) await box.check();
await terms.getByRole("button", { name: "确认约定" }).click();
const job = phone(helper).locator('.errand[data-status="in_progress"]');
await job.waitFor({ timeout: 30000 });
console.log("helper sees code:", await job.locator(".notice code").allInnerTexts());
await job.getByRole("button", { name: "东西取到了" }).click();
await job.getByRole("button", { name: "我在路上了" }).click();
await job.getByLabel("实际垫了多少分").fill("14");
await shot("3-deliver");
await job.getByRole("button", { name: "送到一楼大厅了" }).click();
const got = phone(0).locator('[data-ask="confirm_delivery"]');
await got.waitFor({ timeout: 30000 });
console.log("delivery consent:", (await got.locator(".consent").innerText()).replace(/\n+/g, " | ").slice(0, 100));
await got.getByRole("checkbox").check();
await got.getByRole("button", { name: "收到了，放款" }).click();
for (const i of [0, helper]) {
  const rate = phone(i).locator('[data-ask="rate"]');
  await rate.waitFor({ timeout: 30000 });
  await rate.getByRole("button", { name: "提交评价" }).click();
}
await phone(0).getByRole("button", { name: "在这台手机上验证" }).click();
await phone(0).locator(".checks li").first().waitFor();
console.log("receipt:", await phone(0).locator(".receipt [role=status]").innerText(), "bad:", await phone(0).locator(".checks li.bad").allInnerTexts());
console.log("points:", await Promise.all([0, 1, 2].map((i) => phone(i).locator(".points").innerText())));
await shot("4-done");
await phone(0).locator(".receipt").scrollIntoViewIfNeeded();
await keep("3-浏览器里验回执", 0);
if (shots) {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.evaluate(() => localStorage.setItem("tuntun-dev-view", "1")); // 开发者视图：同一个站点的三格都会跟着打开
  await phone(0).getByText("看豚豚之间的原始消息（A2A）").click();
  await phone(0).locator(".receipt").evaluate((el) => el.closest(".errand").querySelector("pre, .raw")?.scrollIntoView());
  await keep("5-深色主题下的A2A原文", 0);
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto(`${base}/#/board`);
  await page.locator(".stats").waitFor();
  await keep("4-全校看板");
}
console.log("problems:", JSON.stringify(problems));
await browser.close();
