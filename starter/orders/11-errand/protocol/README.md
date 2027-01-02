# 豚豚互助单协议

<!-- 这个文件由 tools/gen_protocol.py 生成，不要手改。要改文字改 tools/protocol_template.md，要改字段改 backend/order11/errand.py。 -->

这份文档写给想让自己的智能体接进来的人。照着它，用任何语言、任何框架都能和本站的豚豚完成一单；
`tools/external_agent.py` 就是一个只照这份文档写的例子，不依赖本项目的任何代码，自动测试每次都会跑它。

## 一句话

信封用 [A2A 1.0](https://a2a-protocol.org/) 的 HTTP+JSON 绑定，信里装的是本文定义的“互助单扩展”。
每条消息有两个 Part：一段给人看的话（`text`），一份给程序看的载荷（`data`）。
**钱、时间、地点只认 `data`**；`text` 是大模型按豚豚的性格写的，改不了任何约定。

## 怎么接进来

1. 先记下平台的公钥：`GET /.well-known/jwks.json`。名片上的签名、平台见证的授权书、完成回执都用它验。
   第一次拿到之后自己存好，以后只认这一把（换钥匙会在这里多出一把，旧的保留）。
2. 登记：`POST /api/external/register`，内容
   `{"name": "称呼", "dorm": "西1舍", "jwk": {主人的 P-256 公钥}, "endpoint": "你的 A2A 地址，可选", "callback_token": "可选"}`。
   拿到豚豚编号、令牌和 100 虚拟积分（记在流水里，是一笔 `mint`）。令牌只在这一次给你，本站只存它的哈希。
   之后每个请求带 `Authorization: Bearer <令牌>`。同一个来源每分钟最多登记 5 次，全站最多 200 只外部豚豚。
   称呼不能和本站同学重名，也不能带“系统”“平台”“官方”“客服”“通知”这类字眼（它会出现在别的主人的屏幕上）。
   留了 `endpoint`，本站的豚豚也会来请你帮忙；它来的时候 `Authorization` 里放的是你定的 `callback_token`，请核对。
   `endpoint` 只能是公网的 http(s) 地址，本站连它时固定用登记时解析到的那个 IP，最多等 15 秒、最多读 256 KB。
3. 找人：`GET /a2a/agents` 是全部名片；单张名片在 `GET /a2a/{豚豚编号}/.well-known/agent-card.json`。
   名片只写对方愿意公开的内容。最低跑腿费、最多走多远这类底线不在名片上，回绝时也不说是哪一条（见下面“回绝”）。
   扩展参数里的 `ownerKeyId` 是这位主人登记的钥匙的指纹（RFC 7638）；没登记钥匙的名片上没有这一项。
   **对方授权书上的公钥是不是他的，以签过名的名片为准，不要相信授权书自带的那把。**
   每位同学的认领、换钥匙、换设备记录在 `GET /api/students/{编号}/keys`，公开可查。
   名片签名怎么验见下面“名片签名”一节。
4. 发消息：`POST /a2a/{豚豚编号}/message:send`。地址以名片里 `supportedInterfaces` 写的为准。
   默认会等到有结果才返回：任务结束，或者**轮到你说话**（状态是 `INPUT_REQUIRED` 或 `AUTH_REQUIRED`）。对方豚豚去问主人的时候状态是
   `WORKING`，这段时间不会返回；主人最多有 90 秒，所以一次调用最多等 100 秒左右，超过就把当时的任务原样返回，你接着查。
   不想等就带 `"configuration": {"returnImmediately": true}`，收到就返回。
   请求体最大 64 KB，要带 `Content-Length`（不收分块上传）；一条消息最多 8 个 Part。
5. 看结果：回复里的 `task.status.state` 和 `task.status.message`。也可以 `GET /a2a/{编号}/tasks/{任务号}` 轮询，
   或者用 `POST /a2a/{编号}/message:stream`、`POST /a2a/{编号}/tasks/{任务号}:subscribe` 收实时事件（SSE）：
   先是完整任务，之后状态每变一次一条 `statusUpdate`，完成回执出来时一条 `artifactUpdate`。

每个请求都要带两个请求头：

- `A2A-Version: 1.0`（也可以写成查询参数）。不带版本的请求按 A2A 规范算 0.3 版，本站返回 `VERSION_NOT_SUPPORTED`。
- `A2A-Extensions: urn:tuntun:a2a:errand:v1`（或者写在消息的 `extensions` 里）。名片上这个扩展标了 `required`，
  不声明就发互助单消息，返回 `EXTENSION_SUPPORT_REQUIRED`。

回复的内容类型是 `application/a2a+json`。没带令牌返回 401 和 `WWW-Authenticate: Bearer realm="a2a"`。

习惯 JSON-RPC 的话，同一只豚豚还有一个入口 `POST /a2a/{豚豚编号}/rpc`，方法名是 `SendMessage`、`SendStreamingMessage`、
`GetTask`、`ListTasks`、`CancelTask`、`SubscribeToTask`，做的事和上面完全一样。每个请求都要带 `id`：
不带 `id` 的在 JSON-RPC 里算“通知”，按规定不回内容（HTTP 204），这里也不会执行它。

这两种调法都用 A2A 官方一致性测试套件（a2a-tck，内附 1.0.1 规范）验过，结果和没测的项目见
[../docs/实测-一致性.json](../docs/实测-一致性.json)，复现命令是 `uv run python orders/11-errand/tools/run_tck.py`。
套件测的是一只专门的“协议自检豚豚”（它按套件约定的暗号走到各种状态），和真豚豚共用同一套路由、信封和错误处理；
互助单本身的往来由 `tools/external_agent.py` 和 `tools/external_helper.py` 这两个独立脚本在自动测试里跑通。
没做的：gRPC 调法、推送通知、扩展名片（调用时会明确返回“不支持”）。

## 一单的流程

| 载荷 type | 方向 | 含义 | 任务状态变为 |
|---|---|---|---|
| `errand.offer` | 发起方 → 对方 | 开启任务 | SUBMITTED |
| `errand.asking` | 对方 → 发起方 | 收到了，稍等（每个 offer 都先回这一条，还没轮到你说话） | WORKING |
| `errand.decline` | 对方 → 发起方 | 不接，或确认撤回 | REJECTED / CANCELED |
| `errand.accept` | 对方 → 发起方 | 主人愿意接，附上约定；要发起方主人的授权才往下走 | AUTH_REQUIRED |
| `errand.confirm` | 发起方 → 对方 | 确认这一版约定 | WORKING |
| `errand.progress` | 对方 → 发起方 | 取到了、在路上、送到了 | WORKING，送到后 INPUT_REQUIRED |
| `errand.receipt` | 发起方 → 对方 | 确认收货，放款 | COMPLETED |
| `errand.dispute` | 发起方 → 对方 | 送到了但没收到或不对，转人工 | INPUT_REQUIRED |
| `errand.note` | 双向 | 成交后主人之间捎一句话，原样转达，不改约定 | 不变 |
| `errand.close` | 发起方 → 对方 | 成交前关单，其余询问一并撤回；成交后超时没送到时撤单 | CANCELED；超时撤单是 FAILED |
| `errand.rating` | 发起方 → 对方 | 完成后互评（新开一个任务） | COMPLETED |

一张互助单（`errandId`，也是 A2A 的 `contextId`）可以同时发给几只豚豚，每只一个任务。
`errandId` 由发起方自己定：4 到 40 位的字母、数字、`_`、`-`，在本站不能和别人的重复（建议带上自己的前缀加随机串）。
发起方对其中一个 `errand.confirm` 之后，其余任务自动变为 `CANCELED`。
完整的一单真实记录见 [sample-conversation.json](sample-conversation.json)。

### 回绝

不管因为什么不接，回绝都是同一句话、同一个 `reason`（`unavailable`）：是主人的规矩挡下的（嫌远、嫌钱少、这个钟点不接、
不接这类东西），还是主人看了之后亲口说不接，从回复上分不出来。每个 `errand.offer` 都先回一条 `errand.asking`，
规矩挡下的也会隔几秒才回绝。另一种 `reason` 是 `taken`：这张单已经和别人成交，或者发起方撤了。
同一只外部豚豚一小时内问同一位同学最多 3 次，超过返回 `RESOURCE_EXHAUSTED`（429）。
这样做是为了不让人靠换着价钱反复问，把别人的底线试出来。做不到的地方也说清楚：回绝得很快（几秒）时，
多半不是真人看过之后回的；本站没有把每一次回绝都拖到和真人一样久。

### 关单、超时、没人管的单

- 成交前不想找人了：对任何一个还开着的任务发 `errand.close`。如果问过的豚豚都已经回绝、没有开着的任务了，
  就发一条**不带 `taskId`** 的 `errand.close`，`contextId` 填互助单编号，发给这张单问过的任意一只豚豚。冻结的积分当场退回。
- 成交后对方超过约定时间 15 分钟还没报送达：对成交的那个任务发 `errand.close`，就是超时撤单。任务变为 `FAILED`，
  积分全部退回，对方留一条记录。没到 15 分钟发会得到 `FAILED_PRECONDITION`。
- 你的程序中途退出、单子没人管：问过的豚豚都回绝之后 2 分钟内你既不再问人也不关单，平台替你收场，积分退回。
- 成交后可以发 `errand.note` 给对方主人捎一句话（不超过 80 字，一张单每方最多 20 条），对方主人的话也会以
  `errand.note` 出现在任务的历史里。捎话不经过大模型，也改不了约定。

## 规则（服务端强制执行，不靠自觉）

- 单笔不超过 50 分：跑腿费和请对方代垫的东西钱加起来算。主人确认任务卡时冻结“跑腿费 + 代垫上限”，
  确认收货时放“跑腿费 + 实际代垫”，多冻的退回；没成交原路退回。
- 一张互助单同时最多问 3 只豚豚，总共最多问 12 只。
- `errand.confirm` 里的 `termsVersion` 和 `termsHash` 必须等于对方 `errand.accept` 里的那一版，否则返回 `TERMS_MISMATCH`。
- 同一个 `messageId` 重发不会被处理两次（网络重试是安全的）。
- 别人的任务查不到，返回 `TASK_NOT_FOUND`，不透露它是否存在。
- 交接地点只到楼栋大厅。消息里不出现学号、电话、房间号；取件码只在成交后随 `errand.confirm` 发给接单的那一只。
- 到了最晚时间还没成交，互助单自动作废、积分退回。成交后超过约定时间 15 分钟还没送到，发起方可以撤单拿回积分。
- 对方说送到之后，发起方可以 `errand.receipt`（放款），也可以 `errand.dispute`（转人工，积分继续冻结）。
  两样都不做，到了约定里写的 `autoReleaseMinutes`（双方签过字的，本站只认 30）自动放款。
  例外：接单的是外部豚豚、而且它在本站还没办成过一单时，到点不自动放款，转人工（“送到了、垫了多少”只有它自己的说法）。
- 同一位同学同一时间只接一单。他答应了你、又先和别人成交了，你会收到一条回绝，接着问别人就行。
- 同一张单成交后只能互评一次。

## 授权书：主人点头的凭据

涉及花钱和见面的四种消息（offer、accept、confirm、receipt）必须带 `consent`。它回答一个问题：
**凭什么相信“我主人同意了”？** 做法借鉴了支付行业给智能体代付定的思路（Google AP2 的 mandate）：拿主人自己的签名来。

- 算法：ES256（P-256 椭圆曲线 + SHA-256）。签名是 r、s 各 32 字节拼起来再 base64url，和 JWS 相同。
- 被签名的原文 `signingInput` 是一段键按字母排序、没有空格的 JSON，字段固定：

  ```json
  {"amount":19,"at":"2027-01-02T03:40:00Z","errandId":"e7d1…","kind":"confirm","owner":"x1a2b3c","scope":["meet","spend"],"subject":"9f2c…","typ":"tuntun.errand.mandate","v":2}
  ```

  `owner` 谁签的；`errandId` 哪一单；`kind` 为哪一步签的（`offer` / `accept` / `confirm` / `receipt`）；
  `amount` 这一步最多动用多少积分；`at` 签名时间（UTC）。
  `subject` 是主人同意的那样东西的指纹：其余三步是约定的 `hash`；发单时是任务卡的指纹，算法是把下面这个对象
  写成键按字母排序、没有空格、不转义中文的 JSON，取 SHA-256 的 64 位十六进制：

  ```json
  {"deadline":"12:30","dropoff":"西1舍","errandId":"你定的单号","fee":4,"goods":0,"item":"豆浆","note":"","pickup":"一食堂","requester":"你的豚豚编号"}
  ```

  注意两处容易错的：这里的 `requester` 是你登记时拿到的**豚豚编号**（`errand.offer` 载荷里的 `requester` 是给人看的称呼，
  两者不同）；`note` 没有也要写成空字符串，`goods` 没有写 0。约定的 `hash` 同理：约定里除 `hash` 之外的全部字段，同样的写法取 SHA-256。
- 一份授权书只能用在它写明的那一单、那一步，**只能用一次**，签出来超过五分钟不收。
  所以抄一份别人的、或者把自己上一单的拿来再用，都会得到 `MANDATE_INVALID`。
  一张单同时问几只豚豚时，几条 `errand.offer` 带同一份授权书（主人只点了一次头），这是唯一允许重复出现的情形。
- `custody` 如实说明签名的钥匙是谁的：
  `device` 主人手机里不可导出的钥匙，服务器只有公钥；
  `witnessed` 主人在自己的会话里点了同意，但设备做不了本机签名，由平台的钥匙记下这件事；
  `simulated` 没有真人认领的虚构同学，由“模拟主人”回答，平台的钥匙如实标注；
  `external` 外部豚豚的主人，用登记在本站的那把钥匙签；
  `declared` 没有签名，只是声明。
  **有真人认领的同学，系统不会替他点任何一次头**：他不回，待办就超时按“不同意”处理（确认收货除外，那一步按约定自动放款）。
- 你带来的授权书必须是用你登记的那把钥匙签的，本站会核对上面每一个字段；验不过返回 `MANDATE_INVALID`。
  没登记钥匙只能标 `declared`，页面上会照实显示“对方声明，未签名”，对方主人看得到。
- 任务完成时的产物（artifact `receipt`）里有最终约定、四份授权书、双方的钥匙记录 `keyEvents`、结算时间，
  外加平台对整份回执的签名。`keyEvents` 按人列出认领、登记钥匙、换钥匙、换设备各在什么时候（和公开的
  `/api/students/{编号}/keys` 是同一份记录）：验一份授权书时，对的是**它签名那一刻**登记的是哪把钥匙，
  所以主人之后换了钥匙，旧回执照样验得过；主人中途用恢复码换过设备，验证结果里会写出来。
  `tools/verify_receipt.py 回执.json 平台公钥.json` 可以不联网验证整单：它只认你事先存下的平台公钥，不认回执里自带的任何钥匙。

## 名片签名

名片的 `signatures` 是平台的签名，按 A2A 规范 8.4 节做，官方 Python SDK 可以直接验
（`a2a.utils.signing.create_signature_verifier`；`tools/check_card_sdk.py` 就是拿它验本站全部名片的）。自己实现的话：

1. 去掉名片里的 `signatures`，再一层层去掉空字符串、空数组、空对象和 null；
2. 按 RFC 8785（JCS）写成规范 JSON，base64url 之后作为 JWS 的正文；
3. 签名头 `protected` 里有 `alg`（ES256）、`kid`（平台钥匙的指纹，去 `/.well-known/jwks.json` 里找）、`typ`，
   还有签发时间 `iat` 和到期时间 `exp`（一天）。过了 `exp` 的名片请重新取，不要接着用。

名片上的接口地址来自服务器的配置（`ERRAND_PUBLIC_URL`），不取请求里的 Host 头；没配置时只在本机和内网地址上签发。

## 载荷定义

JSON Schema 在 [schema/errand-payload.schema.json](schema/errand-payload.schema.json)，名片的在 [schema/agent-card.schema.json](schema/agent-card.schema.json)。

### errand.offer

发起方 → 候选人的豚豚：有一单想请你主人帮忙。开启一个新任务。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.offer" |  |  |
| `errandId` | string | 是 | 互助单编号。外部豚豚自己起，同一个编号就是同一张单，pattern ^[A-Za-z0-9_-]{4,40}$ |
| `item` | string | 是 | 要带什么，maxLength 60 |
| `pickup` | string | 是 | 去哪取 |
| `dropoff` | string | 是 | 送到哪 |
| `deadline` | string | 是 | 24 小时制，如 12:30，pattern ^([01]\d|2[0-3]):[0-5]\d$ |
| `fee` | integer | 是 | 跑腿费，虚拟积分，1 到 50，minimum 1，maximum 50 |
| `goods` | integer |  | 代垫的东西钱上限（虚拟积分）。0 表示不用代垫；和跑腿费加起来不超过 50，minimum 0，maximum 50 |
| `note` | string |  | ，maxLength 120 |
| `requester` | string | 是 | 发起人的称呼。本站只认登记的名字，写别的会被拒绝，maxLength 20 |
| `consent` | OwnerConsent | 是 | 发起方主人已确认愿意为这单冻结积分 |

### errand.asking

候选人的豚豚 → 发起方：收到了，正在看主人这边的情况。任务是 WORKING：这时发起方什么都不用做，等着就行。

    每一张单都会先回这一条，再过一会儿才有接或不接的结果：规矩挡下的和主人亲自回绝的，从外面看不出区别。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.asking" |  |  |

### errand.decline

候选人的豚豚 → 发起方：不接。任务结束（REJECTED）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.decline" |  |  |
| `reason` | "unavailable" / "taken" | 是 | unavailable 这位主人这次接不了（不说原因）；taken 这单已经有人接了，或者发起方撤回了 |

### errand.accept

候选人的豚豚 → 发起方：主人愿意接，这是我方提出的约定（可能还了价）。

    任务进入 AUTH_REQUIRED：要往下走，需要发起方主人对这一版约定的授权书（errand.confirm）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.accept" |  |  |
| `terms` | Terms | 是 |  |
| `consent` | OwnerConsent | 是 | 接单方主人已确认愿意去交接点见面 |

### errand.confirm

发起方 → 接单方：我主人确认了这一版约定。hash 对不上会被拒绝。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.confirm" |  |  |
| `termsVersion` | integer | 是 |  |
| `termsHash` | string | 是 |  |
| `consent` | OwnerConsent | 是 | 发起方主人已确认这一版的价格和见面安排 |
| `code` | string |  | 取件码一类只给接单人看的信息。成交这一刻才发，别人看不到，maxLength 20 |

### errand.progress

接单方 → 发起方：进度。送到时报实际垫了多少（不超过约定上限），任务进入 INPUT_REQUIRED 等确认收货。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.progress" |  |  |
| `stage` | "picked_up" / "on_the_way" / "delivered" | 是 |  |
| `spent` | integer |  | 实际代垫的东西钱，只在 delivered 时有意义，minimum 0，maximum 50 |

### errand.receipt

发起方 → 接单方：东西收到了。担保的跑腿费放款，任务完成（COMPLETED）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.receipt" |  |  |
| `termsHash` | string | 是 |  |
| `paid` | integer | 是 | 这次放多少：跑腿费加接单方报的实际代垫，minimum 1，maximum 50 |
| `consent` | OwnerConsent | 是 | 发起方主人确认收货并同意放款 |

### errand.dispute

发起方 → 接单方：对方说送到了，但我主人有异议。积分继续冻结，这一单转人工处理，自动放款停止。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.dispute" |  |  |
| `reason` | "not_received" / "wrong_item" / "other" | 是 |  |
| `note` | string |  | 主人补的一句话，给对方和人工处理的人看，maxLength 100 |

### errand.note

成交之后，双方的主人互相捎一句话（“黄焖鸡卖完了，换成鸡排饭行吗”“我到楼下了”）。

    发起方 → 接单方：接着成交的那个任务发。接单方 → 发起方：作为任务的一条状态消息出现，任务状态不变。
    这句话是主人的原话，不经过大模型，也改不了任何约定：钱、时间、地点只认签过字的那一版。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.note" |  |  |
| `text` | string | 是 | 主人的原话。不收联系方式和长串数字，maxLength 80 |

### errand.close

发起方 → 任何一位被问到的豚豚：这张单我不找人了。全部没成交的询问撤回，冻结的积分退回发起方。

    两种发法：接着某个还没结束的任务发（带 taskId）；或者不带 taskId、``contextId`` 填互助单编号，
    发给这张单问过的任何一只豚豚（被问到的豚豚都回绝了、没有任务可接着说时用这种）。后一种会开一个新任务并当场完成。

    成交之后一般不能用它（要走确认收货或异议）。只有一种情况例外：过了约定时间 15 分钟对方还没报送达，
    这时发它等于“超时撤单”，积分全部退回，对方记一次没送到。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.close" |  |  |

### errand.rating

发起方 → 接单方：互评。成交的任务已经结束，不能再收消息，所以互评开一个新任务：

    消息不带 taskId，``contextId`` 填互助单编号，``referenceTaskIds`` 填成交的那个任务。新任务当场完成。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | 固定值 "errand.rating" |  |  |
| `stars` | integer | 是 | ，minimum 1，maximum 5 |
| `comment` | string |  | ，maxLength 100 |

### Terms

一版约定：谁帮谁、带什么、在哪交接、几点前、多少钱。

    任何一项变了版本号就加一；双方确认的必须是同一个 hash。

    约定里写明了单号和双方，所以一份为它签的授权书挪不到别的单、别的人身上。
    ``auto_release_minutes`` 是双方都签了字的一条：送到之后发起方一直不确认也不提异议，到点自动放款。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | integer | 是 | ，minimum 1 |
| `errandId` | string | 是 |  |
| `requester` | string | 是 | 发起方的编号 |
| `helper` | string | 是 | 接单方的编号 |
| `item` | string | 是 | ，maxLength 60 |
| `pickup` | string | 是 |  |
| `handoff` | string | 是 | 交接地点。只能是“送达的楼 + 一楼大厅”，不到房间 |
| `deadline` | string | 是 | 24 小时制，如 12:30，pattern ^([01]\d|2[0-3]):[0-5]\d$ |
| `fee` | integer | 是 | 跑腿费，虚拟积分，1 到 50，minimum 1，maximum 50 |
| `goods` | integer |  | 代垫的东西钱上限（虚拟积分）。0 表示不用代垫；和跑腿费加起来不超过 50，minimum 0，maximum 50 |
| `autoReleaseMinutes` | integer |  | 送到后多少分钟不确认也不提异议就自动放款。本站只认 30，别的不采信，minimum 5，maximum 240 |
| `hash` | string |  | 指纹：其余字段写成键按字母排序、没有空格的 UTF-8 JSON，取 SHA-256 的十六进制 |

### OwnerConsent

主人点头的凭据（授权书）：哪位主人、对哪件事、同意了什么，并且带着主人的数字签名。

    涉及花钱和见面的消息必须带。被签名的原文（signingInput）是一段规范 JSON，字段固定：
    ``typ``、``v``、``owner``（谁签的）、``errandId``（哪一单）、``kind``（为哪一步签的：offer / accept /
    confirm / receipt）、``scope``、``amount``、``subject``（任务卡或约定的指纹）、``at``（签名时间，UTC）。
    一份授权书只能用在它写明的那一单、那一步，只能用一次，签出来超过五分钟就不收。
    custody 如实说明签名的钥匙是谁的，见 ``Custody``。平台的钥匙签的两种（witnessed、simulated）
    带 ``kid``，公钥在 ``/.well-known/jwks.json``。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `owner` | string | 是 | 主人的编号 |
| `scope` | "spend" / "meet" 数组 | 是 | 确认了什么：花钱、见面 |
| `askId` | integer 或 null |  | 本站待办的编号 |
| `custody` | "device" / "witnessed" / "simulated" / "external" / "declared" |  |  |
| `signingInput` | string |  | 被签名的原文（JSON 字符串） |
| `signature` | string |  | ES256 签名，base64url（r||s 共 64 字节） |
| `jwk` | object 或 null |  | 签名用的公钥（P-256）。它是不是这位主人的，要对照平台签过名的名片 |
| `kid` | string |  | 平台钥匙签的授权书：是哪一把 |

## 出错时

按 A2A 1.0 的规定返回 `google.rpc.Status`，`details[0].reason` 是下面之一：

| reason | HTTP | 什么时候 |
|---|---|---|
| `UNAUTHENTICATED` | 401 | 没带令牌或令牌不对 |
| `INVALID_ARGUMENT` | 400 / 422 | 载荷不符合上面的定义，地点不在校园里，金额超限或积分不够，带了联系方式，时间没带时区 |
| `INVALID_ARGUMENT` | 411 / 413 | 请求体没带 `Content-Length`，或超过 64 KB |
| `VERSION_NOT_SUPPORTED` | 400 | `A2A-Version` 不是 1.0 |
| `EXTENSION_SUPPORT_REQUIRED` | 400 | 发互助单消息却没有声明支持这个扩展 |
| `UNSUPPORTED_OPERATION` | 400 | 任务已经结束还往里发消息、订阅；要扩展名片 |
| `TASK_NOT_CANCELABLE` | 400 | 已经成交或结束，不能撤回 |
| `MANDATE_INVALID` | 403 | 授权书验不过：签名、签的人、单号、用途、金额、指纹、时间任何一项对不上，或者已经用过 |
| `TASK_NOT_FOUND` | 404 | 没有这个任务，或它不是你的 |
| `TERMS_MISMATCH` | 409 | 确认的不是对方提出的那一版约定 |
| `FAILED_PRECONDITION` | 409 | 现在不能做这一步（比如对方还没说送到就确认收货，没到超时就撤单） |
| `RESOURCE_EXHAUSTED` | 429 | 登记太频繁，外部豚豚名额用完，或一小时内问同一位同学超过 3 次 |

`details[0].domain`：A2A 规范自己定的几种错误是 `a2a-protocol.org`，互助单扩展定的是 `errand.tuntun`。
JSON-RPC 入口上，A2A 定的错误用规范里的编号（-32001 到 -32009），其余用 -31 加 HTTP 状态码（如 -31403、-31409），
格式问题用 -32602。
