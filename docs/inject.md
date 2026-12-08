# 状态注入与亲密语气

## 状态注入（`state_inject_enabled`，默认开）

在 `@filter.on_llm_request` 里执行：读当前状态 → 生成一句话 → **追加**到 `req.system_prompt` 末尾。

内容只来自四块，各自受模块开关控制：

| 来源 | 关掉谁就没这句 |
|---|---|
| 当前活动（rhythm/state.json） | —（永远有） |
| 体力（rhythm/body.json） | `body_enabled=false` |
| 心情 / 最强情绪（mood、emotion） | `emotion_enabled=false` |
| 是不是在闹别扭（relation.json） | `relation_enabled=false` |

**不含数字、不含台词**。例：

```
（她此刻的真实状态，仅供你把握分寸，别照着念：看番；精神不错；心情不错；还有点开心。）
```

原 `system_prompt` 一个字不改，只在末尾加一段。

## 亲密语气（`intimacy_enabled`，默认关）

三重门，缺一不注入：

1. 开关开着；
2. 发送者是主人；
3. 当前是私聊。

通过后只加一句语气提示（按内部状态分三档措辞），**没有任何数值**：

```
（他这话是私下说的。语气可以再亲近一点，但不要主动引到别处。）
```

- 群聊：`is_private_chat()` 为假 → 直接返回空；
- 关掉：完全不加，不留下任何痕迹；
- 状态文件 `data/intimacy.json` 只被本插件读，**不进面板、不进日志、不进导出**；
- 不改变插件愿意聊什么，也不绕过平台/模型的安全设置。

## 与宿主调试日志的区别

- **插件日志**（`plugin_data/.../panel_logs/`、AstrBot 日志）只记「注入了一次」，**不记内容**；
- **宿主调试 trace**（AstrBot 4.29.3 的 `event.trace.record`）会记录完整 `system_prompt`——
  这是宿主行为，不在我们控制范围内；如果你开了 trace，注意它会包含上面那两句话。
