# 主动消息：判定库与插件内置的真实发送

`engine/proactive.py` 是纯判定库：回答「现在该不该主动说一句、用哪条由头」，**自己不发消息**。AstrBot 插件已经把它接好了：`engine/proactive_service.py` 从真实状态取由头、让 AstrBot 的聊天模型写一句短私聊、再经 `context.send_message` 真正发送。不需要另装主动消息插件。

## 在 AstrBot 插件里怎么用

1. 在插件配置打开 `proactive_enabled`（默认 `false`）并重载插件。
2. 目标会话：`proactive_target_umo` 留空即可——插件会自动记住主人在主人私聊里最近一次的 UMO（存在数据目录 `proactive/owner_session.json`，重启后仍有效，发送时不需要事件上下文）；也可以手填 `平台实例ID:FriendMessage:会话ID`，手填优先。只接受私聊 `FriendMessage`。
3. 写消息模型：`proactive_provider_id` 留空用 AstrBot 对目标会话的当前聊天 Provider；填了就用指定提供商。
4. 节奏在「角色模板 → 主动私聊」的 `templates/persona/proactive.json` 里：`enabled`（随包默认 `true`，仍需上面的总开关）、`daily_cap`（滚动 24h 最多几条，默认 1，0=全停）、`quiet_hours`（默认 23:30–08:00，`[]` 或起止相同关闭）、`min_score`（默认 0.55）、`same_topic_hours`（默认 24）。保存后下一次检查即生效。
5. `proactive_check_seconds`（默认 120，最小 10）是检查间隔；`external` 只读模式不会发送。

每次检查（`ProactiveService.beat(now=None)`，异步）：

- 先过闸门：总开关 → 目标会话（没有 / 不是私聊）→ 失败退避 15 分钟 → 模板开关、安静时段、24h 额度；正在闹别扭、正在和主人聊天（`with_owner`）或深度休息（`deep`）时也不打扰。
- 由头只取数据目录里的真实记录：
  - `loops`：`hobbies.json` 里已开工（`step > 0`）但没做完的项目（名称来自 `hobbies.json` 模板）；
  - `reminders`：`relation.json` 里没完成且还没到期的承诺；
  - `ambient`：`rhythm/state.json` 当前活动 + `now.json` 地点，以及 6 小时内的 `reality.json` 天气；
  - `thread`：今天（日期匹配）的 `her_life.json` 事件/发现与 `today_thread.json` 条目。
  没有可用由头 → `no_anchor`，不调用模型。
- 命中后把真实事实交给 LLM 写一句口播短私聊（最多 80 字），清洗掉引号/换行/前缀。
- `context.send_message(umo, MessageChain([Plain(text=...)]))` 真发送；只有成功才 `mark_sent` 扣额度。模型失败、空回复、发送失败（返回 `False` 或异常）都不扣额度，会记录原因并退避 15 分钟。
- 被挡/失败时不在聊天里报错、不刷屏：原因写进 `proactive/runtime.json`（`last_action`、`last_blocked`、`last_blocked_at`、`last_sent_at`、`last_sent_type`、`last_sent_reason`、`last_error`、`last_error_at`、`failure_count`、`retry_after`），同一原因日志 6 小时内只写一次。去重/额度在 `proactive/state.json`，自动目标在 `proactive/owner_session.json`。

**关掉**：`proactive_enabled=false`（默认）或模板 `enabled=false`，任一关闭都不判定、不调用模型、不发送。

## 纯判定库的用法（自己写宿主时）

```python
from engine.proactive import Proactive
from engine.template import load

templates = load("plugin_data/persona")      # 或你的模板目录
pro = Proactive.from_templates(
    templates,
    store=data_dir,                          # 你的数据目录
    loops_provider=lambda now: [...],        # 四类候选，见下
    reminders_provider=lambda now: [...],
    ambient_provider=lambda now: [...],
    thread_provider=lambda now: [...],
)

hit = pro.evaluate()          # None = 这次不该发；last_blocked 说明原因
if hit:
    ok = await send_to_qq(hit["text"])   # ← 你的发送（插件里由 proactive_service 做）
    if ok:
        pro.mark_sent()                  # ← 发成功了才扣额度
```

**为什么必须调 `mark_sent()`**：`evaluate()` 只记 pending，不扣当天额度。
不回调的话，同一条由头会在 `same_topic_hours` 内被去重挡掉，但额度永不消耗，
你会以为限频坏了。

## 四类候选从哪来

引擎不去猜，候选由宿主给。每类一个函数，返回 dict 或 dict 列表：

```python
{"text": "给模型看的真实由头事实",          # 插件里是交给 LLM 的事实，不是最终消息
 "reason": "为什么现在找",                 # 也用于 24h 去重
 "reason_type": "loops",                   # 哪一类
 "score": 0.7,                             # 可选，低于 min_score 会被过滤
 "topic": "项目 id"}                       # 可选，同话题在窗口内不重复
```

四类的常见来源：

| 类型 | 从哪来 |
|---|---|
| `loops` | 已开工但没做完的长期项目 |
| `reminders` | 还没完成、还没到期的承诺 |
| `ambient` | 当前活动/地点、新鲜天气等此刻的真实状态 |
| `thread` | 今天真实发生过的小事 |

## 模板里能调什么

`templates/persona/proactive.json`：

| 字段 | 作用 |
|---|---|
| `enabled` | 模板开关，随包默认 `true`；仍需插件配置 `proactive_enabled` 总开关 |
| `daily_cap` | 滚动 24 小时最多几条；0 = 全停 |
| `quiet_hours` | `["23:30","08:00"]`，这段一律不判；`[]` 或起止相同 = 关闭 |
| `min_score` | 候选带 `score` 时低于此值跳过 |
| `same_topic_hours` | 同一 `topic` 在窗口内不重复 |

> 「睡着 / 在旁边 / 正在生气就别打扰」由宿主候选逻辑判断：插件的 `proactive_service` 已经判断 `deep`、`with_owner` 与 `sulk`；库本身不做这些。
