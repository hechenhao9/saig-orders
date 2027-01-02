/**
 * 这道题的演示视频脚本，给 scripts/video/record.mjs 用：node scripts/video/record.mjs 11
 * 要求服务是刚启动的空数据（同学都还没被认领），并且配好了大模型。
 *
 * 分三段录，拼成一支 1920×1080 的片子：
 *   一、三机同屏：三位真人（都由这台浏览器扮演）走完一单，含还价、代垫、验回执、看原始消息。
 *   二、一台手机：题目里那句原话“谁能帮我带份饭”，从认领身份到收货，对面是模拟主人。
 *   三、别人家的智能体：当场运行 tools/external_agent.py，它只照协议文档接进来发一单；最后看全校看板。
 * 顺序照着 acceptance.toml 的 judge_route 走。旁白里的数字都从页面（或命令输出）上读，对不上不出片。
 */
const phone = (page, index) => page.frameLocator(".device iframe").nth(index);
const tick = async (ui, card) => {
  for (const box of await card.getByRole("checkbox").all()) await ui.click(box);
};
let helper = 1; // 右边两台里先被问到的那一台
const SOLO = "s12"; // 第二段里单独拿手机的那位同学（不在三机同屏的三位里）
const ask = (page, kind) => page.locator(`[data-ask="${kind}"]`).first();

const desk = [
  {
    do: async (page) => {
      await page.goto(new URL("#/desk", page.url()).href);
      for (const i of [0, 1, 2]) await phone(page, i).locator(".composer").waitFor({ timeout: 30_000 });
    },
    say: "每位同学有一只自己的豚豚。三台手机各自认领了一位同学，各有一把只存在本机的钥匙。同学是虚构的，积分是虚拟的。",
  },
  {
    do: async (page, ui) => {
      // 半夜录也要有人有空：把校园时间拨到饭点。看板上会一直标着“演示时间”
      await page.goto(new URL("#/board", page.url()).href);
      await ui.click(page.getByRole("button", { name: "拨到这个时间" }));
      await page.getByText("（演示时间）").waitFor();
    },
  },
  {
    do: async (page, ui) => {
      await page.goto(new URL("#/desk", page.url()).href);
      const me = phone(page, 0);
      await me.locator(".composer").waitFor({ timeout: 30_000 });
      await ui.pause(1500); // 让人看清校园时间已经是饭点
      await ui.click(me.getByRole("button", { name: "填个例子" }));
      await ui.click(me.getByRole("button", { name: "交给豚豚" }));
      await me.locator("[data-ask=confirm_card]").waitFor({ timeout: 120_000 });
    },
    say: "主人只说了一句话，大模型把它整理成任务卡。每一项都和原话核对过，主人还可以逐项改；改成什么，签名的就是什么。",
  },
  {
    do: async (page, ui) => {
      const card = phone(page, 0).locator("[data-ask=confirm_card]");
      await tick(ui, card);
      await ui.pause(600);
    },
    say: "花钱和见面要分别勾选，框上写着具体数字：{consent}",
    read: { consent: [0, "[data-ask=confirm_card] .consent label >> nth=0"] },
  },
  {
    do: async (page, ui) => {
      const me = phone(page, 0);
      await ui.click(me.getByRole("button", { name: "确认，去找人" }));
      for (let t = 0; t < 240; t++) {
        const asked = await Promise.all([1, 2].map((i) => phone(page, i).locator("[data-ask=accept_offer]").count()));
        if (asked[0] || asked[1]) {
          helper = asked[0] ? 1 : 2;
          break;
        }
        await ui.pause(500);
      }
      await phone(page, helper).locator("[data-ask=accept_offer]").scrollIntoViewIfNeeded();
    },
    say: "点确认时，手机先核对要签的原文就是屏幕上这些，再用本机钥匙签名。积分冻结后豚豚才出门问人，一轮最多问三位。",
  },
  {
    do: async (page, ui) => {
      const offer = phone(page, helper).locator("[data-ask=accept_offer]");
      const fee = offer.getByLabel("我想要的跑腿费");
      await ui.type(fee, String(Number(await fee.inputValue()) + 1));
      await tick(ui, offer);
      await ui.click(offer.getByRole("button", { name: /还价/ }));
      await phone(page, 0).locator("[data-ask=confirm_terms]").waitFor({ timeout: 120_000 });
      await phone(page, 0).locator("[data-ask=confirm_terms]").scrollIntoViewIfNeeded();
    },
    say: "对方的豚豚先按自己主人的规矩筛过，合适才来问主人，卡片上有倒计时。这位同学愿意去，但想多要一分，于是还了个价。",
  },
  {
    do: async (page, ui) => {
      const terms = phone(page, 0).locator("[data-ask=confirm_terms]");
      await tick(ui, terms);
      await ui.pause(500);
    },
    say: "还价不会自动生效，要回到发起方手里重新确认：{consent}",
    read: { consent: [0, "[data-ask=confirm_terms] .consent label >> nth=0"] },
  },
  {
    do: async (page, ui) => {
      await ui.click(phone(page, 0).locator("[data-ask=confirm_terms]").getByRole("button", { name: "确认约定" }));
      const job = phone(page, helper).locator(".errand[data-status=in_progress]");
      await job.waitFor({ timeout: 120_000 });
      await ui.click(job.getByRole("button", { name: "东西取到了" }));
      await ui.pause(900);
      await ui.click(job.getByRole("button", { name: "我在路上了" }));
      await ui.pause(900);
    },
    say: "约定锁定。接单的同学每走一步点一下，发起方的手机实时看到。",
  },
  {
    do: async (page, ui) => {
      const job = phone(page, helper).locator(".errand[data-status=in_progress]");
      await ui.type(job.getByLabel("实际垫了多少分"), "14");
      await ui.click(job.getByRole("button", { name: "送到一楼大厅了" }));
      const got = phone(page, 0).locator("[data-ask=confirm_delivery]");
      await got.waitFor({ timeout: 120_000 });
      await got.scrollIntoViewIfNeeded();
      await ui.click(got.getByRole("checkbox"));
    },
    say: "饭钱是对方先垫的，送到时报实际花了多少。放款还要主人最后点一次头：{consent}",
    read: { consent: [0, "[data-ask=confirm_delivery] .consent label >> nth=0"] },
  },
  {
    do: async (page, ui) => {
      const me = phone(page, 0);
      await ui.click(me.getByRole("button", { name: "收到了，放款" }));
      await me.getByRole("button", { name: "在这台手机上验证" }).waitFor({ timeout: 120_000 });
      await ui.click(me.getByRole("button", { name: "在这台手机上验证" }));
      await me.locator(".checks li").first().waitFor();
      // 回执顶到手机屏幕上沿，验证结果不被画面底部的字幕挡住
      await me.locator(".receipt").evaluate((el) => el.scrollIntoView({ block: "start" }));
    },
    // 23 这个数不是写死就算数：录制时会核对它此刻就在页面上，验证项数变了这里会中止
    say: "这一单的回执由平台签名，里面带着每一次主人点头的签名。验证在浏览器里做，不问服务器，23 项全部通过。",
  },
  {
    do: async (page, ui) => {
      // 协议原文平时不给同学看，打开“开发者视图”才有；同一个站点的三格都会跟着打开
      await page.evaluate(() => localStorage.setItem("tuntun-dev-view", "1"));
      await page.reload();
      const me = phone(page, 0);
      const raw = me.getByRole("button", { name: /原始消息/ }).first();
      await raw.waitFor({ timeout: 30_000 });
      await ui.click(raw);
      await me.getByText("errand.offer").first().waitFor();
      await me.getByText("errand.offer").first().scrollIntoViewIfNeeded();
      await ui.pause(1200);
    },
    say: "打开开发者视图，能看到豚豚之间说的每一句话：都是公开协议 A2A 的标准消息，官方一致性测试跑过，没有失败项。",
    after: (page) => page.evaluate(() => localStorage.removeItem("tuntun-dev-view")),
  },
];

const solo = [
  {
    do: async (page, ui) => {
      await page.goto(new URL(`#/me/${SOLO}`, page.url()).href);
      await ui.click(page.getByRole("button", { name: /我来当/ }));
      await page.locator(".composer").waitFor({ timeout: 30_000 });
      await page.locator(".recovery").waitFor();
    },
    say: "换成一台真手机的大小。认领时手机生成自己的钥匙，并拿到只显示一次的恢复码：换手机凭它接回身份，别人拿不走。",
  },
  {
    do: async (page, ui) => {
      await ui.click(page.getByRole("button", { name: /抄好了/ }));
      await ui.type(page.locator("#say"), "谁能帮我带份饭");
      await ui.click(page.getByRole("button", { name: "交给豚豚" }));
      await ask(page, "confirm_card").waitFor({ timeout: 120_000 });
      await ask(page, "confirm_card").scrollIntoViewIfNeeded();
    },
    say: "这次只说题目里那句原话：谁能帮我带份饭。没说的几项由豚豚按主人的习惯补上，并且逐项标明是“豚豚补的”，主人看一眼就能改。",
  },
  {
    do: async (page, ui) => {
      const card = ask(page, "confirm_card");
      await tick(ui, card);
      await ui.click(card.getByRole("button", { name: "确认，去找人" }));
      await ask(page, "confirm_terms").waitFor({ timeout: 240_000 });
      await ask(page, "confirm_terms").scrollIntoViewIfNeeded();
      await tick(ui, ask(page, "confirm_terms"));
    },
    say: "对面没有真人拿着手机时，由模拟主人按各自的作息和底线回答，页面上有标明。谈好的约定照样回到主人手里确认。",
  },
  {
    do: async (page, ui) => {
      await ui.click(ask(page, "confirm_terms").getByRole("button", { name: "确认约定" }));
      const say = page.locator(".say .input");
      await say.waitFor({ timeout: 60_000 });
      await ui.type(say, "不要辣，谢谢");
      await ui.click(page.getByRole("button", { name: "捎话" }));
      await page.getByText("我主人说：不要辣，谢谢").waitFor({ timeout: 30_000 });
    },
    say: "约好以后还能让豚豚给对方捎句话。对方临时去不了可以退出，这一单会自动重新找人。",
  },
  {
    do: async (page, ui) => {
      const got = ask(page, "confirm_delivery");
      await got.waitFor({ timeout: 240_000 });
      await got.scrollIntoViewIfNeeded();
      await tick(ui, got);
      await ui.click(got.getByRole("button", { name: "收到了，放款" }));
      await page.getByRole("button", { name: "在这台手机上验证" }).first().waitFor({ timeout: 120_000 });
      await ui.click(page.getByRole("tab", { name: "积分流水" }));
      await page.locator(".ledger").waitFor();
    },
    say: "收到饭，主人点头放款。每一分的去向都在流水里，和全校账本逐笔对得上。",
  },
];

const outside = [
  {
    do: async (page) => {
      await page.goto(new URL("#/board", page.url()).href);
      await page.locator(".stats").waitFor();
    },
  },
  {
    before: "最后是别人家的智能体。这个脚本不用本项目的一行代码，只照协议文档接进来发一单，再把拿到的回执不联网验一遍。正在真实运行。",
    do: (page, ui) => {
      const site = new URL(page.url()).origin;
      const run = `python tools/external_agent.py ${site} --out=/tmp/errand-video && python tools/verify_receipt.py /tmp/errand-video/receipt.json /tmp/errand-video/jwks.json`;
      return ui.terminal("bash", ["-c", run.replaceAll("python tools/", "uv run -q python orders/11-errand/tools/")], { title: run });
    },
    say: "它和真人走的是同一套流程：带着自己主人签名的授权书发单，确认约定和收货。拿到的回执交给另一个脚本离线验证，逐项通过。",
    after: async (page) => {
      await page.waitForTimeout(1500);
      await page.evaluate(() => document.getElementById("__terminal")?.remove());
    },
  },
  {
    do: async (page) => {
      await page.reload();
      await page.locator(".stats").waitFor();
    },
    say: "全校看板谁都能看，只放公开的内容。账目由三处独立的记录互相核对，每一次点头是谁签的也分开统计。",
  },
];

export default {
  colorScheme: "light",
  canvas: { width: 1920, height: 1080 },
  parts: [
    // 三台手机的高度是按窗口高度的比例定的，放大录制时按原来 720 高的窗口折算
    { viewport: { width: 1280, height: 720 }, scale: 1.5, css: ".device iframe { height: 560px !important; }", steps: desk },
    { viewport: { width: 390, height: 844 }, scale: 1.28, mobile: true, steps: solo },
    { viewport: { width: 1280, height: 720 }, scale: 1.5, steps: outside },
  ],
};
