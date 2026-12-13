# 四层记忆映射：这套系统缺的是过滤器，不是层数

## 逐个对位

| 层 | 行业叫法 | 这套系统里对应什么 | 状态 |
|---|---|---|---|
| 0 | 短期上下文 Context | `ContextBudget`（2048 / 768）+ `self.context` + prompt | 有，且是真瓶颈（6.7B 输出截断） |
| 1 | 工作记忆 Working Memory | `TaskContext`（constraints / artifacts / attempts）+ `last_rejection` | 有，但散在 dict 里，没有结构化查询 |
| 2 | 长期记忆 Long-term | `HARNESS.md`（规范）+ `task_events`（事实）+ `data/telemetry`（轨迹） | 刚修完，两条读写通路 |
| 3 | 程序性记忆 Procedural | `adapters`（构建/测试命令、代码清洗）+ `kernel/skills/auto_skill_*` + fast path | adapters 可用；技能链原料刚接上 |
| 4 | 语义记忆 Semantic | 基本没有 | **刻意暂不做，理由见下** |
| — | Extraction Filter | `derive_rules` 六条确定性规则 + `recall._digest` | 有，且刻意不调模型 |
| — | Relevance Filter | 原来只有「按最近时间排」 | **最弱的一环，这轮补上** |

## 一个必须先说的前提

**四层是逻辑视图，物理载体只能有两份。**

这套系统之前的病就是四层落成了五套载体（见 `docs/MEMORY_ENGINEERING.md`）：
`HARNESS.md`、`AGENTS.md`、`telemetry/*.json`、`kernel/skills/*.py`、`task_states`、`task_events`。
结果是「写进去没人读」，看日志还以为在记忆。

分层是给人理解用的。实现上应该是：
**事件流（事实）+ 两份 Markdown（规范、状态）**，其余都是这两份的派生视图。

## Relevance Filter 怎么做

原来 `load_rules()` 只按 `last_seen` 倒序取前 8 条、600 字符封顶。
「最近出现」不等于「跟当前任务相关」——一个 heal 任务会读到「先验证后交付」，
600 字符的预算被挤掉一条真正有用的。

三步改法（全部确定性，不调模型）：

1. **给规范打标签**：`Rule.tags = ("create", "heal", "test", "plan")`，写进 HARNESS.md 的 `｜标签 create,test`。
2. **不匹配直接排除，不是降权**。带 `heal` 标签的「未闭环任务需人工」读进一次全新的 create 任务，是纯粹的负面暗示。
3. **时间衰减**：30 天内线性加分，超期只保留基础分。规范会过期，不能只因为出现次数多就永远排第一。

兜底规则：所有标签都不匹配时，回退到**无标签条目**（兼容老文件）；如果连无标签也没有，宁可不读。
读错规范比不读更糟。读空时 emit `constraints_skipped`，否则「读了但没匹配」和「根本没写」在日志里分不出来。

## 实测

`D:\tmp\mas_contract_a` 里只有一条规范：`未闭环任务需人工 ｜标签 heal`。

```
create: ''
heal  : '- 未闭环任务需人工：未闭环任务不要直接重跑…'
```

create 任务读到空，heal 任务正常读到。改之前两种模式读到同一份。

186 passed，ruff 全绿。

## 为什么第 4 层（语义记忆）暂不做

语义记忆的典型内容是：项目技术栈、目录结构、测试命令、端口、账号、部署路径。

逐个看这些的**获取成本**：

| 事实 | 来源 | 记忆的增量价值 |
|---|---|---|
| 语言 | `adapter.name` | 0，已经在手上 |
| 测试命令 | `adapter.get_test_command()` | 0 |
| 目录结构 | 文件系统现扫 | 0 |
| 依赖 | `requirements.txt` / `package.json` | 低，读文件即可 |
| 端口、账号、部署路径 | `.env` / 人写 | 高，但属于配置不属于记忆 |

真正值得记的是最后一类，而它天然应该由人写进 `AGENTS.md`——那已经是最高优先级的规范载体。
再建一个 `FACTS.md`，只是把 `AGENTS.md` 拆成两份，重蹈「五套载体」的覆辙。

判断标准：**能被现查的事实不值得记，记了只会过期。**
语义记忆应该等到出现「必须跨项目共享、且无法从任何文件推导」的知识时再做。

## 现在的完整写入/读取路径

```
写入：
  每步         → task_events（append-only，唯一事实源）
  任务结束     → telemetry json（成功+失败）
  任务结束     → HARNESS.md（curator 跨任务重建）
  任务结束     → kernel/skills（仅成功轨迹，min_frequency=2）

读取：
  首轮 prompt  ← AGENTS.md（人写，最高）
  首轮 prompt  ← HARNESS.md（按 mode 过滤 + 时间衰减，≤600 字符）
  首轮 prompt  ← recall（同项目最近 2 个任务的结论）
  自愈阶段     ← fast path 技能表（按 error_signature）
```

四层里 0/1/2/3 都有落点；4 缺，且缺得有理由。

## 代码位置

| 文件 | 改动 |
|---|---|
| `runtime/lineage.py` | `Rule.tags`；`derive_rules` 六条各带标签；`_write`/`_parse` 支持 `｜标签`；`load_rules(mode=...)` 排除 + 加权 + 衰减 |
| `runtime/curator.py` | `Pattern.tags` 透传 |
| `runtime/session.py` | `load_rules(mode=self.mode)`；读空时 emit `constraints_skipped` |
| `tests/test_relevance.py` | 新增 9 项 |
