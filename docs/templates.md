# 角色模板（`templates/persona/`）

在 AstrBot 人格设置里定义角色身份、背景和对话口吻。AstrBot「角色模板」页可改的是下面五张表，里面每个字段都会实际生效；`proactive.json` 仅留给库接口，插件不会自动调用，所以没有放进编辑器。

## 五张可编辑的表

| 文件 | 管什么 | 最常改的 |
|---|---|---|
| `example.json` | 面板名字、叙述用的第三人称 | `name` `pronoun` |
| `emotion.json` | 有哪几种情绪、多久消、什么话触发、怎么哄 | `emotions` `triggers` `soothe` |
| `relation.json` | 什么算承诺、什么算失约、闹几轮、怎么和好 | `promise.match` `sulk.max_rounds` |
| `body.json` | 每天的作息表、体力曲线、可选周期模块、生病 | `schedule.items` `energy` `cycle.enabled` |
| `hobbies.json` | 长期爱好项目：每个项目的活动类型、步骤与每步时长 | `projects` |

## 放哪、怎么改

装好插件后五张表已经自带默认值，开箱即用，不用先复制文件。

**在 AstrBot 里改**：用管理员账号登录 AstrBot WebUI → 插件管理 → 予其真实 · 伴侣引擎 → **角色模板**。五张表分页显示，每个字段下面都有中文说明，可以直接逐项改；点「保存当前表并生效」即可，不用重启。保存前插件会检查字段类型，不合格不会写入；改动前的文件自动备份在插件数据目录的 `persona_backups/<时间>/`。点「恢复当前表默认值」会删掉这份表的自定义版本（同样先备份）。

**手动改也可以**：把自己的版本放到 `plugin_data/astrbot_plugin_companion/persona/`，保留文件名；改完重启插件。页面保存后写入的也是这个目录。

优先级：`plugin_data/astrbot_plugin_companion/persona/` > 包内 `templates/persona/`。

## 三个原则

1. **只放机制，不放内容**——表里没有任何具体人名、地名、番名；
2. **每张表都能整块关掉**——`cycle.enabled=false` 就没有周期模块，`proactive.enabled=false` 就永不主动；
3. **全部有默认值**——只改想改的，剩下留空也能跑。

## 关键字段

**`pronoun`**
面板叙述用的第三人称，默认 `TA`；填“她”“他”或其他词都行。只影响显示，不影响数值逻辑。角色的性格和说话方式请在 AstrBot 人格设置里改。

**`emotion.effects`**
强度增量（0~1），不是百分比。`{"joy": 0.25}` = 开心 +0.25；`soothe.effects` 写负数就是往下压。

**`relation.sulk.max_rounds`**
“对方一开口算一轮”。设 2 = 最多冷两轮，第三句必须下台阶。

**`body.schedule.items`**

每天的作息表，在「角色模板 → 作息与身体」里逐条改。每一项写三个字段：`start`（开始时间，24 小时制 `HH:MM`）、`id`（活动标识）、`label`（面板上显示的名字）。它从 `start` 一直做到下一项的 `start`；最后一项接到次日第一项，所以把 `23:00` 的「睡觉」放在最后，就会一直睡到第二天第一项的起床时间。不用填结束时间，也不用把一天填满。

```json
{"start": "13:40", "id": "draw", "label": "画画"}
```

常用 `id`：`sleep` 睡觉、`nap` 午睡、`eat` 吃饭、`out` 出门、`study` 看书、`draw` 画画、`watch` 看番、`game` 打游戏、`idle` 发呆。`draw` / `watch` / `study` / `game` 会按 `hobbies.json` 推进对应的爱好项目；换成别的词也能用，只是面板显示为普通室内活动，不推进爱好。开始时间不能重复，至少保留一条；保存时校验，心跳下一次运行按新表走，已经开始的旧活动也会立刻对齐新表。

**`body.cycle`**
默认 `enabled: false`。要用就把 `enabled` 打开，`active_days` 与 `intensity_curve` 长度要一致。
它是通用模块——叫什么、代表什么，由使用者定义。

**情绪与关系里的列表**
`emotions` 的 `name` 就是情绪标识，触发器和 `effects` 里的键要和它对上；`triggers` 每条要有 `match` 关键词和 `effects`；`hobbies.projects` 的每个项目都要有 `id`、`kind`、`name`、`steps`、`minutes_per_step`。通过页面添加条目时会复制上一条作为模板，记得改掉重复的名字/关键词。

## 坏了怎么办

通过模板页保存时会先检查字段类型和关键格式，不合格的改动不会写入。手动改文件时，文件缺失或读不出来的那部分会回退到默认并记告警，不会拒绝启动。
