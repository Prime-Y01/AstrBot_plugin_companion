# Companion 自动记忆接口

集成方从 `.memory.hooks` 导入 `MemoryHooks`，使用 `MemoryHooks(core.db_path, owner_id, config)` 绑定当前实例已初始化的数据库。复用现有 `facts`、`facts_fts` 与索引。管理命令在调用前校验主人身份。

| 调用 | 结果与约束 |
|---|---|
| `await hooks.recall(event, req)` | 返回实际注入的字符串，并向 `req` 追加一个临时段。开关关闭、身份不符、无匹配、存储异常或超时返回空字符串。 |
| `await hooks.remember(event, resp)` | 回复完成后，从主人私聊取第一条符合条件的陈述。同源窗口重复调用返回 `None`；成功返回新 atom ID。 |
| `await hooks.forget(atom_id, undo=False)` | 软删除；`undo=True` 可恢复仍有资格生效的事实。返回状态是否改变。 |

`memory_enabled` 默认关闭。`memory_budget_tokens` 为兼容已有配置保留原名，数值统一按 Unicode 字符计，默认 256、硬上限 800。标题、编号、来源、时间、换行和正文共用同一预算，末条可截短。`memory_min_score` 默认 0.15。

采集采用本地中文句式规则。它识别开放主语的普通事实，也支持显式要求记住某事。每条正文至少六个有效字符。对能识别为单值属性的改口按事件时间建立版本链；多项可以同时成立的事实独立保存。旧条目保留结束时间和后继 ID。召回先筛选有效且词面相关的条目，再用新近程度及已存的重要性调整顺序。自然语言省略和复杂转述仍可能漏记。
