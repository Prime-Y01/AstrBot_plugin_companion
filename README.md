# 予其真实 · 伴侣引擎

给 AstrBot 角色加上连续的日常生活。角色会按作息切换活动，体力和心情随时间变化；聊天时，引擎可以把当下状态和相关往事带进回复。当前可安装的版本见 [GitHub 最新发布](https://github.com/Prime-Y01/AstrBot_plugin_companion/releases/latest)。

| 功能 | 装上后能做什么 |
|---|---|
| 作息与身体 | 推进睡眠、吃饭、出门等活动，在面板查看当前活动、体力和当天时间线。 |
| 情绪与关系 | 让聊天触发情绪变化并随时间平复，记录承诺、失约和关系变化。 |
| 爱好与成长 | 跟踪长期兴趣项目，记录第一次完成某件事的日期。 |
| 长期记忆 | 绑定主人后，在私聊中保存明确陈述，回复前按相关度和预算召回；记忆星图用于浏览记录。 |
| 可视化与模拟 | 查看状态、情绪、成长和记忆星图；通过命令面板调整活动，用隔离模拟和沙箱试跑场景。 |
| 主动私聊（默认关） | 打开 `proactive_enabled` 后，从真实状态/日程/未完成的事抽由头，让模型写一句短私聊，经 AstrBot 发给主人；条数、安静时段等在模板里配。 |

**已有同类插件？** 安装前先决定同一段对话由哪个插件写记忆、哪个插件向回复注入状态，避免重复记录或两套状态同时影响回复。

- **已有任何记忆插件在处理记忆**（自己写的、社区的都可以），希望继续由它管理：在本插件配置中关闭 `memory_enabled` 和 `chat_memory`，将 `memory_backend` 设为 `none`。作息、情绪和成长仍可单独使用。
- **已有角色状态插件**，希望继续用它的状态提示：关闭 `state_inject_enabled`。若它已生成兼容的状态文件，可选 `source_mode=external`，将 `external_data_dir` 指向该实例的状态目录供面板读取。
- **已有主动消息插件**：本插件的主动私聊默认关闭；想继续让别的插件负责主动发消息，保持 `proactive_enabled=false` 即可，也可以关掉 `proactive.json` 的 `enabled`。

![面板示例](https://raw.githubusercontent.com/Prime-Y01/AstrBot_plugin_companion/master/docs/demo_main.png)

![记忆星图示例](https://raw.githubusercontent.com/Prime-Y01/AstrBot_plugin_companion/master/docs/demo_memory.png)


> 这是可安装的**通用版**，不是把某一位的私人记忆、人格和聊天记录直接打包。示例数据是虚构的；聊天写入也只存在你自己的插件数据目录。

---

## 安装

### 从 GitHub Release 安装（推荐）

1. 打开 [Releases](https://github.com/Prime-Y01/AstrBot_plugin_companion/releases)，下载最新的
   该版本的插件 ZIP 安装包（不用解压）。
2. 打开 AstrBot WebUI 的插件页（不同版本叫「插件管理 / 插件市场」）→ 上传安装，选这个 zip。
3. 启用插件；首次启动会写入示例数据。
4. 在插件配置里改端口、名字；默认：
   - 面板：`http://127.0.0.1:8766`（开源默认；**被占用会自动往后找，实际端口看启动日志或 `/面板` 回复**）
   - 心跳：60 秒
   - 示例数据：开
5. 也可以对 bot 发 `/面板`（仅管理员）拿地址。

### 手动放文件夹

1. 把整个 `astrbot_plugin_companion/` 放进：

```
AstrBot/data/plugins/astrbot_plugin_companion/
```

2. 重启 AstrBot（或在插件管理里重载）。
3. 其余配置同上。

插件数据在：

```
AstrBot/data/plugin_data/astrbot_plugin_companion/
```

卸载/重置：停 bot，删掉这个数据目录即可。**不要**删 AstrBot 的 `data/` 或记忆库。

---

## 角色模板（v0.5 新增）

在 **AstrBot 人格设置**中定义角色身份、背景和说话口吻。Companion 的六张可编辑模板管理面板显示资料、作息、情绪、关系、爱好和主动私聊，位于 `templates/persona/`。

| 表 | 管什么 |
|---|---|
| `example.json` | 面板显示的名字、叙述用的第三人称称呼 |
| `emotion.json` | 有哪几种情绪、多久消、什么话触发、怎么哄 |
| `relation.json` | 什么算承诺、到期没做怎么算、闹几轮、怎么和好 |
| `body.json` | 完全自定义的活动表（任意名称、场景、每小时/进入时的体力变化）、可选身体模块、周期、生病 |
| `proactive.json` | 主动私聊模板：开关、滚动 24h 条数、安静时段、最低分、同话题冷却 |
| `hobbies.json` | 长期项目：绑定哪个自定义活动 id、名字、步骤与每步累计时长 |

默认模板随包发布，装上就能用。想改字段，用管理员账号在 AstrBot WebUI 打开本插件的「角色模板」页逐项修改，也可以按表导入/导出 JSON 文件批量编辑；还能从用户自己的 `.ics` 日历导入日程、从 `.gpx/.kml/.geojson/.csv` 导入地点库（本机解析，不绑定也不调用任何地图/日历服务）。保存时自动校验、备份并立即生效。
字段说明见 [docs/templates.md](docs/templates.md)。`proactive.json` 是内置主动私聊的节奏配置（还要在插件配置里打开 `proactive_enabled` 总开关，详见下文「主动私聊」）。

> 别人装同一个插件，改自己的表，长出来的是他自己的角色——**不是这一个**。

## 让角色自己完成一件事

使用默认的 `source_mode=plugin`，保持 `hobbies_enabled` 和 `growth_enabled` 开启并让机器人运行。默认绘画项目分为线稿、上色和收尾，每累计 30 分钟画画推进一步。中断后从已有进度继续，完成时自动写入带角色名和日期的成长记录，面板可查。你也可以编辑爱好模板中的项目名、绑定的活动 id、步骤和时长。这里记录的是角色在引擎内的活动进度。

## 选哪些模块（v0.6 新增）

这个包是**可选模块的集合**：不想要的整块关掉，不加载、不判定、面板也不显示。

| 配置项 | 关掉之后 |
|---|---|
| `emotion_enabled` | 不算情绪、不衰减，面板不显示情绪卡 |
| `body_enabled` | 体力不再变化、不算周期和生病 |
| `relation_enabled` | 不记承诺、不判失约、不进入别扭 |
| `hobbies_enabled` | 不推进长期项目、不生成项目完成里程碑 |
| `growth_enabled` | 不再识别「第一次」里程碑，面板不显示成长卡 |
| `panel_enabled` | 不启动面板，`/面板` 提示已关闭 |
| `memory_enabled` | 自动回忆整块关掉：不注入记忆段、不写入 |
| `state_inject_enabled` | 回复前不再注入状态描述 |
| `intimacy_enabled` | 不加亲密语气提示（本来就是关的） |
| `proactive_enabled` | 不启动主动私聊循环：不判定、不调用模型、不发送（默认就是关的） |

除 `proactive_enabled`、`intimacy_enabled` 默认关闭外，其余默认开启；想精简就关。关掉不等于卸载——模块代码还在，只是不跑。

### 记忆（默认自带，可关）

记忆随包内置，不用另装服务；当前只实现内置 `core` 和关闭 `none`，没有 HTTP 记忆客户端。

| `memory_backend` | 行为 |
|---|---|
| `core`（默认） | 用包内记忆核心：账号专属 SQLite，落在插件数据目录的 `memory/` 下，**不碰 AstrBot 记忆库** |
| `none` | 完全关闭 |

- 星图区分示例数据和已绑定账号的真实记忆。
- 检索是 SQLite FTS5 + BM25；装了 `faiss` + `numpy` 才启用向量检索，**没装就纯关键词，不崩**；
- `memory_enabled = false` 时整块关掉，不建库、不写入。

详见 [docs/memory.md](docs/memory.md)。

## 回复前的状态注入（v0.7.1 新增）

插件在本次模型请求中附加**一句临时状态描述**，供 AstrBot 人格生成回复。

```
（角色此刻的状态，仅供参考：看书；有点累；心情不错；还有点开心。）
```

规则：

- **只写事实，不写台词**——说什么由她自己的人设 prompt 决定；
- **不含数字**（不写「体力 74%」），只给「有点累」这种定性词；
- 受模块开关控制：关掉 `body_enabled` 就少了体力那句，关掉 `emotion_enabled` 就少了心情那句；
- 总开关 `state_inject_enabled`（默认开）；
- 状态放入 `extra_user_content_parts`，原有人格提示继续生效。

## 亲密语气（可选，默认关）

`intimacy_enabled`（默认 `false`）开启后，只有**同时满足**才追加一句语气提示：

1. 开关开着；2. 发送者是主人；3. 私聊；4. **他这一句本身是亲近话题**（想你 / 抱抱 / 喜欢你…）。

- 普通话题（在吗 / 吃了吗 / 今天干嘛）**不加**，按原话题回；
- 说「不要 / 别 / 停」→ 立刻不加，并把状态清零；
- 群聊、非主人、关掉 → 完全不注入；
- 提示里**没有任何数值**，也不含他的原话；措辞由 `sensitivity` 决定远近，
  **单靠 desire 不会升级**；
- 不会出现在面板、日志、导出记忆里（`intimacy.json` 只有本插件自己读）；
- 不改变插件愿意聊什么，也不越过平台/模型自身的设置。

> 主人判定：配了 `owner_ids` 就按名单；**没配时只认 AstrBot 的管理员身份**，判不出来一律当「不是主人」。

## 自动回忆（v0.8 新增，默认开）

记忆不再只是星图：**回复前会自己想起相关的事，回复后会自动记一条。**

- **召回**：状态段之后追加一段「相关记忆（历史记录）」，带编号、来源和时间；
  预算 `memory_budget_tokens`（按字符计，默认 256、硬上限 800），超出截短末条；
- **写入**：**只从主人私聊**、只取一条陈述（事实/偏好/计划），按「会话 + 平台消息 ID」去重；
  **群聊、非主人、无消息 ID 一律不写**；
- **关掉**：`memory_enabled = false` → 请求里**一个记忆段都不会出现**，也不再写入；
- **异常**：记忆库出问题只返回空，不阻塞回复；
- 打开「记忆星图」可核对绑定账号尾号、记录来源和最近写入时间。

> 在 AstrBot WebUI 的插件管理中打开本插件配置，将 `owner_ids` 填为一个平台账号 ID，保存并重载。自动记忆只在单主人绑定时启用。升级的原库没有主人标记，确认归属后填写 `legacy_memory_owner_id`。

### 语义召回（可选，默认词面）

默认只用词面（FTS5 + BM25），**不联网**。想要语义召回，配下面四项：

| 配置 | 作用 |
|---|---|
| `memory_embedding_url` | 嵌入服务地址，如 `http://127.0.0.1:8790/v1/embeddings` |
| `memory_embedding_cache` | 本地缓存文件（JSON：文本 → 向量）；只填它 = 只用缓存，**不发任何文本** |
| `memory_embedding_model` | 默认 `BAAI/bge-m3` |
| `memory_semantic_min_score` | 语义命中下限，默认 0.70 |

令牌**只走环境变量** `COMPANION_MEMORY_EMBED_TOKEN`，不写进配置、不进仓库。

> **不设令牌 / 不配地址 / 不配缓存 → 语义静默关闭**，只用词面召回，不会报错。

迁移过来的旧库要一次性回补向量，用插件里的：
`store.semantic.backfill(batch_size=64)`（或 `memory` 包的 `backfill_fact_vectors`）。


## 配置

| 键 | 默认 | 说明 |
|---|---|---|
| `enabled` | `true` | 启用面板与心跳 |
| `demo_mode` | `true` | 首次启动写示例数据；关掉则空白状态 |
| `port` | `8766` | 只监听 `127.0.0.1`；被占用会自动往后找 |
| `persona_name` | 读模板 | 面板上的名字（旧键 `her_name` 仍兼容） |
| `owner_name` | `你` | 主人称呼 |
| `title` | `予其真实` | 面板标题 |
| `heartbeat_seconds` | `60` | 推进作息 / 消费命令的间隔 |
| `data_dir` | `""` | 状态目录；留空用 plugin_data，或环境变量 `COMPANION_DATA_DIR` |
| `runtime_dir` | `""` | 缓存/日志/配置目录；留空用 plugin_data，或 `COMPANION_RUNTIME_DIR` |
| `source_mode` | `plugin` | `plugin` = 插件自带引擎（B）；`external` = 读外部状态目录（A） |
| `external_data_dir` | `""` | external 模式的状态目录；或环境变量 `COMPANION_EXTERNAL_DATA_DIR` |
| `owner_ids` | `""` | 内置记忆绑定的主人平台账号 ID；只填一个，留空或多个会暂停内置记忆 |
| `chat_events` | `true` | 接 AstrBot 消息事件，主人消息更新状态 |
| `chat_owner_only` | `true` | 只处理主人消息 |
| `chat_private_only` | `true` | 只处理私聊 |
| `chat_memory` | `true` | 回复后从主人私聊提取并保存明确陈述（关掉只停写入） |
| `chat_growth` | `true` | 聊天明确描述已完成的首次经历时记录 |
| `memory_enabled` | `true` | 内置记忆总开关（相关时召回 + 回复后写入） |
| `sim_enabled` | `true` | 模拟页；插件已自带 `sim/sim_her.py`，只跑示例数据 |
| `proactive_enabled` | `false` | 主动私聊总开关（默认关）。打开后才按 `proactive.json` 与真实状态主动发私聊 |
| `proactive_target_umo` | `""` | 目标私聊 UMO；留空自动用主人最近一次私聊（自动记住），也可手填 `平台实例ID:FriendMessage:会话ID` |
| `proactive_provider_id` | `""` | 写主动私聊用的模型提供商 ID；留空用 AstrBot 对目标会话的当前对话模型 |
| `proactive_check_seconds` | `120` | 主动私聊检查间隔（秒，最小 10）；一天最多几条由模板 `daily_cap` 决定 |

### 模拟页（自检 / 实验）

模拟页有两个 tab：**自检**（验证没崩，只看 PASS/FAIL）和**实验**（快进 1/3/7 天、选预设、可选 seed，跑完给报告）。下面这节说自检的三个场景；实验用 `sandbox/` 那套，见 `sandbox/README.md`。

### 自检场景

默认开启；需要隐藏时把 `sim_enabled` 设为 false。自检里是这几组固定场景：

- `full`：插件引擎自检
- `weather_matrix`：5 档天气 × 身体
- `outing_day`：示例商场 / 示例公园一日
- `custom_outing`：自定义地点/地址/路线/天气/场景

只使用插件示例数据和临时目录，不读生产 `data/`；三个场景都是引擎自检与示例出门。

#### 自定义出门

| 字段 | 默认 | 说明 |
|---|---|---|
| `place_name` | 自定义商场 | 显示地点名 |
| `address` | 自定义路9号 | 显示地址；不做真实地理编码 |
| `district` | 示例区 | 区/县 |
| `station` | 自定义站 | 地铁站名 |
| `line` | 9号线 | 线路名 |
| `location` | `121.400000,31.200000` | 经纬度，格式 `lng,lat` |
| `route_minutes` | 18 | 1–45；手动填，不调地图 |
| `fare` | 3 | 0–100；手动填 |
| `weather_text` | 多云 | 任意展示文本 |
| `scene_name` | 中庭 | 任意场景名 |
| `mood / pain / energy` | .75 / .1 / .7 | 0–1 |
| `seed` | 42 | 可复现随机 |

示例：打开 `http://127.0.0.1:<实际端口>/?view=sim&scenario=custom_outing`，填写后点“开始模拟”。

> 地址、路线、票价都是**模拟输入**，不会请求高德/地图，也不会读写生产 `data/`。

一条命令跑同一个场景：

```powershell
python demo_custom.py
```

实际输出：[docs/demo_sim_custom.txt](docs/demo_sim_custom.txt)

---

## 沙箱

插件自带一个可独立运行的 N 天沙箱：假时钟把 3 天压成几秒，只跑自带 `engine/`，
可选喂一份主人剧本，输出作息切换、情绪变化和逐条 PASS / 差异 / 未判。

```powershell
python sandbox/run.py --days 3
python sandbox/run.py --days 1 --no-script
python sandbox/run.py --days 3 --script sandbox/scripts/demo.json
python sandbox/run.py --days 3 --step-minutes 30 --keep
```

- 数据默认写入 `tempfile.mkdtemp()` 临时目录，跑完删除；`--keep` 才保留。
- 不调 LLM、不联网、不读写宿主的 `data/`；报告固定 `isolated: true` /
  `prod_data_unchanged: true`。
- 它测的是「状态怎么变」，不是「话说得好不好听」；剧本格式、报告字段和边界见
  [sandbox/README.md](sandbox/README.md)。

---

## 两种模式

### plugin（默认，B）

插件自己在 `plugin_data/astrbot_plugin_companion` 里维护状态：

- 心跳推进作息、消费命令；
- 主人私聊（默认只私聊、只主人）更新活动/心情/今天/情绪；
- 同一条消息按间隔写一条 v3 记忆；含「第一次」时写成长；
- 不需要其他记忆插件，也不直连它的记忆库。

### 路径解析

所有路径统一按：

```
配置 > 环境变量 > 默认 plugin_data
```

- 状态：`data_dir` > `COMPANION_DATA_DIR` > `StarTools.get_data_dir("astrbot_plugin_companion")`
- 缓存/日志/配置：`runtime_dir` > `COMPANION_RUNTIME_DIR` > plugin_data
- external：`external_data_dir` > `COMPANION_EXTERNAL_DATA_DIR` > 无（无效则回退 plugin 模式）
- 相对路径相对于 plugin_data 解析；包里没有盘符或绝对路径。

### external（A：接你已有的 bot）

```json
{
  "source_mode": "external",
  "external_data_dir": "<你的 bot 数据目录>"
}
```

- 面板只读外部状态（`rhythm/state.json`、`mood.json`、`now.json`、`her_life.json`、`exports/memory_export.json` 等）；
- 不启动插件心跳、不写外部状态，避免双写；
- 命令仍写到外部 `ui_commands/`，由你现有 bot 的心跳消费；
- 面板缓存/日志/配置放在插件自己的 `plugin_data`，不污染外部 `data/`。

---

## 命令

面板「命令」只写：

```
data/ui_commands/<id>.json   {"id":"panel-...","cmd":"praise","at":1794...}
```

心跳读取后执行，移到 `data/ui_commands/done/<id>.json`，带 `status` / `handled_at`。

白名单：

`sleep / wake / eat / water / out / praise / quiet`

- `sleep` 480 分钟；`wake` 30 分钟；`eat` 40 分钟；`out` 90 分钟；`quiet` 15 分钟；
- `water` 心情 +0.02；`praise` 心情 +0.05；
- 10 分钟内有效；未知 / 过期丢弃；不重试。

---

## 数据契约（可选接入）

状态都在插件数据目录，面板只读：

```
rhythm/state.json       活动：activity{id,label,started,expected_end}, history[]
rhythm/body.json        phase/day/period/energy/pain/libido
mood.json               value, baseline, ts
now.json                place, room
wardrobe.json           current{occasion,outer,inner,accessories}
reality.json            weather{text}
emotion/emotion.json    e{name:{i,t,cause,n}}
emotion/shadow.jsonl    24h 事件：ts,kind,cause,i,e{}
growth/growth.db        milestones(ts,text,key,kind,source,created,status)
her_life.json           date, events[], discovery
today_thread.json       day, items[]（可选；engine/thread.py 写，面板只读）
exports/memory_export.json
```

记忆导出按面板的 v3 格式：

```json
{
  "version": 3,
  "generated_at": "2026-01-01T12:00:00+08:00",
  "items": [
    {
      "id": 1,
      "text": "……",
      "kind": "事件",
      "tags": ["日常"],
      "created_at": "2026-01-01T12:05:00+08:00",
      "event_at": "2026-01-01T11:58:00+08:00",
      "event_date": "2026-01-01",
      "event_precision": "datetime",
      "refs": {
        "source_time_start": "2026-01-01T11:58:00+08:00",
        "source_time_end": "2026-01-01T11:58:00+08:00",
        "pinned": false
      }
    }
  ],
  "stats": {"total": 1}
}
```

面板优先用 `refs.source_time_end` 作为「对话时间」，详情同时显示「对话 / 记于」；`event_at` 仅在 ±1 天内作「标注」。这样不会把批量写入时间当成发生时间。

---

## 聊天 → 状态 / 记忆（B）

插件默认监听 AstrBot 消息事件（`chat_events`），只处理**主人私聊**：

- 活动切到「陪你聊天」10 分钟；
- 心情按关键词轻微变化；
- `her_life.json` 加一条「和你说了一会儿话」；
- `emotion/shadow.jsonl` 加一个对话事件；
- 由内置记忆模块从主人私聊里提取明确陈述并保存；
- 明确提到角色或双方共同完成的首次经历可记为聊天里程碑。

不调用 LLM、不读群聊、不直连其他插件的记忆库。记忆文本只存在自己的 `plugin_data`；面板上镜模式会遮。

要接自己的记忆库：按上面 v3 契约写 `exports/memory_export.json` 即可；要接自己的状态引擎：按契约写 `rhythm/state.json` / `mood.json` / `now.json` / `her_life.json`，或直接用 external 模式。

---

## 主动私聊：真的会发（默认关）与今日线

### 主动私聊怎么开

主动私聊是插件自带功能，**不需要另装主动消息插件**。它只发私聊，默认关闭：

1. 在 AstrBot 插件配置打开 `proactive_enabled`（默认 `false`），保存并重载插件。
2. 目标会话：`proactive_target_umo` 留空即可。插件会自动记住主人在主人私聊里最近一次发消息的 UMO，保存在数据目录 `proactive/owner_session.json`，重启后仍有效，发送时不需要事件上下文。要固定发给别的私聊会话，就填 `平台实例ID:FriendMessage:会话ID`（如 `aiocqhttp:FriendMessage:123456`）；手填优先。只接受私聊 `FriendMessage`，群聊或格式不对只记录 `invalid_target`，不会发到群里。
3. 写消息的模型：`proactive_provider_id` 留空时用 AstrBot 对目标会话的当前聊天 Provider（优先 `get_using_provider_async(umo=...)`）；也可以填指定的提供商 ID。
4. 节奏在「角色模板 → 主动私聊」（`templates/persona/proactive.json`，第六张可编辑表）里改：`enabled`（随包默认 `true`，仍需上面的总开关）、`daily_cap`（滚动 24 小时最多几条，默认 1，0=全停）、`quiet_hours`（默认 23:30–08:00；清空两行或起止相同可关闭安静时段）、`min_score`（默认 0.55）、`same_topic_hours`（默认 24）。保存后下一次检查即按新值，无需重启。
5. `proactive_check_seconds`（默认 120，最小 10）决定多久检查一次；`external` 只读模式不会发送。

每次检查由 `engine/proactive_service.py` 完成：

- **闸门**：总开关 → 目标会话（没有/不是私聊）→ 失败退避（15 分钟）→ 模板开关 / 安静时段 / 24 小时额度。正在闹别扭、正在和你聊天（`with_owner`）或处于深度休息（`deep`）时也不打扰。被挡时只在 `proactive/runtime.json` 记下 `last_blocked` 原因并按原因限频写一条日志，不发消息、不调用模型、不在聊天里报错。
- **由头只取真实状态**（不是让模型凭空想）：
  - `loops`：`hobbies.json` 里已开工（`step > 0`）但还没做完的项目，项目名来自 `hobbies.json` 模板；
  - `reminders`：`relation.json` 里还没完成、也还没到期的承诺；
  - `ambient`：`rhythm/state.json` 的当前活动 + `now.json` 的地点；6 小时内的 `reality.json` 天气记录；
  - `thread`：今天的 `her_life.json` 事件/发现与 `today_thread.json` 条目。
  没有可用由头 → `no_anchor`，不会调用模型。
- **让模型写一句**：把真实情况和由头类型交给 AstrBot 的聊天模型（附带 AstrBot 人格设定，读不到就用中性提示），要求只写一句口播短私聊、不要编造未给出的细节；回复清洗为单行、最多 80 字，空回复算失败。
- **真发送**：`context.send_message(umo, MessageChain([Plain(text=...)]))`（异步）。返回 `False` 或抛异常都算发送失败。**只有真正发出去才 `mark_sent` 扣 24 小时额度**；模型不可用/异常、空回复、发送失败都只记录 `last_error`、`failure_count`、`retry_after` 并退避 15 分钟，不扣额度。
- **记录在哪**：`proactive/runtime.json`（最近检查、`last_action`、`last_blocked`/`last_blocked_at`、`last_sent_at`/`last_sent_type`/`last_sent_reason`、`last_error`/`last_error_at`、`failure_count`、`retry_after`）、`proactive/state.json`（pending/sent，去重与额度）、`proactive/owner_session.json`（自动目标）。同一原因的日志 6 小时内只写一次。

**关掉**：`proactive_enabled=false`（默认）或把模板 `enabled` 设为 `false`；任一关闭都不判定、不调用模型、不发送。兼容旧的运行时覆盖文件：数据目录里的 `proactive/config.json` 若存在，仍可覆盖引擎的 `enabled` / `daily_cap` / `quiet`。

### 今日线 `engine/thread.py`

把想法 / 聊天 / 日记收成一条线：同一句 24 小时内只留一条、最多 40 条、跨天自动清空；跨零点补记旧事（例如 00:05 记 23:55 的事）不会清空当天。状态只写你的数据目录下的 `today_thread.json`（插件里直接传已有的 `self.store`；自己的 bot 传 `Store(你的数据目录)`；省略 `store` 就用包内 `data/`）。

```python
from engine.thread import TodayThread

thread = TodayThread(self.store)               # 插件里用现成的 store
thread.add("event", "做了饭", src="demo")       # 24h 去重；满了丢最旧
thread.recent(5)                               # 最新 5 条，倒序
thread.today_line()                            # 「今天：做了饭、看了一集动画」
```

### 主动判定库 `engine/proactive.py`（插件已经内置调用）

插件的 `engine/proactive_service.py` 就是调用它的宿主：把上面的真实状态整理成四类候选、调 `evaluate()` 选由头，再调 LLM 和 `context.send_message`。`engine/proactive.py` 本身仍是纯判定库（不 import 业务、不发消息），四类由头都抽象成回调：

| 回调 | 由头 |
|---|---|
| `loops_provider(now)` | 没做完 / 没说完的事 |
| `reminders_provider(now)` | 答应过、到点的事 |
| `ambient_provider(now)` | 此刻能感知的具体事实（天气、时间……） |
| `thread_provider(now)` | 今天做过的事 |

回调返回 `{"text": "...", "reason": "..."}`、它们的列表、或一个字符串；`reason` 用于去重（缺省取 text 前 40 字）。限频：滚动 24 小时最多 `daily_cap` 条（默认 1）、同一个 `reason` 24 小时不重复、`quiet` 安静时段不判。`evaluate()` 只返回 `{"reason_type", "reason", "text"}` 或 `None`，**不发送**——发不发、走哪条通道由宿主决定。命中后只记一条 **pending**，不占额度；宿主真正发出后要调 `decider.mark_sent()`，这时才扣 24h 额度并锁定该由头；没发就不扣，但同一个由头在 pending 有效期内不会重复返回。

```python
from engine.proactive import Proactive

decider = Proactive(self.store, loops_provider=my_loops, quiet=(23.5, 8.0))
hit = decider.evaluate()                       # {"reason_type","reason","text"} 或 None
if hit:
    await send(hit["text"])                    # 发送在宿主
    decider.mark_sent()                        # 真发出去后才扣额度
```

**库接口的关掉**：不调就是关；`Proactive(..., enabled=False)`（构造时关是**硬关**，运行时的 config 文件也打不开），或在数据目录写 `proactive/config.json` → `{"enabled": false}`（运行时可改，不用重启）。

---

## 目录

```
main.py                 AstrBot 插件入口（面板 + 心跳 + 聊天 hook）
panel/server.py         只读面板 HTTP 服务
panel/static/           前端（无依赖、无 CDN）
engine/seed.py          示例/空白数据
engine/tick.py          时间推进
engine/commands.py      命令消费
engine/chat.py          聊天 -> 状态/记忆
engine/memory.py        v3 记忆导出适配器
engine/growth.py        「第一次」里程碑
engine/thread.py        今日主线（24h 去重、最多 40 条、跨天清空）
engine/proactive.py     主动判定（四类由头 + 限频；只判定、不发送）
engine/proactive_service.py  主动私聊服务（真实状态由头 -> LLM 一句话 -> context.send_message 真发送）
engine/store.py         原子读写
engine/clock.py         DSH_NOW 假时钟
sim/sim_her.py          便携隔离模拟（示例地点 + 临时目录）
sandbox/                可开源 N 天沙箱（示例引擎 + 剧本 + 报告）
tests/                  无依赖测试
```

---

## 验证

- AstrBot **4.29.3** 真实 `astrbot.api` 加载 `CompanionPlugin`：面板返回 200、名字生效、`terminate` 干净（临时数据目录）。
- 真实 API 下跑聊天 hook：主人私聊 → 活动「陪你聊天」、记忆 30 → 31、面板同步。
- 真实 API 下跑 external 模式：面板读外部状态、插件心跳为空、外部状态无新增写入。
- `python -m unittest discover -s tests -v`：含 `test_proactive*.py` 新增的主动私聊测试；这些测试只用 fake context / fake provider，**不会发真实 QQ 消息**，覆盖开关、目标、安静时段、额度、真实由头、模型/发送失败与模板热改。
- 包内不包含本机盘符路径、私人名字或真实记忆；示例数据是虚构的。
- 路径审计：[docs/PORTABILITY.md](docs/PORTABILITY.md)（盘符 0、绝对路径 0）。

---

## 开发

```powershell
# 生成示例数据并跑面板
python -c "from engine.seed import seed; seed('demo_data', demo=True)"
python panel\server.py --data-dir demo_data --port 8780

# 或一键 demo
python demo.py

# 可开源沙箱：3 天，报告里 prod_changed 必须是 []
python sandbox/run.py --days 3

# 测试
python -m unittest discover -s tests -v
```

面板进程只读状态，只写 `ui_commands/` 和面板缓存；插件引擎负责状态。默认只监听 `127.0.0.1`，没有登录，**不要**把它暴露到公网。

Internal docs under docs/ must never be shipped in this package.

---

## 边界

- Windows / Linux 都可以跑；插件用 `sys.executable` 起面板，Windows 下隐藏控制台。
- 模拟页默认开启；插件自带 `sim/sim_her.py`，只使用示例地点和临时目录，不读生产 `data/`。需要隐藏时把 `sim_enabled` 设为 false。
- 记忆页的编辑/删除默认关闭（没有记忆库消费者），只读展示。
- 聊天 hook 默认只主人私聊；群聊、非管理员不写状态/记忆。
- 主动私聊默认关闭；打开后只发 `FriendMessage` 私聊 UMO，不读主人聊天原文当素材，由头只来自本地状态/日程/未完成事/承诺，模型只负责把它写成一句话；external 模式不发送。
- external 模式不启动插件心跳、不写外部状态；只写外部命令队列。
- 没有把私人数据、人格、聊天记录放进仓库；示例数据可删。


---

## 路线图

| 功能 | 状态 |
|---|---|
| **今日线**（想法 / 聊天 / 日记收成一条线） | **已开源**：`engine/thread.py`（24h 去重、最多 40 条、跨天清空） |
| **主动私聊**（真实状态由头 + LLM 一句话 + 真发送 + 模板限频/安静时段） | **已开源并内置**：`engine/proactive.py` + `engine/proactive_service.py`，经 `context.send_message` 真发送；默认关，配置项与 `proactive.json` 均生效 |
| 完全自定义的活动表（不假设人类；到点自动切换） | **已开源**：在「角色模板 → 作息与身体」改 `body.schedule`，每个活动自带场景、体力变化；可按任意活动 id 绑定爱好 |
| 模拟页「实验」：假时钟 + 隔离运行 + 6 个预设（daily/away3d/reunion/quarrel/sick/preperiod）+ 1/3/7 天 + 可选 seed | **v0.3 已开源** |
| **作息 / 情绪 / 关系 / 爱好 / 主动私聊模板化** | **已开源**：在 AstrBot「角色模板」页改六张实际生效的表（含 `body.schedule` 与 `proactive.json`） |
| **记忆接口** | 默认使用内置核心；当前不提供 HTTP 客户端 |
| 情绪三层（L1 短情绪 / L2 心情 / L3 关系） | **未开源**（后续版本） |
| 成长里程碑 | 自带项目完成自动留档，聊天中的首次经历另记来源 |
| 桌面小窗（Windows 悬浮窗） | **未开源**，需读本机数据 |
| 语音（TTS） | 不包含，用你自带的 TTS 插件 |

## License

MIT
