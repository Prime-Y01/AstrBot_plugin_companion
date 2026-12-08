# 记忆接口

> **状态：接口已就绪，后端由你自己接。** 默认 `memory_backend = none`，
> 不读不写任何记忆库；配成 `http` 就调外部记忆服务，服务挂了只返回空。

## 两种用法

| 配置 | 行为 |
|---|---|
| `memory_backend = none`（默认） | `recall()` 返回 `[]`，不连任何服务 |
| `memory_backend = http` | 用 `engine/memory_http.py` 调 `memory_url` 上的服务 |

```json
"memory_backend": "http",
"memory_url": "http://127.0.0.1:8790",
"memory_timeout": 3
```

## 现在是什么状态

本包**不带记忆后端**，也不读写任何记忆库（不碰 `livingmemory.db`，不新建库）。

`engine/memory.py` 里只有一个钩子：

```python
def recall(store, query, limit=3, backend=None):
    """返回与 query 相关的记忆片段；没有后端时返回空列表。"""
```

- 不传 `backend` → **返回 `[]`**，调用方必须能接受「这次什么都没想起来」；
- 传了 `backend` → 调 `backend.recall(query, limit=...)`，异常会被吞掉（记忆坏了不能影响回话）。

## 为什么要自己接

记忆是**最贴身、最私人的数据**，不同人用的库、存的粒度、能不能删，都不一样。
所以这个包不替别人决定：只给接口，库和检索由使用者自己接。

## 接的时候要满足什么

`backend` 只需要三个方法（与记忆管理的 `memory_api` 同签名）：

| 方法 | 说明 |
|---|---|
| `recall(query, limit=3)` | 返回**短文本片段列表**，越相关越靠前；没有就返回 `[]` |
| `remember(text, kind=None)` | 存一条；本包目前不主动调 |
| `forget(item_id)` | 删/软删一条；本包目前不主动调 |

示例（伪代码）：

```python
class MyMemory:
    def recall(self, query, limit=3): ...
    def remember(self, text, kind=None): ...
    def forget(self, item_id): ...

memory.recall(store, "他答应过什么", limit=3, backend=MyMemory())
```

## 还没定的

- 检索参数（k 取多少、要不要重排）——现在由服务端决定，客户端只传 `limit`；
- 注入位置（系统提示 / 用户消息前 / 尾注）——本包只提供 `recall()`，注入由宿主决定；
- 记忆为空时的降级话术；
- 与「今日线」「成长里程碑」的边界。
