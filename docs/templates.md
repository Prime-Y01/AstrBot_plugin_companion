# 角色模板（`templates/persona/`）

在 AstrBot 人格设置里定义角色身份、背景和对话口吻。AstrBot「角色模板」页可改的是下面六张表，里面每个字段都会实际生效；`proactive.json` 控制插件内置的主动私聊（还要在插件配置里打开 `proactive_enabled` 总开关才真正发送）。

## 六张可编辑的表

| 文件 | 管什么 | 最常改的 |
|---|---|---|
| `example.json` | 面板名字、叙述用的第三人称 | `name` `pronoun` |
| `emotion.json` | 有哪几种情绪、多久消、什么话触发、怎么哄 | `emotions` `triggers` `soothe` |
| `relation.json` | 什么算承诺、什么算失约、闹几轮、怎么和好 | `promise.match` `sulk.max_rounds` |
| `body.json` | 完全自定义的活动表（任一活动可定义场景、体力效果）、可选身体状态、周期模块、生病 | `schedule.items` `energy.start` `cycle.enabled` |
| `proactive.json` | 主动私聊的开关、滚动 24h 条数、安静时段、最低分、同话题冷却 | `enabled` `daily_cap` `quiet_hours` `min_score` `same_topic_hours` |
| `hobbies.json` | 长期爱好项目：每个项目绑定到作息表里自己定义的活动 id，以及步骤与每步时长 | `projects` |

## 放哪、怎么改

装好插件后六张表已经自带默认值，开箱即用，不用先复制文件。

**在 AstrBot 里改**：用管理员账号登录 AstrBot WebUI → 插件管理 → 予其真实 · 伴侣引擎 → **角色模板**。六张表分页显示，每个字段下面都有中文说明，可以直接逐项改；点「保存当前表并生效」即可，不用重启。保存前插件会检查字段类型，不合格不会写入；改动前的文件自动备份在插件数据目录的 `persona_backups/<时间>/`。点「恢复当前表默认值」会删掉这份表的自定义版本（同样先备份）。

**批量导入 / 导出**：模板页右上角「导出当前表 JSON」会下载当前这张表的完整 JSON，可以手动编辑或用别的工具批量生成；「导入当前表 JSON」选一个同结构的 JSON 文件，内容会载入当前表的编辑区，检查后点「保存当前表并生效」才会写入。人物、情绪、关系、作息与身体、爱好与成长、主动私聊六张表都支持。地点目前仍是可自定义的文字，不是高德等现实地图。

**导入现实数据（可选，文件在本机解析）**：模板页的「从现实数据导入」支持把用户自己拿到的标准文件载入编辑区，不调用地图或日历服务、不需要任何 Key：

- **日历 `.ics` → 作息表**：读取 VEVENT 的 DTSTART/DTEND、SUMMARY、LOCATION；按选定日期（留空取最早有计时事件的一天）把事件变成当天活动，事件之间和首尾的空档补成 `idle`「未安排」。可以导入手机日历、Google/Outlook 导出的 `.ics`。重复规则、全天、跨日和重叠事件不会自动展开，会跳过并提示；导入会替换整张作息表（未保存前只改编辑区，原配置不动）。导入的活动默认 `energy_per_hour=0`，按需要改体力变化。
- **地点 `.gpx` / `.kml` / `.geojson` / `.csv` → `body.world.places` 地点库**：读取点地标的 name、address/description、district、latitude、longitude；CSV 支持表头 `name,address,district,latitude,longitude`（也识别 名称/地址/区域/纬度/经度 常见别名）。导入与已有地点库合并去重，其他地点和作息表不变。日程的 `location` 或 `map_place` 写成库中某个地点的 `name` 时，当前 `now.json` 的 `place` 会带上它的 address、district、latitude、longitude。
- 文件只在这台机器的插件里解析，限制 2 MB；解析后只载入编辑区，仍要点「保存当前表并生效」才校验、备份并生效。现实地图的可视化仍没有接入。

**手动改也可以**：把自己的版本放到 `plugin_data/astrbot_plugin_companion/persona/`，保留文件名；改完重启插件。页面保存后写入的也是这个目录。

优先级：`plugin_data/astrbot_plugin_companion/persona/` > 包内 `templates/persona/`。

## 三个原则

1. **只放机制，不放内容**——表里没有任何具体人名、地名、番名；
2. **人类身体是可选的**——`body_enabled=false` 就完全不算体力、周期和生病；活动表仍按你定义的名字、场景和时间运行；`cycle.enabled=false` 单独关闭周期；
3. **全部有默认值**——只改想改的，剩下留空也能跑。

## 关键字段

**`pronoun`**
面板叙述用的第三人称，默认 `TA`；填“她”“他”或其他词都行。只影响显示，不影响数值逻辑。角色的性格和说话方式请在 AstrBot 人格设置里改。

**`emotion.effects`**
强度增量（0~1），不是百分比。`{"joy": 0.25}` = 开心 +0.25；`soothe.effects` 写负数就是往下压。

**`relation.sulk.max_rounds`**
“对方一开口算一轮”。设 2 = 最多冷两轮，第三句必须下台阶。

**`body.schedule.items`**

这是角色的活动表，不限定人类：猫可以定义“睡纸箱”“巡客厅”“晒太阳”，机器人可以定义“充电”“巡检”“待机”，纯聊天 bot 可以定义任意数量、任意名字的活动。在「角色模板 → 作息与身体」里逐条改。每一项是一条完整的活动定义：

```json
{
  "start": "13:40", "id": "build", "label": "组装模型",
  "location": "工作台", "away": false,
  "energy_per_hour": -0.02, "energy_on_enter": 0
}
```

字段含义：

- `schedule.enabled`：自动日程开关。填 `false` 就不再自动切换活动，进行中的旧活动会清为空闲；体力、情绪等独立模块仍按各自开关运行。关闭时 `items` 可以留空，开启时至少保留一条。
- `start`：开始时间，24 小时制 `HH:MM`。它从 `start` 一直做到下一项的 `start`；最后一项接到次日第一项。不用填结束时间。
- `id`：活动编号，中文、字母、数字、下划线都行（不要空格），例如「充电」「巡检」。没有内置语义。爱好项目用 `activity_id` 写同一个 id 就会在这个活动累计进度，包括“充电”“巡检”这种自定义活动。
- `label`：显示名，任何语言、任何称呼都行。
- `location`：所在场景/房间名，直接显示在状态面板；`away=false` 表示在默认大地点里的这个房间，`away=true` 表示外出。
- `map_place`：可选，更大的地点或区域名（如基地、学校、商场）。留空时室内用 `world.home_name`，外出用 `location`。
- `energy_per_hour`：在这个时段每小时体力变化；正数恢复、负数消耗、0 不变。只有开启身体模块时才计算。
- `energy_on_enter`：刚进入这个时段时一次性增加的体力，比如吃饭/补给可填 0.15，不需要就填 0。

默认模板只是“人类作息”的一个例子，不是引擎假设：引擎不会因为 `id` 叫 `sleep`、`eat`、`nap`、`draw` 就特殊对待它。开始时间不能重复，至少保留一条，每条都需填全上述字段；保存时校验，心跳下一次按新表走，已经开始的旧活动立即对齐新表。如果不想算体力/周期/生病，在 AstrBot 插件配置把 `body_enabled` 关掉即可，活动表和场景仍然工作。

**`body.world`**

`home_name` 是 `away=false` 时默认的大地点名（默认「家」，可改成基地、工坊、飞船等），`district` 是区域/街区等附加信息（可空）。这两项会写入当前地点信息；日程每条的 `map_place` 可以覆盖该条的大地点名。

**`body.cycle`**
默认 `enabled: false`。要用就把 `enabled` 打开；`intensity_curve` 第几天取第几个数，超出长度取最后一个。`energy_penalty` 在每个活跃日开始时扣一次。它是通用模块——叫什么、代表什么，由使用者定义；完全不用身体模块时可以整块忽略。

**情绪与关系里的列表**
`emotions` 的 `name` 就是情绪标识，触发器和 `effects` 里的键要和它对上；`triggers` 每条要有 `id`、`match` 关键词和 `effects`；`hobbies.projects` 的每个项目都要有 `id`、`activity_id`（对应作息表里某项的 `id`，中文编号也可以直接对上）、`name`、`steps`、`minutes_per_step`。通过页面添加条目时会复制上一条作为模板，记得改掉重复的名字/关键词。

**`proactive.*`（主动私聊）**

- `enabled`：模板自己的开关，随包默认 `true`。还必须在 AstrBot 插件配置里打开 `proactive_enabled`（默认 `false`）总开关；两者任一为 false 都不会判定/调用模型/发送。
- `daily_cap`：滚动 24 小时最多发几条，默认 1；`0` 完全停止。只有真正经 `context.send_message` 发出去才扣额度，模型失败或发送失败不扣。
- `quiet_hours`：`["23:30", "08:00"]` 两行 HH:MM，支持跨午夜；清空两行或起止相同关闭安静时段。这段时间不判定、不调用模型。
- `min_score`：由头最低分，默认 0.55；低于它的候选跳过。当前分值：承诺 0.72～0.86、今天真实小事 0.68、已开工未完成项目 0.58～0.72、当前活动 0.58～0.60、6 小时内的天气 0.56～0.60。
- `same_topic_hours`：同一话题多少小时内不重复，默认 24；`0` 关闭话题去重（同一由头仍另有 24 小时去重）。

目标会话、模型提供商和检查间隔不在模板里，在 AstrBot 插件配置：`proactive_target_umo`（留空自动用主人最近一次私聊 UMO）、`proactive_provider_id`（留空用当前对话模型）、`proactive_check_seconds`（默认 120 秒，最小 10）。

## 坏了怎么办

通过模板页保存时会先检查字段类型和关键格式，不合格的改动不会写入。手动改文件时，文件缺失或读不出来的那部分会回退到默认并记告警，不会拒绝启动。
