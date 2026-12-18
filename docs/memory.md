# 记忆

> **v0.7.0 起随包内置。** 不用另跑服务，装上就有记忆库。

## 三种后端

| `memory_backend` | 行为 | 数据放哪 |
|---|---|---|
| `core`（默认） | 包内记忆核心：SQLite + FTS5/BM25（可选 FAISS 向量） | 插件数据目录下 `memory/owners/<账号摘要>/memory.db`（已认领的旧库使用原路径） |
| `http` | 调外部记忆服务 `memory_url` | 你自己服务那边 |
| `none` | 关闭 | 不建库 |

**永远不碰 AstrBot 自己的记忆库，也不碰任何 `livingmemory.db`。** 每个安装一份自己的库。

## 绑定与星图

在 AstrBot WebUI 打开插件管理，选择「予其真实 · 伴侣引擎」的配置。在 `owner_ids` 填入一个平台账号 ID，开启 `memory_enabled` 和 `chat_memory`，使用 `memory_backend=core`，保存并重载。星图会显示绑定状态、脱敏账号与最近一次成功写入的时间。空名单或多账号配置会暂停内置记忆。未绑定时的示例数据有单独标识。

绑定账号在私聊中明确说出事实、偏好或计划后，插件抽取陈述并按消息 ID 去重。星图读取该账号库中的有效记忆，聊到相关话题时按预算召回。

### 从旧版升级

切换主人账号会切换数据目录，切回原账号可以继续使用原有记忆。旧版共用库没有主人标记。管理员确认旧库的原主人后，在 `legacy_memory_owner_id` 填其原 ID 并重载。只需认领一次。升级前可停插件备份整个插件数据目录。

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


## 语义召回（可选）

默认词面（FTS5/BM25），不联网。启用方式：

```jsonc
"memory_embedding_url": "http://127.0.0.1:8790/v1/embeddings",
"memory_embedding_cache": "plugin_data/.../memory/embed_cache.json",
"memory_embedding_model": "BAAI/bge-m3",
"memory_semantic_min_score": 0.70
```

- 令牌只走环境变量 `COMPANION_MEMORY_EMBED_TOKEN`；
- 只配 `memory_embedding_cache` → 只用缓存向量，**不发文本**；
- 三者都不配 → 语义静默关闭（不会报错，只用词面）；
- 迁移旧库需回补向量：

```python
from memory.hooks.atoms import AtomStore
store = AtomStore(db_path, {"memory_embedding_cache": cache, "memory_embedding_url": url})
store.semantic.backfill(batch_size=64)   # 分批，最多 256/次，可重复调用
```

## 范围与边界

- 向量索引跟着库走（同一 `memory.db`），不额外起服务；
- 私有数据的向量不进包、不导出；
- 面板星图迁移到新库的改造仍在后续版本。
