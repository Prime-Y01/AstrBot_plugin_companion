# Companion Memory Core（内嵌版）

这是「予其真实」插件内置的记忆核心：本地 SQLite + FTS5/BM25，可选 FAISS 向量检索。
它**不是独立服务**，由插件在自己的进程里调用（`memory/core.py` 提供 `Core`）。

## 数据放哪

`plugin_data/astrbot_plugin_companion/memory/memory.db`（可用配置 `memory_dir` 改）。
每个安装一份自己的库，**不读取、不写入 AstrBot 自己的记忆库**。

## 依赖

- 必需：Python 标准库（sqlite3）
- 推荐：`jieba`（中文分词）、`numpy`（向量）
- 可选：`faiss-cpu`（向量检索）；缺失时自动只用关键词检索

## 在插件里怎么用

```python
from .memory.core import Core

core = Core(data_dir, demo=True)      # 建库 + 可选示例数据
core.remember("他说他怕黑")
core.recall("怕黑", 3)                 # -> ["他说他怕黑"]
core.refresh_export(exports_path)     # 生成面板读的 memory_export.json
```

## 表结构

沿用 core 自己的 `facts` / `episodes` / `evidence` 等表，schema 版本写在 `meta` 表里；
初始化见 `store.init_db`。

## 原始 HTTP 服务

仓库里保留了 `service.py`（独立 HTTP 模式），仅作为可选用法；
插件默认**不走 HTTP**，全部进程内调用。
