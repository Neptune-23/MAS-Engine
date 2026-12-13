# 记忆工程：从「四套载体、一条闭环」到两条读写通路

## 诊断

问题不是「SQL 做记忆载体效果差」，是**记忆被拆成了五套载体，只有一套真正闭环**。

| 载体 | 写入 | 读取 | 状态 |
|---|---|---|---|
| `HARNESS.md` | 每轮 `_finish` | 首轮拼进 prompt（≤600 字符） | **闭环** |
| `AGENTS.md` | 人写 | 首轮拼进 prompt | **闭环** |
| `data/telemetry/*.json` | 只在成功交付时写，`steps` 恒为空数组 | 只有 miner 读，且依赖空 steps | 断 |
| `kernel/skills/auto_skill_*.py` | 依赖 miner 输出，实际从不生成 | `try_fast_path_fix` 按签名查表 | 断（无输入） |
| `task_states`（MySQL） | 每次状态迁移 | 恢复任务状态 | 闭环，但只是状态不是记忆 |
| `task_events`（MySQL） | 每次 `emit` | 只有 curator 批处理时读 | 半闭环 |

两个症状的根因完全不同：

**「任务完成后不写入记忆」**
- `record_task_session` 只在 `_stage_delivery_completed` 里调用 → 失败和中断的任务永远不留档。
- `self.telemetry_steps` 从初始化后再没 `append` 过 → 即使写进去，`steps` 也是空数组。

**「写入了不读取」**
- `data/telemetry/*.json` 除了 miner 没有任何读取入口，而 miner 只找 `role=fixer and passed` 的 step，steps 空 → 永远挖不出模式 → 技能永不生成 → fast path 永不命中。
- 真正回灌给模型的只有 `HARNESS.md` 一份，而它只装「过程规范」，不装「上一轮做到哪」。

## 修法：两条通路分开建

### 短期记忆：前轮次状态（新增）

`runtime/recall.py`：从 `task_events` 现读同项目最近 2 个已结束任务，压成几行注入 prompt。

```
【前轮次状态（同项目最近的任务，先看这里再动手，别重复踩）】:
- [2026-12-13 17:15] 目标：写 src/textstat.py… → 未闭环
  链路 requirement_analysis→code_construction→self_healing；失败：4 failed / 0 errors；改过 src/textstat.py
```

为什么从事件流现读、不另存一份：事件流已是唯一事实源，多一份镜像就多一处不一致。
成功和失败都读——失败的那条比成功更有用。

### 长期记忆：规范（已有，这轮补读取点）

`HARNESS.md` 由 `curator` 跨任务重建，`load_rules()` 注入，前面已做。

### 轨迹：所有结局都归档

`_record_telemetry()` 从 `_stage_delivery_completed` 移到 `_finish`，按最终 verdict 写 `SUCCESS` / `FAILED`。
失败轨迹是 DPO 的负样本，不写等于扔掉最有价值的一半数据。

### 步骤：补上 `applied` 与 `passed` 的区分

原来只记一个 `passed`，含义是「补丁写进文件了」，但 miner 当成「修复有效」。
现在分开：

- `applied`：补丁是否落盘（当场可知）
- `passed`：这一步是否真的让测试过了（收尾时按最终结论回填，只有最后一步可能为真）

### 挖掘：阈值从 1 提到 2

`mine_successful_patterns(min_frequency=1)` 等于「出现一次就是规律」。
改成 2：至少两条独立轨迹验证过。

异常也从裸 `except: pass` 改成打印原因——旧写法挖失败和不挖看起来一模一样，这是「写入了不读取」体感的重要来源。

## 实测

同一目录（`D:\tmp\mas_contract_a`）第二次跑任务，四项全部命中：

```
📐 [Harness] 已加载 HARNESS.md 团队规范（历轮沉淀）
🧠 [Recall] 已加载前轮次状态（同项目最近任务）
📊 [Telemetry] 轨迹已归档: data\telemetry\standalone_1797151724.json（2 步 / 未闭环）
📐 [Harness] 团队规范已回填: ...（入规范 0 条 / 待观察 1 条 / 累计 2 个任务）
```

归档内容：

```
verdict: FAILED | steps: 2
  role=fixer applied=True passed=False via=llm file=src/textstat.py
    error_input: AssertionError: assert 5 == 4 ...
    response 长度: 742
```

对比修复前：失败任务不落文件；即使落文件，`steps` 是 `[]`。

## 为什么记忆不放 SQL

SQL 适合存**结构化事实**：谁在什么时候做了什么、计数、去重键、索引。
不适合存**语义**：规范、经验、上轮结论。

具体原因：

1. 语义存进 JSON 字段后，检索只能 `LIKE`，没有相关性排序，等于把文本塞进数据库再原样取出来。
2. Markdown 可 diff、可进 git、人可以直接改、模型可以直接读；SQL 里的 JSON 改起来要写脚本。
3. 你现在这套已经有正确的分工雏形：`task_events` 存事实（append-only），`HARNESS.md` 存规范（单文件回填）。缺的不是换存储，是把「写进去的没人读」这条链接上。

真正需要 SQL 的地方只有两个：事件流（事实源）和状态快照（恢复用）。记忆本身应该是文件。

## 代码位置

| 文件 | 改动 |
|---|---|
| `runtime/recall.py` | 新增。`recall_recent()` 从事件流压前轮次摘要 |
| `runtime/session.py` | `load_agents_instructions` 增 recall；`_stage_delivery_completed` 只留 emit；`_finish` 增 `_record_telemetry` / `_evolve_skills`；fixer 每步 append step |
| `tests/test_recall.py` | 新增 8 项 |

## 仍然缺的

- `data/telemetry/*.json` 现在有料了，但 miner 只挖 `SUCCESS` 轨迹里的 fixer 步。失败轨迹目前只归档不消费（做 DPO 需要，但 `export_sft_and_dpo` 还没接）。
- `skills/` 和 `kernel/skills/` 两个目录并存，`EvolvedSkillRegistry` 读后者。要确认线上实际挂的是哪个。
- Recall 只看最近 2 个任务，没有「同类任务」检索。任务类型多了以后，需要按 goal 关键词或语言过滤，否则会读到无关项目的结论。
