/**
 * 这道题的演示视频脚本，给 scripts/video/record.mjs 用：node scripts/video/record.mjs 00
 *
 * 每一步：do 是真实操作（ui.click / ui.type 会带着看得见的鼠标），say 是操作完之后的旁白。
 * 旁白里要念页面上的内容，用 {名字} 占位，在 read 里写从哪个元素读；不要手写数字。
 * 旁白里的每个数字都会和当时的页面核对，对不上就不出片；不来自页面的数字写进 allow。
 * 顺序照着 acceptance.toml 的 judge_route 走：评分点就是演示脚本。
 */
export default {
  colorScheme: "light",
  steps: [
    { say: "这是工单助手。住户说一句话，或者拍一张照片，大模型整理成可以直接派单的工单。" },
    {
      before: "点“评委体验”的开始，用样例把主流程走一遍。",
      do: async (page, ui) => {
        await ui.click(page.getByRole("button", { name: "开始" }));
        await page.getByText("走完了").waitFor({ timeout: 120_000 });
      },
      say: "三步都是真实调用。右边是大模型整理出的工单：{title}，紧急程度是{urgency}。",
      read: { title: ".detail-pane h2", urgency: ".detail-pane .badge" },
    },
    {
      say: "每条结果下面都标着来源：{source}。这行字来自接口返回，不是页面写死的。",
      read: { source: ".detail-pane .source" },
    },
    {
      do: async (page, ui) => {
        await ui.type(page.getByLabel("关于这张工单的问题"), "维保公司的电话是多少？");
        await ui.click(page.getByRole("button", { name: "提问" }));
        await page.locator(".answers .answer").nth(1).locator(".source").waitFor({ timeout: 60_000 });
      },
      say: "再问一个工单里没有的信息，回答只依据这张工单。问过的问答都存进了数据库。",
    },
    {
      do: async (page, ui) => {
        await page.reload();
        await page.locator(".answers .answer").last().scrollIntoViewIfNeeded();
        await ui.pause(600);
      },
      say: "刷新页面，工单、处理状态和问答都还在。",
    },
    {
      do: async (page, ui) => {
        await ui.click(page.locator(".pill"));
        await page.getByRole("dialog").waitFor();
      },
      say: "点右上角的模型名，能看到每一次大模型调用：用途、模型、耗时。累计调用{calls}。",
      read: { calls: ".kv dd:last-child" },
    },
  ],
};
