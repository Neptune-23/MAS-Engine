# 契约沉淀：状态机怎么自己决定 HARNESS.md 写什么

单任务回填只能回答「这轮踩了什么坑」；跨任务聚合才能回答「哪些坑是团队通病」。
这一层把判断权从模型手里拿走，交给阈值和事件流。

## 两种沉淀，两个口径

| | 过程规范（curator） | 函数契约（contracts） |
|---|---|---|
| 回答 | 该怎么做 | 该返回什么 |
| 素材 | `stage_change` / `verdict` / `llm_error` / `patch_applied` | `function_contract` 的 `signatures` + `boundaries` |
| 聚类键 | (分节, 标题) | (函数形态, 输入, 输出) |
| 生效方式 | 写进 HARNESS.md 正文，回灌下一轮 | **只写候选段，等人工确认** |

## 最关键的一条：计数口径

`出现 N 次` 必须是「N 个**不同任务**里复现」，不是「回填了几次」。

旧 `update()` 是后者：同一任务重跑 5 次，count 就变成 5，看起来像铁律，
实际只有一个样本。重跑本来就是因为上次没成功，重复计数等于把失败当证据。

新 `rebuild()` 从全量事件流重算，`count = len(tasks)`，同一 task 只算一次，
跑十次结果字节级一致（除了「最后更新」时间戳）。

## 阈值

```python
MIN_TASKS = 2      # 出现在 >= 2 个不同任务才进规范正文
STALE_DAYS = 30    # 超过 30 天没复现，证据里标注「可考虑降级」，不自动删除
```

- 只出现 1 次 → 降级进「待观察」，不算团队规范；
- 30 天未复现 → 标注可降级，但**不自动删除**。删规范要人点头。

## 为什么契约候选不能自动生效

这是这一层唯一刻意留的人工闸门。

实现和测试各说各的 → 测试失败 → 立刻暴露 → 能修。
实现和测试按同一份错误契约走 → 测试通过 → 错误被静默交付 → 更难发现。

风险不对称。所以状态机只提出候选：

```
## 边界契约候选（建议人工确认后再采纳）

- `(str) -> int` 输入 "" → 0 ｜2 个任务一致 ｜样例: word_total、count_chars、count_lines
```

确认后才应该写进 `AGENTS.md`（人写规范，优先级最高），不要写进 HARNESS.md 正文——
正文会被 `load_rules()` 回灌成硬约束，等于自动生效。

## 实测

真实事件流（21 个历史任务，全量重算）：

```
参与统计任务=21  聚合出模式=5
  [PROMOTE] 12次  待观察 / 未闭环任务需人工
  [PROMOTE]  9次  已验证有效的做法 / 先验证后交付
  [PROMOTE]  7次  被门禁拦下的错误模式 / 模型阶段必须硬化
  [watch  ]  1次  已验证有效的做法 / 自愈先定位再修复
  [watch  ]  1次  被门禁拦下的错误模式 / 生成物必须是纯代码
```

21 个任务里 9 个成功交付、12 个未闭环，和实际调试过程对得上。

契约候选（2 个任务，第二个用探针事件模拟，跑完即删）：

```
[PROMOTE] (str) -> int   "" => 0   样例 word_total、count_chars、count_lines、count_words
[watch  ] (str) -> list  "" => []  样例 top_three_words
```

`(str) -> int` 这条从 2 个独立任务、4 个函数身上收敛到同一个约定，
`(str) -> list` 只有 1 个任务，留在观察位。

回灌给下一轮的 `load_rules()` **不含候选**，只有规范陈述（90 字符）。

## 代码位置

| 文件 | 职责 |
|---|---|
| `runtime/curator.py` | `collect_patterns` / `build_rules` / `curate`，跨任务规范聚合 |
| `runtime/contracts.py` | `signature_shape` / `collect_contracts` / `render_candidates`，契约候选 |
| `runtime/store.py` | 新增 `list_tasks()`，DB 与 JSONL 双模式 |
| `runtime/lineage.py` | 新增 `rebuild()`，全量重写而非增量合并；`_write(extra=...)` 追加候选段 |
| `runtime/session.py` | `_backfill_harness` 优先走 `curate`，失败回落单任务 `update`；`function_contract` 事件补 `signatures` |

## 用法

```powershell
# 全量重算所有项目
.\.venv-run\Scripts\python.exe scripts\probes\probe_curator.py

# 验证候选聚合（会写一条探针事件并清理）
.\.venv-run\Scripts\python.exe scripts\probes\probe_contract_promote.py
```

正常任务结束自动触发，无需手动调用。项目级过滤：
`MAS_HARNESS_PATH` 为空时只统计同一个 `project_path` 的任务；
指定全局路径时统计所有项目。

## 已知边界

- 历史事件没有 `signatures` 字段（本轮才加），所以旧任务的契约候选恒为 0，
  要等新任务积累；规范聚合不受影响。
- 契约聚类按**类型形态**，不按参数名。`(str) -> int` 会把「行数」和「字符数」
  算成一类——它们在边界上确实同形，但语义不同，所以候选只是「建议」不是「结论」。
- `未闭环任务需人工` 会一直 PROMOTE（历史失败任务多），但它在「待观察」节，
  不会作为硬规范回灌。要清理需要人工删。
