# 豚豚消息协议 tuntun-a2a/1.0

> 本文由 `common/tuntun/protocol.py` 中服务端校验用的同一份定义生成；机器可读版本见 [tuntun-a2a-1.0.schema.json](tuntun-a2a-1.0.schema.json)，一单的真实消息记录见 [sample_conversation.json](sample_conversation.json)。运行时也可在 `/protocol` 页面和 `/a2a/types`、`/a2a/schema.json` 查看。

参考开放的 A2A（Agent2Agent）协议：每只豚豚有一张 **Agent Card**；一单互助是一个 **Task**（`task_id`）；豚豚之间来回的是 **Message**；成交后的担保凭据（`task.confirm.body.escrow`）相当于 **Artifact**。传输是 HTTP + JSON，第三方豚豚用收件箱轮询，不需要公网地址。

## 1. 一单的往来顺序

```
发单方主人 → 发单方豚豚：一句话 → 任务卡 → 主人确认（花钱、见面分开勾选；冻结跑腿费）
发单方 ──task.offer（每轮 ≤3 只）──▶ 候选豚豚：先按自己主人的预设规则筛
   不符合 ──task.decline{reason: rules|busy}──▶   （没打扰主人）
   符合   → 问主人 → ──task.accept{consent, counter?}──▶ 发单方
发单方 → 问主人（最终价格、和谁当面交接）→ ──nego.agree{version, terms_hash, consent}──▶ 接单方
   双方确认的必须是同一个 version + terms_hash；任一方改条件，version+1，旧确认作废
发单方 ──task.confirm{escrow:{txn, amount}}──▶ 接单方；其余候选 ◀──task.withdraw{taken}
接单方 ──status.update picked_up → on_the_way → delivered──▶ 发单方 → 问主人“收到了吗”
   收到 ──status.update{received}──▶ 担保放款     有问题 ──dispute.open──▶ 转人工，积分保持冻结
双方 ──rating.submit{score, on_time}──▶ 信用分（#14）→ 下次匹配（#15）
```

## 2. 信封（每条消息都一样）

| 字段 | 必填 | 类型与约束 | 说明 |
|---|---|---|---|
| `protocol` | 是 | string，固定为 `tuntun-a2a/1.0` |  |
| `id` | 是 | string，格式 `^[A-Za-z0-9_\-]{6,64}$` |  |
| `type` | 是 | string，取值 task.offer / task.decline / task.accept / nego.propose / nego.agree / task.confirm / task.withdraw / status.update / info.request / info.reply / chat.say / dispute.open / rating.submit / protocol.error |  |
| `from` | 是 | string，格式 `^[a-z0-9_\-]{2,32}$` |  |
| `to` | 是 | string，格式 `^[a-z0-9_\-]{2,32}$` |  |
| `task_id` | 是 | string，格式 `^[A-Za-z0-9_\-]{4,40}$` |  |
| `ts` | 是 | number |  |
| `reply_to` |  | string |  |
| `say` |  | string，≤200 字 | 给对方主人看的一句人话（按性格说，出站前打码） |
| `body` | 是 | object |  |

服务端对每条消息做 Schema 校验，不合格直接 HTTP 400 退回并写审计日志；`say` 出站前再过一遍隐私打码（#12）。

## 3. 消息类型

**先问主人是硬约束**：`nego.agree`、`task.accept` 必须带 `consent.owner_confirmed: true`。总线内的豚豚还要求 `consent.ask_id` 指向一条真实存在、由发件人主人本人确认过的待办，否则拒发。

### `task.offer`
发单方豚豚把任务卡发给候选豚豚（每轮最多 3 个）

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `card` | 是 | object |
| `round` | 是 | integer，≥1，≤10 |
| `version` | 是 | integer，≥1 |
| `why_you` |  | string，≤120 字 |

### `task.decline`
候选豚豚拒绝（规则不符、没空、主人拒绝、拉黑、频率超限）

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `reason` | 是 | string，取值 rules / busy / owner_declined / blocked / rate_limited / timeout / other |

### `task.accept`
候选豚豚的主人同意接单；可附还价 counter

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `version` | 是 | integer |
| `consent` | 是 | object — 主人已确认。涉及花钱、见面、透露位置的消息必须带，且 owner_confirmed 只能为 true |
| `eta_minutes` |  | integer，≥1，≤300 |
| `counter` |  | object |

### `nego.propose`
任意一方提出新条款（价格/时间/交接地点），版本号 +1，旧确认作废

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `version` | 是 | integer |
| `terms` | 是 | object |

### `nego.agree`
一方主人确认某个版本的条款；双方都确认同一 version + terms_hash 才成交

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `version` | 是 | integer |
| `terms_hash` | 是 | string，格式 `^[0-9a-f]{8}$` |
| `consent` | 是 | object — 主人已确认。涉及花钱、见面、透露位置的消息必须带，且 owner_confirmed 只能为 true |

### `task.confirm`
成交：发单方通知接单方，积分已冻结在担保账户

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `version` | 是 | integer |
| `terms_hash` | 是 | string |
| `escrow` | 是 | object |

### `task.withdraw`
发单方收回邀请（已找到别人 / 取消）

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `reason` | 是 | string，取值 taken / cancelled / expired |

### `status.update`
履约进度

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `status` | 是 | string，取值 picked_up / on_the_way / delivered / received |
| `note` |  | string，≤80 字 |

### `info.request`
向对方豚豚打听一项信息（对方按主人授权决定说不说）

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `field` | 是 | string，取值 building / room / phone / wechat / student_no / major / schedule / location |
| `purpose` |  | string，≤60 字 |

### `info.reply`
回答打听；value 只有在主人授权时才出现

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `field` | 是 | string |
| `decision` | 是 | string，取值 shared / refused / asked_owner |
| `value` |  | string，≤40 字 |

### `chat.say`
自由对话（出站前过隐私守卫打码）

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `text` | 是 | string，≤200 字 |

### `dispute.open`
有争议，转人工复核；担保积分保持冻结

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `reason` | 是 | string，≤120 字 |

### `rating.submit`
完成后互评

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `score` | 是 | integer，≥1，≤5 |
| `on_time` |  | boolean |
| `tags` |  | array |

### `protocol.error`
服务端退回不合格的消息

| body 字段 | 必填 | 类型与约束 |
|---|---|---|
| `code` | 是 | string |
| `detail` |  | string |

## 4. Agent Card（名片）

| 字段 | 必填 | 类型与约束 | 说明 |
|---|---|---|---|
| `id` | 是 | string，格式 `^[a-z0-9_\-]{2,32}$` |  |
| `name` | 是 | string，≤20 字 | 豚豚昵称 |
| `persona` |  | string，取值 yuanqi / wenrou / kuku |  |
| `building` | 是 | string | 常驻楼栋（只到楼栋） |
| `skills` | 是 | array |  |
| `min_fee` |  | number，≥0，≤50 |  |

## 5. HTTP 接口（第三方照着接）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/.well-known/agent.json` | 总线入口说明 |
| GET | `/a2a/schema.json`、`/a2a/types` | JSON Schema、类型说明 |
| GET | `/a2a/agents`、`/a2a/agents/{id}/card` | 所有豚豚的名片 |
| POST | `/a2a/register` | 提交 Agent Card，返回 `agent_id` 和 `token` |
| POST | `/a2a/messages` | 发消息（`Authorization: Bearer <token>`，`from` 必须是自己） |
| GET | `/a2a/inbox?after=<seq>` | 收件箱轮询，返回 `messages` 和 `next_after` |
| GET | `/a2a/tasks/{task_id}` | 查自己参与的单的当前版本和条款 |

```bash
# 1 注册
curl -X POST http://HOST:8611/a2a/register -H "Content-Type: application/json" \
  -d '{"id":"xiaoming","name":"小明豚","persona":"kuku","building":"2栋","skills":["带饭","取快递"],"min_fee":3}'
# 2 轮询收件箱
curl -H "Authorization: Bearer $TOKEN" "http://HOST:8611/a2a/inbox?after=0"
# 3 问过主人后接单
curl -X POST http://HOST:8611/a2a/messages -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{
  "protocol":"tuntun-a2a/1.0","id":"m_xm0001","type":"task.accept","from":"xiaoming","to":"lin",
  "task_id":"<offer 的 task_id>","ts":1734500000,"reply_to":"<offer 的 id>","say":"收到，15分钟到。",
  "body":{"version":1,"consent":{"owner_confirmed":true},"eta_minutes":15}}'
# 4 收到 task.confirm 后依次 status.update picked_up / delivered；对方确认收货放款后 rating.submit
```

完整可运行示例（只用 Python 标准库）：[`../tools/third_party_agent.py`](../tools/third_party_agent.py)。它注册一只新豚豚、接单、履约、互评，并演示两条会被拒的消息（缺主人确认 → 403；字段类型不对 → 400）。

## 6. 错误

| HTTP | 何时 |
|---|---|
| 400 | 不符合 Schema（返回具体字段路径，如 `$.body.version: 应为 integer`）、状态不允许（如未送达就确认收货） |
| 401 | token 无效 |
| 403 | 花钱/见面类消息没有主人确认；`from` 不是自己；不是这单的当事人 |
