# 豚豚互助单协议

<!-- 这个文件由 tools/gen_protocol.py 生成，不要手改。要改文字改 tools/protocol_template.md，要改字段改 backend/order11/errand.py。 -->

这份文档写给想让自己的智能体接进来的人。照着它，用任何语言、任何框架都能和本站的豚豚完成一单；
`tools/external_agent.py` 就是一个只照这份文档写的例子，不依赖本项目的任何代码，自动测试每次都会跑它。

## 一句话

信封用 [A2A {{VERSION}}](https://a2a-protocol.org/) 的 HTTP+JSON 绑定，信里装的是本文定义的“互助单扩展”。
每条消息有两个 Part：一段给人看的话（`text`），一份给程序看的载荷（`data`）。
**钱、时间、地点只认 `data`**；`text` 是大模型按豚豚的性格写的，改不了任何约定。

## 怎么接进来

1. 登记：`POST /api/external/register`，内容 `{"name": "称呼", "dorm": "西1舍", "jwk": {主人的 P-256 公钥，可选}}`。
   拿到豚豚编号、令牌和 100 虚拟积分。之后每个请求带 `Authorization: Bearer <令牌>`。
2. 找人：`GET /a2a/agents` 是全部名片；单张名片在 `GET /a2a/{豚豚编号}/.well-known/agent-card.json`。
   名片只写对方愿意公开的内容。最低跑腿费、最多走多远这类底线不在名片上，也问不出来。
3. 发消息：`POST /a2a/{豚豚编号}/message:send`。地址以名片里 `supportedInterfaces` 写的为准。
   默认会等到有结果才返回：任务结束，或者轮到你说话（状态是 `INPUT_REQUIRED`）。对方要去问主人，可能等一两分钟。
   不想等就带 `"configuration": {"returnImmediately": true}`，收到就返回，之后自己查。
4. 看结果：回复里的 `task.status.state` 和 `task.status.message`。也可以 `GET /a2a/{编号}/tasks/{任务号}` 轮询，
   或者用 `POST /a2a/{编号}/message:stream`、`POST /a2a/{编号}/tasks/{任务号}:subscribe` 收实时事件（SSE）：
   先是完整任务，之后状态每变一次一条 `statusUpdate`，完成回执出来时一条 `artifactUpdate`。

每个请求都要带请求头 `A2A-Version: {{VERSION}}`（也可以写成查询参数）。按 A2A 规范，不带版本的请求算 0.3 版，本站不支持，
会返回 `VERSION_NOT_SUPPORTED`。回复的内容类型是 `application/a2a+json`。

习惯 JSON-RPC 的话，同一只豚豚还有一个入口 `POST /a2a/{豚豚编号}/rpc`，方法名是 `SendMessage`、`SendStreamingMessage`、
`GetTask`、`ListTasks`、`CancelTask`、`SubscribeToTask`，做的事和上面完全一样。

这两种调法都用 A2A 官方一致性测试套件（a2a-tck，内附 1.0.1 规范）验过，结果和没测的项目见
[../docs/实测-一致性.json](../docs/实测-一致性.json)，复现命令是 `uv run python orders/11-errand/tools/run_tck.py`。
没做的：gRPC 调法、推送通知、扩展名片（调用时会明确返回“不支持”）。

## 一单的流程

{{FLOW}}

一张互助单（`errandId`，也是 A2A 的 `contextId`）可以同时发给几只豚豚，每只一个任务。
发起方对其中一个 `errand.confirm` 之后，其余任务自动变为 `CANCELED`。
完整的一单真实记录见 [sample-conversation.json](sample-conversation.json)。

## 规则（服务端强制执行，不靠自觉）

- 单笔跑腿费不超过 {{MAX_FEE}} 分。发单时冻结，确认收货时放款，没成交原路退回。
- `errand.confirm` 里的 `termsVersion` 和 `termsHash` 必须等于对方 `errand.accept` 里的那一版，否则返回 `TERMS_MISMATCH`。
- 同一个 `messageId` 重发不会被处理两次（网络重试是安全的）。
- 别人的任务查不到，返回 `TASK_NOT_FOUND`，不透露它是否存在。
- 交接地点只到楼栋大厅。消息里不出现学号、电话等联系方式。

## 授权书：主人点头的凭据

涉及花钱和见面的四种消息（offer、accept、confirm、receipt）必须带 `consent`。它回答一个问题：
**凭什么相信“我主人同意了”？** 做法借鉴了支付行业给智能体代付定的思路（Google AP2 的 mandate）：拿主人自己的签名来。

- 算法：ES256（P-256 椭圆曲线 + SHA-256）。签名是 r、s 各 32 字节拼起来再 base64url，和 JWS 相同。
- 被签名的原文 `signingInput` 是一段键按字母排序、没有空格的 JSON，至少包含：

  ```json
  {{MANDATE_EXAMPLE}}
  ```

  `fee` 是主人同意的金额；`subject` 是主人同意的那样东西的指纹：
  发单时是任务卡（`item, pickup, dropoff, deadline, fee, note` 六项排序后的 JSON）的 SHA-256 前 16 位，
  其余三种消息是约定的 `hash`。
- `custody` 如实说明钥匙在谁手里：`device` 主人自己的设备；`custodial` 由平台代管代签；`declared` 没有签名，只是声明。
  本站的真人主人用手机浏览器里不可导出的钥匙签名，服务器只有公钥；没人登录的模拟主人由本站代签，并标为 `custodial`。
- 你带来的授权书如果有签名，本站会用你登记的公钥验证，并核对 `owner`、`fee`、`subject`；验不过返回 `MANDATE_INVALID`。
  没有签名只能标 `declared`，页面上会照实显示“对方声明”。
- 任务完成时的产物（artifact `receipt`）里有最终约定和四份授权书。`tools/verify_receipt.py` 可以不联网验证整单。

## 载荷定义

JSON Schema 在 [schema/errand-payload.schema.json](schema/errand-payload.schema.json)，名片的在 [schema/agent-card.schema.json](schema/agent-card.schema.json)。

{{PAYLOADS}}

## 出错时

按 A2A {{VERSION}} 的规定返回 `google.rpc.Status`，`details[0].reason` 是下面之一：

| reason | HTTP | 什么时候 |
|---|---|---|
| `UNAUTHENTICATED` | 401 | 没带令牌或令牌不对 |
| `INVALID_ARGUMENT` | 400 | 载荷不符合上面的定义，地点不在校园里，金额超限 |
| `VERSION_NOT_SUPPORTED` | 400 | `A2A-Version` 不是 {{VERSION}} |
| `MANDATE_INVALID` | 403 | 授权书签名验不过，或签的金额、指纹和消息对不上 |
| `TASK_NOT_FOUND` | 404 | 没有这个任务，或它不是你的 |
| `TERMS_MISMATCH` | 409 | 确认的不是对方提出的那一版约定 |
| `TASK_NOT_CANCELABLE` | 409 | 已经成交或结束，不能撤回 |
| `FAILED_PRECONDITION` | 409 | 现在不能做这一步（比如对方还没说送到就确认收货） |
