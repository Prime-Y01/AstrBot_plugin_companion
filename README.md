# 予其真实 · 伴侣引擎

给 AstrBot 角色加上连续的日常生活。角色会按作息切换活动，体力和心情随时间变化；聊天时，引擎可以把当下状态和相关往事带进回复。当前可安装的版本见 [GitHub 最新发布](https://github.com/Prime-Y01/AstrBot_plugin_companion/releases/latest)。

| 功能 | 装上后能做什么 |
|---|---|
| 作息与身体 | 推进睡眠、吃饭、出门等活动，在面板查看当前活动、体力和当天时间线。 |
| 情绪与关系 | 让聊天触发情绪变化并随时间平复，记录承诺、失约和关系变化。 |
| 爱好与成长 | 跟踪长期兴趣项目，记录第一次完成某件事的日期。 |
| 长期记忆 | 绑定主人后，在私聊中保存明确陈述，回复前按相关度和预算召回；记忆星图用于浏览记录。 |
| 主动消息 | 引擎判断何时适合联系主人；实际发送及其管理页面由另装的主动消息插件提供。 |
| 可视化与模拟 | 查看状态、情绪、成长和记忆星图；通过命令面板调整活动，用隔离模拟和沙箱试跑场景。 |

**已有同类插件？** 安装前先决定同一段对话由哪个插件写记忆、哪个插件向回复注入状态，避免重复记录或两套状态同时影响回复。

- **已用 LivingMemory 或「予其真实 · 独立记忆」**，希望继续由它管理记忆：在本插件配置中关闭 `memory_enabled` 和 `chat_memory`，将 `memory_backend` 设为 `none`。作息、情绪和成长仍可单独使用。
- **已有角色状态插件**，希望继续用它的状态提示：关闭 `state_inject_enabled`。若它已生成兼容的状态文件，可选 `source_mode=external`，将 `external_data_dir` 指向该实例的状态目录供面板读取。
- **已有主动消息插件**：由它统一发送。如果也由它负责判断时机，可以关闭本插件的 `proactive_enabled`。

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

在 **AstrBot 人格设置**中定义角色身份、背景和说话口吻。Companion 的六张表管理显示资料和生活规则，位于 `templates/persona/`。

| 表 | 管什么 |
|---|---|
| `example.json` | 名字、第三人称称呼、性别（**留空=不指定**）、说话风格 |
| `emotion.json` | 有哪几种情绪、多久消、什么话触发、怎么哄 |
| `relation.json` | 什么算承诺、到期没做怎么算、闹几轮、怎么和好 |
| `body.json` | 体力曲线、可选周期模块（**默认关**）、生病、能不能拒绝 |
| `proactive.json` | 除了判定开关/上限/安静时段，还管最低分与同话题窗口 |
| `hobbies.json` | 手里几件事、每件事几步、被打断怎么接着算 |

用法：把 `templates/persona/` 复制到 `plugin_data/persona/` 改那份（优先级更高），重启生效。
字段说明见 [docs/templates.md](docs/templates.md)；主动消息怎么接见 [docs/proactive.md](docs/proactive.md)。

> 别人装同一个插件，改自己的表，长出来的是他自己的角色——**不是这一个**。

## 让角色自己完成一件事

使用默认的 `source_mode=plugin`，保持 `hobbies_enabled` 和 `growth_enabled` 开启并让机器人运行。默认绘画项目分为线稿、上色和收尾，每累计 30 分钟画画推进一步。中断后从已有进度继续，完成时自动写入带角色名和日期的成长记录，面板可查。你也可以编辑爱好模板中的项目名、活动类型、步骤和时长。这里记录的是角色在引擎内的活动进度。

## 选哪些模块（v0.6 新增）

这个包是**可选模块的集合**：不想要的整块关掉，不加载、不判定、面板也不显示。

| 配置项 | 关掉之后 |
|---|---|
| `emotion_enabled` | 不算情绪、不衰减，面板不显示情绪卡 |
| `body_enabled` | 体力不再变化、不算周期和生病 |
| `relation_enabled` | 不记承诺、不判失约、不进入别扭 |
| `hobbies_enabled` | 不推进长期项目、不记连续天数 |
| `growth_enabled` | 不再识别「第一次」里程碑，面板不显示成长卡 |
| `proactive_enabled` | 引擎完全不做主动判定 |
| `panel_enabled` | 不启动面板，`/面板` 提示已关闭 |
| `memory_enabled` | 自动回忆整块关掉：不注入记忆段、不写入 |
| `state_inject_enabled` | 回复前不再注入状态描述 |
| `intimacy_enabled` | 不加亲密语气提示（本来就是关的） |

全部默认开启；想精简就关。关掉不等于卸载——模块代码还在，只是不跑。

### 记忆（默认自带，可关）

v0.7 起**记忆随包内置**，不用另装服务：

| `memory_backend` | 行为 |
|---|---|
| `core`（默认） | 用包内记忆核心：账号专属 SQLite，落在插件数据目录的 `memory/` 下，**不碰 AstrBot 记忆库** |
| `http` | 接外部记忆服务（`memory_url`），给想外接的人 |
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
| `owner_ids` | `""` | 主人 ID，逗号分隔；留空用管理员判断 |
| `chat_events` | `true` | 接 AstrBot 消息事件，主人消息更新状态 |
| `chat_owner_only` | `true` | 只处理主人消息 |
| `chat_private_only` | `true` | 只处理私聊 |
| `chat_memory` | `true` | 主人消息写进记忆导出（本地） |
| `chat_memory_interval` | `120` | 两条聊天记忆的最小间隔（秒） |
| `chat_growth` | `true` | 聊天明确描述已完成的首次经历时记录 |
| `memory_enabled` | `true` | 显示记忆页 |
| `sim_enabled` | `true` | 模拟页；插件已自带 `sim/sim_her.py`，只跑示例数据 |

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
- 不需要 livingmemory，不直连任何记忆库。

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
- 每 `chat_memory_interval` 秒最多写一条 v3 记忆（`你说：…`，截断 160 字）；
- 明确提到角色或双方共同完成的首次经历可记为聊天里程碑。

不调用 LLM、不读群聊、不直连 `livingmemory.db`。记忆文本只存在自己的 `plugin_data`；面板上镜模式会遮。

要接自己的记忆库：按上面 v3 契约写 `exports/memory_export.json` 即可；要接自己的状态引擎：按契约写 `rhythm/state.json` / `mood.json` / `now.json` / `her_life.json`，或直接用 external 模式。

---

## 今日线 / 主动判定（自带、可关、不发消息）

包里自带两个可选适配器。插件本体**不会**主动调用它们，所以默认零副作用：不写状态、不发消息。要接就自己在消息 hook 或心跳里调。

### 今日线 `engine/thread.py`

把想法 / 聊天 / 日记收成一条线：同一句 24 小时内只留一条、最多 40 条、跨天自动清空；跨零点补记旧事（例如 00:05 记 23:55 的事）不会清空当天。状态只写你的数据目录下的 `today_thread.json`（插件里直接传已有的 `self.store`；自己的 bot 传 `Store(你的数据目录)`；省略 `store` 就用包内 `data/`）。

```python
from engine.thread import TodayThread

thread = TodayThread(self.store)               # 插件里用现成的 store
thread.add("event", "做了饭", src="demo")       # 24h 去重；满了丢最旧
thread.recent(5)                               # 最新 5 条，倒序
thread.today_line()                            # 「今天：做了饭、看了一集动画」
```

### 主动判定 `engine/proactive.py`

四类由头都抽象成回调，由宿主注入，模块不 import 任何业务代码：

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

**关掉**：不调就是关；`Proactive(..., enabled=False)`（构造时关是**硬关**，运行时的 config 文件也打不开），或在数据目录写 `proactive/config.json` → `{"enabled": false}`（运行时可改，不用重启）。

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
- `python -m unittest discover -s tests -v`：**40/40 PASS**。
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
- external 模式不启动插件心跳、不写外部状态；只写外部命令队列。
- 没有把私人数据、人格、聊天记录放进仓库；示例数据可删。


---

## 路线图

| 功能 | 状态 |
|---|---|
| **今日线**（想法 / 聊天 / 日记收成一条线） | **已开源**：`engine/thread.py`（24h 去重、最多 40 条、跨天清空） |
| **主动判定**（四类由头 + 限频 + 安静时段） | **已开源**：`engine/proactive.py`；只判定、不发消息，发送由宿主接 |
| 完整作息引擎（一天自动安排、到点睡/醒） | **未开源**。本包是轻量引擎，只做状态与面板 |
| 模拟页「实验」：假时钟 + 隔离运行 + 6 个预设（daily/away3d/reunion/quarrel/sick/preperiod）+ 1/3/7 天 + 可选 seed | **v0.3 已开源** |
| **情绪 / 身体 / 关系 / 爱好 模板化** | **v0.5 已开源**：`engine/emotion.py` `body.py` `relation.py` `hobbies.py`，六张表可调 |
| **记忆接口** | 默认使用内置核心，可另接 HTTP 服务 |
| 情绪三层（L1 短情绪 / L2 心情 / L3 关系） | **未开源**（后续版本） |
| 成长里程碑 | 自带项目完成自动留档，聊天中的首次经历另记来源 |
| 桌面小窗（Windows 悬浮窗） | **未开源**，需读本机数据 |
| 语音（TTS） | 不包含，用你自带的 TTS 插件 |

## License

MIT
