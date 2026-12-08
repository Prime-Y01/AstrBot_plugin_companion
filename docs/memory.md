# 记忆

> **v0.7.0 起随包内置。** 不用另跑服务，装上就有记忆库。

## 三种后端

| `memory_backend` | 行为 | 数据放哪 |
|---|---|---|
| `core`（默认） | 包内记忆核心：SQLite + FTS5/BM25（可选 FAISS 向量） | `plugin_data/astrbot_plugin_companion/memory/memory.db` |
| `http` | 调外部记忆服务 `memory_url` | 你自己服务那边 |
| `none` | 关闭 | 不建库 |

**永远不碰 AstrBot 自己的记忆库，也不碰任何 `livingmemory.db`。** 每个安装一份自己的库。

## 首次启动

- 建空库（`memory.db` + WAL）；
- `demo_mode = true`（默认）时写 6 条示例事实，面板「记忆」页立刻有星图；
- 同时把库导出成 `exports/memory_export.json`（面板读的就是这个文件）。

## 检索

- 默认 **FTS5 + BM25 关键词检索**，中文用 jieba 分词；
- 没装 jieba 时退化为字符切分，**不会报错**；
- 装了 `faiss` + `numpy` 且配置了嵌入服务，才启用向量检索；否则跳过；
- 服务/库出任何问题，`recall()` 只返回空，不会卡住回话。

## 写入

- 主人私聊（`chat_memory = true` 且距上次 ≥ `chat_memory_interval` 秒）会写一条；
- 同时写进 `exports/memory_export.json` 和内置库；
- 软删除：`forget(id)` 只把状态标成 `archived`，不物理删。

## 依赖（requirements.txt）

```
numpy>=1.24
jieba>=0.42
# faiss-cpu 可选：装不上不影响使用
```

AstrBot 会在装插件时解析 `requirements.txt`；三个依赖都失败也能跑，只是检索退化成最朴素的关键词匹配。

## 想外接自己的记忆

```json
"memory_backend": "http",
"memory_url": "http://127.0.0.1:8790",
"memory_timeout": 3
```

服务实现三个接口即可：

```
POST /recall   {query, limit} -> {"items": ["..."]}
POST /remember {text, kind}
POST /forget   {id}
```
