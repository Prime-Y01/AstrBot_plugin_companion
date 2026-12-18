# Companion Sandbox

一个**独立、可开源**的时间沙箱：用插件自带的 `engine/` 在临时目录里造一份示例世界，
按假时钟推进 N 天，可选喂一份「主人剧本」，最后输出一份可复现的报告。

它只依赖本包：不 import 宿主的 `scripts/`，不读写宿主的 `data/`，不碰
任何记忆插件或记忆库，不调 LLM、不联网、不发 QQ。

## 它是什么

- **快进**：3 天压缩成几秒，看作息怎么切、心情怎么漂、剧本每句有没有效果。
- **可断言**：剧本每条 `expect` 给出 `PASS` / `差异` / `未判`，不是只看一段文字。
- **可复现**：固定 `start` + `seed` 后，同一个实验的报告**逐字段相同**（连 `run_id`
  和临时目录都一样）；不调 LLM，只跑状态机。
- **可改条件**：`profile` 改初始状态，`timeline` 用 `set` 直接干预，`observe` 选要看
  什么，`--preset` 一键换场景。

## 怎么跑

在插件根目录执行：

```bash
python sandbox/run.py --days 3
python sandbox/run.py --preset quarrel --days 1
python sandbox/run.py --preset away3d --days 3
python sandbox/run.py --profile me.json --timeline me.json --seed 42 \
    --observe activity,emotion,desire,memory_count
python sandbox/run.py --days 3 --json
python sandbox/run.py --days 3 --script sandbox/scripts/demo.json
python sandbox/run.py --days 1 --no-script
python sandbox/run.py --days 7 --step-minutes 30 --keep
```

数据默认写入插件目录下的 `sandbox_tmp/`（`sandbox_tmp/companion_sandbox_*/data`），跑完删除；
`--keep` 保留数据目录和 `report.json`。不传 `--timeline` / `--preset` 时，默认剧本是
`sandbox/scripts/demo.json`；`--no-script` 只看角色自己的漂移。

输出示例（路径已缩写）：

```text
沙箱跑完：2026-11-10T21:30:00+08:00 → 2026-11-11T21:30:00+08:00（1 天，步长 60 分钟）
预设：quarrel（种子 20261112）
临时目录：sandbox_tmp/companion_sandbox_seed20261112_xxxxxxxxxx/data（已删除）
作息：watch → watch，切换 16 次
心情：0.35 → 0.64
情绪：开心 0.51 / 羞 0.10 / 得意 0.09 → 开心 0.57 / 恼 0.15 / 羞 0.10
观察：activity,emotion,mood,memory_count
  初始：activity watch ｜ emotion 开心 0.51 / 羞 0.10 / 得意 0.09 ｜ mood 0.35 ｜ memory_count 30
  结束：activity watch ｜ emotion 开心 0.57 / 恼 0.15 / 羞 0.10 ｜ mood 0.64 ｜ memory_count 30
记忆：30 → 30；时间线：1 → 17
剧本：预设 quarrel，4 条（say 4 / set 0），喂入 4 条，干预 0 次
  11-10 21:30  你怎么又这样，我真生气  [PASS]
      心情 0.35 → 0.39 ｜ 情绪 … ｜ 事件 upset
      负向 +0.08 / 正向 +0.00 → 变差
  …
prod_data_unchanged: true
isolated: true
```

## 配置面（v1.6）

### 1. `profile`：初始状态

```json
{
  "start": "2026-11-09T23:30",
  "seed": 12345,
  "state": {
    "activity": "lie", "energy": 0.35, "cycle_day": 27,
    "desire": 0.9, "mood": 0.4, "with_owner": true, "location": "home",
    "health": "sick", "weather": "雨", "place": "医院", "wallet": 0
  }
}
```

- `start`：ISO 8601。不带时区按 `+08:00` 算；不写则取当前时间（**不写 start 就不能
  逐字段复现**）。给了 `profile.start` 时优先于环境变量 `DSH_NOW`。
- `seed`：整数。同 `start` + 同 `seed` + 同配置 → 报告逐字段相同，见下文「seed 的意义」。
- `state`：只支持下表白名单字段。**不支持的字段直接报错，退出码 2，不静默忽略**；
  值类型/范围不对同样退出码 2。

| 字段 | 类型 / 范围 | 落点 | 说明 |
|---|---|---|---|
| `activity` | 字符串 | `rhythm/state.json` 的 `activity.id` | 内置标签：`sleep/eat/study/nap/draw/out/watch/lie/idle/work`；未知 id 原样显示。持续时长用内置表，未知 id 默认 30 分钟。 |
| `energy` | 数字 0..1 | `rhythm/body.json` 的 `energy` | 体力 |
| `cycle_day` | 整数 1..90 | `rhythm/body.json` 的 `day` | 同时重算 `start` 与 `phase`（沙箱不消费 phase，只让状态自洽） |
| `desire` | 数字 0..1 | `rhythm/body.json` 的 `libido` | 欲望 |
| `mood` | 数字 0..1 | `mood.json` 的 `value` | 情绪基线仍取文件里的 `baseline`（默认 0.62） |
| `with_owner` | `true` / `false` | `rhythm/state.json` 与 `activity.with_owner` | 主人在不在身边 |
| `location` | 字符串 | `now.json` 的 `place.id` | 内置 `home/outside/work`；未知 id 用通用地点结构落盘 |
| `place` | 字符串 | `now.json` 的 `place.name/id` | 任意地点名；同时写 location 时 place 优先 |
| `weather` | 字符串 | `reality.json` 的 `weather.text` | 任意天气文本，例如 雨/雪/热 |
| `wallet` | 数字 0..1e9 | `wallet.json` 的 `balance` | 钱包余额 |
| `health` | 字符串 | `health.json` 的 `status` | `healthy/sick/ill/injured` 或自定义状态 |

### 2. `timeline`：剧本 + 干预

```json
[
  {"at": "+0m",    "set": {"energy": 0.2}},
  {"at": "+30m",   "say": "我回来了", "expect": "情绪变好", "expect_reply": ["回来"]},
  {"at": "+2h",    "set": {"cycle_day": 1}},
  {"at": "2026-11-10T08:00", "say": "早", "expect": "打招呼"}
]
```

- `say`：主人说话，走现有情绪入口；旧写法 `text` 仍然兼容（两者只能写一个）。
- `set`：直接改角色的状态，字段/取值规则与 `profile.state` 完全一致。同一条可以既
  `set` 又 `say`：**先 set，再喂这句话**。`set` 条目不支持 `expect`。
- `at`：同时支持相对时间（`+30m` / `+2h10m` / `+1d2h` / `+0m`）和 ISO 绝对时间。
- 文件本身是 JSON 数组；也接受 JSONL（每行一条），两种写法都会按时间排序。
- `expect`：自由文字，只作用于 `say`。判定只看情绪快照的差，不看角色怎么回：
  - 情绪变好 / 情绪变差 / 关心·安慰 / 平稳；
  - 打招呼这类要看回复的期望 → `未判`（沙箱不调 LLM，这是特性）；
  - 认不出来的期望 → `未判`。
- `expect_reply`：字符串或字符串数组，只作用于 `say`。沙箱用**确定性回复替身**
  `sandbox/reply.py` 生成一句短回复；命中任意 token 记 `PASS`，否则 `差异`。
  它不是生产 LLM 文案，只用来验证状态条件是否触发对应反应。

`set` 在报告里单独成行：`kind: "set"`，带 `changes`（字段 → before/after），
`verdict` 为 `已应用`。

### 3. `observe`：要看什么

```bash
python sandbox/run.py --preset sick --observe energy,emotion,mood,with_owner
```

支持：`activity`、`emotion`、`mood`、`energy`、`cycle_day`、`desire`、`with_owner`、
`location`、`place`、`weather`、`wallet`、`health`、`memory_count`、`timeline_count`、`transitions`。
不传时默认 `activity,emotion,mood,memory_count`。报告在 `observations.before` /
`observations.after` 各给一份；不认识的字段退出码 2。

### 预设

`sandbox/presets/*.json`，每个文件都是 `profile` + `timeline` + `observe` 三段。
`--preset` 可以直接用名字，也可以给 JSON 路径。

| 预设 | 起点 | seed | 测什么 |
|---|---|---|---|
| `daily` 日常一天 | 2026-11-10 07:30 | 20261110 | 起床 → 工作 → 晚饭 → 睡，看作息与心情漂移 |
| `away3d` 你出远门 | 2026-11-10 09:00 | 20261111 | 三天不在家：+1d 说累、+2d 说回来，看会不会攒心结 |
| `quarrel` 吵架冷战 | 2026-11-10 21:30 | 20261112 | 说重话 → 不道歉 → 第二天回来 |
| `preperiod` 经期前 | 2026-11-10 20:00 | 20261113 | `cycle_day 27` 起，跨到 28，看能量/情绪波动 |
| `sick` 生病照顾 | 2026-11-10 08:00 | 20261114 | 低能量、发烧，被照顾后恢复 |
| `reunion` 久别重逢 | 2026-11-24 19:00 | 20261124 | 两周不在，回来那一下（状态里已带“久别”条件） |

叠加规则（命令行优先）：

- `--profile` 整个替换预设的 profile，`--timeline` 整个替换预设的 timeline；
- `--seed` 只覆盖 seed，`--observe` 只覆盖 observe；
- `--no-script` 关掉 timeline（包括预设里的），profile 仍然生效。

## v2：快照 / 回滚 / A/B 对比

```bash
# 跑完把当前世界存成快照
python sandbox/run.py --preset daily --days 1 --snapshot baseline

# 回到 baseline，从那一刻重跑
python sandbox/run.py --restore baseline --days 1

# 同一段剧本，A/B 两个快照并排跑
python sandbox/run.py --compare baseline candidate --days 1 --json

# 看本地有哪些快照
python sandbox/run.py --list-snapshots
```

- 快照目录：`sandbox/snapshots/<name>/data` + `meta.json`（start/seed/preset/created_at）；
  已 gitignore。
- `--snapshot` 默认拒绝覆盖；同名要覆盖加 `--force`。
- `--restore` 会先复制快照到新的 `sandbox_tmp/`，再推进；不传 profile/seed 时沿用快照的
  start + seed，保证「从同一刻重跑」。
- `--compare` 两边用同一套 days / timeline / observe，输出 `compare.same` 与
  `compare.diff`（作息、心情、情绪、观察量、剧本判定），并给双方
  `prod_data_unchanged`。
- `compare.diff == {}` 表示两边状态轨迹完全一致；这是同 seed 可复现的强断言。

## 两套沙箱的口径（必须分清）

| | `tools/sandbox_run.py`（生产语义） | `sandbox/`（开源包） |
|---|---|---|
| 目的 | 生产面板里预演**真实**状态机 | 可开源、脱离生产运行 |
| 运行时 | import `scripts/emotion.py` / `owner_status.py` / `rhythm.py` | 只用 `engine/` + 轻量关键词情绪表 |
| 数据 | 宿主临时目录；检查生产 75 个状态文件 | 只有 `sandbox_tmp/`；`prod_files=0` |
| 情绪 | 生产 8 情绪 / 心结 / bond | 轻量替身，不追求生产精度 |
| 剧本 | `--script/--no-script`，默认 `tools/sandbox_scripts/demo.json` | `--timeline/--preset`，默认 `sandbox/scripts/demo.json` |
| 配置 | 无 profile/seed/preset | `--profile/--seed/--preset/--observe` |
| v2 | 面板 API 的 snapshot/restore 仍在 v2 排期 | CLI 已支持 snapshot/restore/compare |
| 报告 | `prod_files=75`、真实 emotion 结果 | `isolated=true`、`prod_files=0`、轻量 emotion |

**不要拿两套报告直接混比**：生产版回答「真实状态机会怎么变」，开源版回答「portable
engine 在同样条件/种子下怎么变」。同 seed 可复现的保证只属于开源 `sandbox/`。

## seed 的意义

> **不复现就不是实验。**

- 同一个 `start` + 同一个 `seed` + 同一份 timeline / observe / `--days` / `--step-minutes`
  → 两次报告**逐字段相同**，包括 `run_id` 和 `data_dir`（都按 seed + 配置派生）。
- `seed` 不是摆设：它通过注入的 `random.Random(seed)` 给示例世界的情绪基线加
  `±0.03` 的确定性微扰；不同 seed 世界略有不同，同 seed 完全一致。**不使用全局
  `random`**。
- 不传 `seed` 时不做微扰，状态行为与旧版一致。
- 只给 `seed` 没给 `start`：起点取当前时间，会在 stderr 警告「报告不可逐字段复现」。
- 带 seed 的运行使用固定临时目录 `sandbox_tmp/companion_sandbox_seed<seed>_<指纹>/`，
  跑前清理、跑完删除；同配置并发跑会撞 `.lock` 并报错（带 `--keep` 保留的目录也会在
  下次同配置运行时先清掉）。

## 报告字段

`--json` 输出完整报告；v1.5 新增的配置相关字段：

```json
{
  "preset": "quarrel",
  "preset_path": "sandbox/presets/quarrel.json",
  "seed": 20261112,
  "profile": {
    "path": "sandbox/presets/quarrel.json",
    "source": "preset",
    "start": "2026-11-10T21:30:00+08:00",
    "state": {"activity": "watch", "mood": 0.35, "...": "..."}
  },
  "observe": ["activity", "emotion", "mood", "memory_count"],
  "observations": {
    "before": {"activity": "watch", "emotion": {"开心": 0.51}, "mood": 0.35, "memory_count": 30},
    "after":  {"activity": "watch", "emotion": {"开心": 0.57}, "mood": 0.64, "memory_count": 30}
  },
  "script": {
    "source": "preset", "entries": 4, "say_entries": 4, "set_entries": 0,
    "fed": 4, "applied_sets": 0, "expect_reply_entries": 0, "skipped": []
  },
  "dialogue": [
    {"kind": "say", "at": "2026-11-10T21:30:00+08:00", "text": "…",
     "expect": "情绪变差", "verdict": "PASS", "note": "…",
     "reply": "…", "reply_verdict": "未判", "reply_note": "未设置 expect_reply"},
    {"kind": "set", "at": "…", "verdict": "已应用",
     "changes": {"energy": {"before": 0.35, "after": 0.2}}, "note": "energy 0.35 → 0.20"}
  ],
  "warnings": [],
  "days": 1,
  "activity_before": "watch",
  "activity_after": "watch",
  "transitions": 16,
  "mood_before": 0.35,
  "mood_after": 0.64,
  "memory_before": 30,
  "memory_after": 30,
  "timeline_before": 1,
  "timeline_after": 17,
  "isolated": true,
  "prod_files": 0,
  "prod_data_unchanged": true,
  "prod_changed": [],
  "errors": [],
  "temp_removed": true
}
```

`isolated: true` 和 `prod_data_unchanged: true` 是**构造保证**：本包没有生产数据，
运行器只打开自己在 `sandbox_tmp/` / 固定 seed 目录下创建的目录，不会扫描或
写入宿主的 `data/`。

## 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 正常跑完（`差异` / `未判` 也算正常，不是失败） |
| `1` | 运行错误：报告 `errors` 非空、seed 锁冲突、内部异常 |
| `2` | 配置错误：JSON 坏、`state`/`set` 字段不在白名单、值越界、`at` 解析失败、预设不存在、`observe` 不支持、`--days`/`--step-minutes` 越界 |

## 假时钟

`sandbox/clock.py` 封装 `DSH_NOW`（生产 `scripts/clock.py` 的移植；本包同一份在
`engine/clock.py`）：

```bash
DSH_NOW=2026-11-09T15:00:00+08:00 python sandbox/run.py --days 1
DSH_NOW=1794207600 python sandbox/run.py --days 1
```

- `DSH_NOW` 支持 Unix 秒或 ISO 8601；不设置时透传标准库 `time`。
- `strftime` 兼容不传、epoch 秒、`struct_time` 三种入参。
- 沙箱推进时只改 `DSH_NOW`，不 monkeypatch 标准库；跑完恢复原值。
- profile 里写了 `start` 时以 profile 为准。

## 为什么可信

- **不调 LLM**：没有模型采样，状态只由引擎、时间和剧本关键词决定 → 同 seed +
  同配置，状态变化与判定一致。
- **不联网**：不请求 LLM、地图、天气或 QQ；`engine/` 只读写本地临时文件。
- **不碰生产数据**：没有指向宿主 `data/` 的路径；临时目录跑完删除，`--keep` 才保留。
- **差异不算失败**：`差异` 只说明「这句话没有让状态按期望变」，不是运行失败；报告里
  `errors` 才代表运行出错。

## 边界

- 这不是系统级沙箱（不是 Sandboxie 那类内核/文件系统隔离），只隔离**应用数据目录 +
  假时钟**；不要拿它跑不受信任的第三方代码。
- 它测的是「状态怎么变」，不是「话说得好不好听」；便携版用一张很小的关键词表
  做情绪替身，不追求生产情绪模型的精度。
- `seed` 只保证示例世界可复现，不引入真实世界采样；`memory_count` 在便携版里不会
  因对话增长（没有接记忆层）。
- 带 seed 的固定临时目录是**按实验**独占的：不要并发跑同一份 seed 实验；冲突会报错，
  不会悄悄共用目录。
- 它不产生真实记忆、不写真实记忆库、不发 QQ；需要更真实的情绪/记忆效果，
  请在插件外接自己的适配器，别把私人数据带进来。

## 目录

```text
sandbox/
  __init__.py
  clock.py            # DSH_NOW 假时钟（engine/clock.py 的沙箱门面）
  profile.py          # profile / state 白名单 / 预设 / observe 校验
  reply.py            # 确定性回复替身（expect_reply 验证）
  script.py           # timeline JSON 解析（say/set/reply）+ PASS/差异/未判 判定
  snapshots.py        # v2 快照 / 回滚 / A-B diff
  run.py              # N 天运行器 + CLI + 报告
  presets/            # 6 个预设：profile + timeline + observe
    daily.json  away3d.json  quarrel.json
    preperiod.json  sick.json  reunion.json
  scripts/demo.json   # 相对时间示例，不会过期
  snapshots/          # v2 运行后生成，已 gitignore
  tests/test_sandbox.py  # 1 天 1 条剧本契约
  tests/test_config.py   # v1.5：seed 复现、白名单退出码、6 预设
  tests/test_world.py    # v1.6：天气/地点/钱包/健康 + 回复验证
  tests/test_v2.py       # v2：snapshot / restore / compare / list
```

测试（插件根目录）：

```bash
python -m unittest discover -s tests -v          # 插件入口（含沙箱 v1.5）
python -m unittest discover -s sandbox/tests -v  # 沙箱全量（v1.5 + v2）
```
