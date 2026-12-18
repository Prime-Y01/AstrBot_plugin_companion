# 角色模板（`templates/persona/`）

在 AstrBot 人格设置里定义角色身份、背景和对话口吻。这六张表配置 Companion 面板的显示资料，以及角色的作息、情绪和爱好机制。

## 六张表

| 文件 | 管什么 | 最常改的 |
|---|---|---|
| `example.json` | 名字、称呼代词、年龄、一句话性格、说话风格 | `name` `pronoun` `gender` |
| `emotion.json` | 有哪几种情绪、多久消、什么话触发、怎么哄 | `emotions` `triggers` `soothe` |
| `relation.json` | 什么算承诺、什么算失约、闹几轮、怎么和好 | `promise.match` `sulk.max_rounds` |
| `body.json` | 体力曲线、可选周期模块、生病、拒绝 | `energy` `cycle.enabled` |
| `proactive.json` | 什么时候会主动、一天几次、几点后不打扰、同话题多久不重复 | `enabled` `daily_cap` `quiet_hours` `min_score` `same_topic_hours` |
| `hobbies.json` | 手里几件事、怎么推进、被打断怎么接着算 | `projects` `slots` |

## 放哪、怎么改

1. 先跑一次插件，它会用包里自带的默认模板；
2. 想改，把 `templates/persona/` 整个复制到 `plugin_data/persona/`，改那份；
3. 重启插件（或面板上点「重载模板」）生效。

优先级：`plugin_data/persona/` > 包内 `templates/persona/`。

## 三个原则

1. **只放机制，不放内容**——表里没有任何具体人名、地名、番名；
2. **每张表都能整块关掉**——`cycle.enabled=false` 就没有周期模块，`proactive.enabled=false` 就永不主动；
3. **全部有默认值**——只改想改的，剩下留空也能跑。

## 关键字段

**`pronoun` / `gender`**
`pronoun` 是第三人称称呼，默认 `TA`；填任何词都行（“他”“她”“它”“他她”都可以）。
`gender` 留空表示不指定。两者都只影响显示，不影响数值逻辑。

**`emotion.effects`**
强度增量（0~1），不是百分比。`{"joy": 0.25}` = 开心 +0.25；`soothe.effects` 写负数就是往下压。

**`relation.sulk.max_rounds`**
“对方一开口算一轮”。设 2 = 最多冷两轮，第三句必须下台阶。

**`body.cycle`**
默认 `enabled: false`。要用就把 `enabled` 打开，`active_days` 与 `intensity_curve` 长度要一致。
它是通用模块——叫什么、代表什么，由使用者定义。

**`proactive.send`**
这里**不是发送**。只算“该不该发 + 说哪一句”，宿主自己调发送；
发完回一句 `mark_sent(reason_id)` 才会扣当天额度，不回会被重复推。

## 坏了怎么办

少字段 / 类型不对 / 数组长度不齐 → **回退到默认模板并在日志里告警**，不会静默跑错，也不会拒绝启动。
