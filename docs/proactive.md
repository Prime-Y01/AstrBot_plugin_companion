# 主动消息：引擎只管判定，发不发你自己定

这个包**不会**替你发消息。它只回答两个问题：

- 现在**该不该**主动说一句？
- 如果该，**说什么**（一句文本 + 一个由头 id）。

发送、失败重试、平台差异，都是宿主的事。

## 三步接入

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
    ok = await send_to_qq(hit["text"])   # ← 你的发送
    if ok:
        pro.mark_sent()                  # ← 发成功了才扣额度
```

**为什么必须调 `mark_sent()`**：`evaluate()` 只记 pending，不扣当天额度。
不回调的话，同一条由头会在 `same_topic_hours` 内被去重挡掉，但额度永不消耗，
你会以为限频坏了。

## 四类候选从哪来

引擎不去猜，候选由你给。每类一个函数，返回 dict 或 dict 列表：

```python
{"text": "你说的那家面馆我查了，周日开",   # 要发给他的话
 "reason": "他提过想吃面",                 # 为什么发（也用于去重）
 "reason_type": "reminders",               # 哪一类
 "score": 0.7,                             # 可选，低于 min_score 会被过滤
 "topic": "面馆"}                          # 可选，同话题在窗口内不重复
```

四类的常见来源：

| 类型 | 从哪来 |
|---|---|
| `loops` | 没说完的话题、悬着的事 |
| `reminders` | 他答应过的事、到点的提醒 |
| `ambient` | 现在正在发生、值得他看一眼的事 |
| `thread` | 今天她刚做完的事 |

## 模板里能调什么

`templates/persona/proactive.json`：

| 字段 | 作用 |
|---|---|
| `enabled` | 总开关，**默认 false** |
| `daily_cap` | 滚动 24 小时最多几条；0 = 全停 |
| `quiet_hours` | `["23:30","08:00"]`，这段一律不判 |
| `min_score` | 候选带 `score` 时低于此值跳过 |
| `same_topic_hours` | 同一 `topic` 在窗口内不重复 |

> 「睡着 / 在旁边 / 正在生气就别打扰」这类判断**不在引擎里**——
> 由你的候选函数自己决定给不给。这样别人可以按自己的人设改，不用改代码。
