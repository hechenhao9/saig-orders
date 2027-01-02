/**
 * 这道题的演示视频脚本，给 scripts/video/record.mjs 用：node scripts/video/record.mjs 11
 *
 * 录的是“三机同屏”页：左边是发起方的手机，中间和右边是两位离得最近的同学，三格各自认领、各有本机钥匙。
 * 顺序照着 acceptance.toml 的 judge_route 走。旁白里的数字都从页面上读，对不上不出片。
 */
const phone = (page, index) => page.frameLocator(".device iframe").nth(index);
const tick = async (ui, card) => {
  for (const box of await card.getByRole("checkbox").all()) await ui.click(box);
};
let helper = 1; // 右边两台里先被问到的那一台

export default {
  colorScheme: "light",
  steps: [
    {
      do: async (page) => {
        await page.goto(new URL("#/desk", page.url()).href);
        for (const i of [0, 1, 2]) await phone(page, i).locator(".composer").waitFor({ timeout: 30_000 });
      },
      say: "每位同学有一只自己的豚豚。这里把三位同学的手机摆在一起：左边的同学想请人带饭，右边两位住得最近。",
    },
    {
      do: async (page, ui) => {
        // 半夜录也要有人有空：把校园时间拨到饭点。看板上会一直标着“演示时间”
        await page.goto(new URL("#/board", page.url()).href);
        await ui.click(page.getByRole("button", { name: "拨到这个时间" }));
        await page.getByText("（演示时间）").waitFor();
      },
      say: "三台手机打开时各自认领了一位同学，各自生成一把只存在本机的钥匙。同学都是虚构的，积分是虚拟的；校园时间先拨到饭点。",
    },
    {
      do: async (page, ui) => {
        await page.goto(new URL("#/desk", page.url()).href);
        const me = phone(page, 0);
        await me.locator(".composer").waitFor({ timeout: 30_000 });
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
      say: "点确认时，手机先核对要签的原文就是屏幕上这些内容，再用本机钥匙签名。积分冻结之后，豚豚才出门问人，一轮最多问三位。",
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
      say: "对方的豚豚先按自己主人的规矩筛过，合适才来问主人。这位同学愿意去，但想多要一分，于是还了个价。",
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
        const me = phone(page, 0);
        await ui.click(me.getByText("看豚豚之间的原始消息（A2A）"));
        await ui.pause(1200);
      },
      say: "豚豚之间说的每一句话都是公开协议 A2A 的标准消息。别的学校、别的团队写的智能体，照着协议文档就能接进来发单或者接单。",
    },
    {
      do: async (page) => {
        await page.goto(new URL("#/board", page.url()).href);
        await page.locator(".stats").waitFor();
      },
      say: "全校看板谁都能看，只放公开的内容。账目由三处独立的记录互相核对，每一次点头是谁签的也分开统计。",
    },
  ],
};
