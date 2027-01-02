/**
 * 这道题的演示视频脚本，给 scripts/video/record.mjs 用：node scripts/video/record.mjs 11
 *
 * 录的是“三机同屏”页：左边是发起方沈星河的手机，中间和右边是两位被问到的同学。
 * 顺序照着 acceptance.toml 的 judge_route 走。旁白里的数字都从页面上读，对不上不出片。
 */
const phone = (page, index) => page.frames().filter((frame) => frame !== page.mainFrame())[index];

export default {
  colorScheme: "light",
  steps: [
    {
      do: async (page, ui) => {
        await page.goto(new URL("#/board", page.url()).href);
        await ui.click(page.getByRole("button", { name: "拨到这个时间" })); // 演示时间拨到饭点，页面上一直标着“演示”
        await page.goto(new URL("#/desk", page.url()).href);
        await page.waitForFunction(() => window.frames.length === 3);
        await phone(page, 0).getByRole("button", { name: "填个例子" }).waitFor();
      },
      say: "每位同学有一只自己的豚豚。这里把三位同学的手机摆在一起：左边是想请人带饭的沈星河，右边两位是可能顺路的同学。",
    },
    {
      do: async (page, ui) => {
        const me = phone(page, 0);
        await ui.click(me.getByRole("button", { name: "填个例子" }));
        await ui.click(me.getByRole("button", { name: "交给豚豚" }));
        await me.locator("[data-ask=confirm_card]").waitFor({ timeout: 120_000 });
      },
      say: "主人只说了一句话，豚豚把它整理成任务卡。钱、时间、地点都和主人的原话逐项核对过，大模型多写的不算数。",
    },
    {
      do: async (page, ui) => {
        const me = phone(page, 0);
        for (const box of await me.locator("[data-ask=confirm_card] input[type=checkbox]").all()) await ui.click(box);
        await ui.click(me.getByRole("button", { name: "确认，去找人" }));
        await phone(page, 1).locator("[data-ask=accept_offer]").waitFor({ timeout: 120_000 });
      },
      say: "花钱和见面要主人分别勾选。点确认时，这台手机用只存在本机的钥匙签了一份授权书，积分同时冻结，豚豚这才出门问人。",
    },
    {
      do: async (page, ui) => {
        const helper = phone(page, 1);
        await ui.type(helper.locator("[data-ask=accept_offer] input[type=number]"), "5");
        await ui.click(helper.locator("[data-ask=accept_offer] input[type=checkbox]"));
        await ui.click(helper.getByRole("button", { name: /还价/ }));
        await phone(page, 0).locator("[data-ask=confirm_terms]").waitFor({ timeout: 120_000 });
      },
      say: "它没有群发，只问了最顺路的几位；对方的豚豚先按主人的规矩筛过才来打扰。中间这位同学愿意去，但想多要一点。",
    },
    {
      say: "还价回到沈星河手机上：{terms}",
      read: { terms: [0, "[data-ask=confirm_terms] .ask-prompt"] },
    },
    {
      do: async (page, ui) => {
        const me = phone(page, 0);
        const helper = phone(page, 1);
        for (const box of await me.locator("[data-ask=confirm_terms] input[type=checkbox]").all()) await ui.click(box);
        await ui.click(me.getByRole("button", { name: "确认约定" }));
        for (const label of ["东西取到了", "我在路上了", "送到了"]) {
          await ui.click(helper.getByRole("button", { name: label }));
          await ui.pause(700);
        }
        await me.locator("[data-ask=confirm_delivery]").waitFor({ timeout: 120_000 });
      },
      say: "约定锁定后，接单的同学每走一步点一下，发起方实时看到。送到以后，放款还要主人最后确认一次。",
    },
    {
      do: async (page, ui) => {
        const me = phone(page, 0);
        await ui.click(me.locator("[data-ask=confirm_delivery] input[type=checkbox]"));
        await ui.click(me.getByRole("button", { name: "收到了，放款" }));
        await ui.click(me.getByRole("button", { name: /在本机验证/ }));
        await me.locator(".checks li").first().waitFor();
        await me.locator(".checks").scrollIntoViewIfNeeded();
      },
      say: "这一单的回执里带着主人四次点头的签名。验证在浏览器里做，不问服务器；把回执交给任何第三方，也能独立验出来。",
    },
    {
      do: async (page, ui) => {
        await page.goto(new URL("#/board", page.url()).href);
        await ui.click(page.locator(".errand-row").first());
        await ui.click(page.getByText("看豚豚之间的原始消息"));
        await ui.pause(800);
      },
      say: "豚豚之间说的每一句话都是标准的 A2A 消息，别的学校、别的团队写的豚豚照着协议文档就能接进来。全校账目始终对得上：{ledger}。",
      read: { ledger: ".stats .stat:nth-child(4) span" },
    },
  ],
};
