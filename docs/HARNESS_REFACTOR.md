# 驾驭工程改造说明（2026-12-12）

## 结论

改完了，没有重开项目。原项目已经是 Harness 形态，问题只在编排层：
`mcp_server/server.py` 的 `main()` 一个函数 1007 行，状态、工具选择、错误处理、报告全糊在一起。

改造后：

| 文件 | 改造前 | 改造后 |
|---|---|---|
| `mcp_server/server.py` | 1134 行 | 201 行 |
| `runtime/session.py` | — | 8 个阶段方法，单方法 25–130 行 |
| `runtime/standalone.py` | 1101 行 | 33 行（纯组装） |

测试从 60 个涨到 92 个，全绿；`ruff check` 干净。

---

## 一、新目录结构

```
runtime/
  task.py        TaskContext：约束/产物/尝试/决策/待办的结构化视图
  store.py       EventStore：append-only 事件流（MySQL + JSONL 降级）
  gates.py       四层门控：input / execution / result / publish
  toolset.py     5 个工具原语的薄包装 + 共享文件读写
  session.py     TaskSession：一个阶段一个方法
  standalone.py  run_standalone：只负责组装
evaluator/
  verdict.py     IndependentEvaluator：只读、只判、不写项目文件
```

依赖方向单向：`server.py → standalone → session → {task, store, gates, toolset, evaluator}`。
下层不反向上层。

---

## 二、四个机制怎么用

### 1. 事件流（外部状态机）

`task_states` 保留为「当前快照」，新增 `task_events` 作为「全部历史」：

```sql
CREATE TABLE task_events (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  task_id VARCHAR(128) NOT NULL,
  seq INT NOT NULL,
  kind VARCHAR(32) NOT NULL,
  payload JSON DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_task_seq (task_id, seq),
  INDEX idx_kind (kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
```

兼容 MySQL 5.7，没用 CTE、窗口函数、`JSON_TABLE`。

- 每次 `transition()` 自动追加一条 `stage_change`，是唯一的状态写入口；
- 门控拒绝、工具调用、补丁、判定、熔断、人工介入都有独立 kind；
- DB 连不上时自动降级写 `.agent_events/{task_id}.jsonl`，不阻塞任务；
- 回放：`EventStore.replay(task_id)` 返回按 seq 排序的完整事件列表。

查一次任务发生过什么：

```sql
SELECT seq, kind, payload, created_at
FROM task_events WHERE task_id = 'standalone_xxx' ORDER BY seq;
```

### 2. 四层门控

| 层 | 函数 | 拦什么 |
|---|---|---|
| 输入 | `input_gate` | 空目标、超长目标、路径不存在、未知模式、纯占位词需求 |
| 执行 | `execution_gate` | 路径越界、13 类不可逆命令（`rm -rf /`、`drop database`、`git push --force` 等） |
| 结果 | `result_gate` | 没有测试证据就宣称完成 |
| 发布 | `publish_gate` | 生产环境变更、测试未过、无写权限 |

默认 `observe`：只记录 `allowed/reason`，不改变既有行为。

切强制：

```powershell
$env:MAS_GATE_MODE = "enforce"
```

建议先跑一周 observe，看 `task_events` 里 `kind='approval'` 的误报率，再切 enforce。

### 3. 独立评估器

`WEB_TESTING` 阶段不再自己解释 pytest 输出，改为：

```python
verdict = IndependentEvaluator(project_path, adapter, command_runner).run_tests(cmd)
```

`Verdict` 带 `passed / reason / source / evidence / duration`，并整条写进 `verdict` 事件。
评估器**不写任何项目文件**，这一点有测试守着。

### 4. TaskContext（往返无损）

旧代码读写的是裸 dict，新模型必须能无损还原：

```python
ctx = TaskContext.from_legacy(task_id, legacy)
assert ctx.to_legacy() == legacy   # 有测试
```

未识别的键进 `extra` 原样透传，`healing_attempts` 保留原始 dict，
所以改造期间老逻辑读到的数据完全没变。

---

## 三、编排怎么拆的

```python
def run(self):
    if not self.prepare():        # 参数、路径、输入门控、建任务
        return 1
    while self.iteration < 5:
        self._load_turn_state()   # 从状态机读快照
        self._check_fix_build_loop()
        outcome = self._dispatch_stage()
        if outcome == STOP: break
        if outcome == CONTINUE: continue
        self._generic_tool_decision()   # 只有需要模型介入时才走这里
    self._finish()
```

阶段分派：

| 状态 | 方法 | 谁在干活 |
|---|---|---|
| `requirement_analysis` | `_stage_requirement_analysis` | 模型规划文件树 |
| `code_construction` | `_stage_code_construction` | 模型出码，动作块落盘 |
| `web_testing` | `_stage_web_testing` | **脚本**：语法门禁 + 评估器跑测试 |
| `self_healing` | `_stage_self_healing` | 先查 RSI 宏技能，未命中才调模型 |
| `delivery_completed` | `_stage_delivery_completed` | 脚本：遥测 + 技能合成 |

这正是报告说的分层：**能确定性执行的阶段不让模型介入**，
只有「需要判断」的节点才调用 LLM。

---

## 四、没做的事（明确的边界）

1. **没引入 A2A**：现有 5 个工具原语够用，加协议只增加故障面。
2. **没上 LangGraph**：状态机已经在 MySQL 里，再套一层图编排会双写状态。
3. **没改能力目录、没按 L1–L5 跳级补全**：先把编排层修干净。
4. **门控默认 observe，没强制**：切 enforce 会改变既有行为，需要你确认。
5. **`telemetry_steps` 仍然是空列表**：原代码就没填，属于既有缺陷，这次没顺手改。
6. **真实 LLM 端到端没跑**：`.env` 指向 `127.0.0.1:8000`，该端口当前没有服务。
   编排链路是用注入的假模型验证的（create 模式全链路到 `delivery_completed`）。

---

## 五、怎么验证

```powershell
cd D:\Python\Agent\company-ai-toolkit
.\.venv-run\Scripts\python.exe -m pytest -q          # 92 passed
.\.venv-run\Scripts\python.exe -m ruff check runtime evaluator mcp_server\server.py
```

门控留痕冒烟（不调用模型）：

```powershell
.\.venv-run\Scripts\python.exe -m mcp_server.server `
  --project D:\tmp\__no_such_project__ --task "修复登录bug"
# 退出码 1，task_events 里有 task_created + human_interrupt 两条
```

---

## 六、本地 LLM 起来之后的真实回归

```powershell
# 1. 确认模型服务
curl http://127.0.0.1:8000/v1/models

# 2. 换到 enforce 观察一轮（可选）
$env:MAS_GATE_MODE = "enforce"

# 3. 跑一个真实小项目
.\.venv-run\Scripts\python.exe -m mcp_server.server `
  --project D:\tmp\demo --task "修复 test_main.py 里的失败用例"
```

跑完核对两处：

```sql
SELECT seq, kind, payload FROM task_events WHERE task_id='<新任务ID>' ORDER BY seq;
```

事件序列应该能完整讲出这次任务做了什么决策、在哪一步被拦、
哪一次判定来自评估器而不是模型自述。

---

## 七、团队规范回填：唯一一份 HARNESS.md

### 为什么不是每轮生成一份

按任务/轮次生成规范文件，跑二十轮就有二十个近似文件，
既不能当规范用，也没法进 git review。所以：

- **全局唯一**：`<项目根>/HARNESS.md`，不按 task_id 或时间戳拆文件；
- **原地回填**：每轮任务结束读旧文件 → 合并 → 原子替换，不重写历史；
- **带时间戳**：每条有首次时间 + `出现 N 次 · 最近 …`，文件头有 `最后更新`；
- **同结论合并**：以「小节 + 标题」为 key，重复出现只加计数，不新增行。

需要跨项目共用一份时，设 `MAS_HARNESS_PATH=<绝对路径>` 覆盖位置。

### 写：事件流 → 规范（确定性映射，不调模型）

`runtime/lineage.py::derive_rules` 按固定规则从事件流派生，最多 5 类：

| 触发条件 | 沉淀到 | 规范标题 |
|---|---|---|
| SUCCESS 且有过 verdict | 已验证有效的做法 | 先验证后交付 |
| 走了 self_healing 且最终成功 | 已验证有效的做法 | 自愈先定位再修复 |
| `patch_applied.skill != llm` | 已验证有效的做法 | 快车道优先于模型 |
| 有 `llm_error` | 被门禁拦下的错误模式 | 模型阶段必须硬化 |
| 有 blocked patch 或失败 verdict | 被门禁拦下的错误模式 | 生成物必须是纯代码 |
| 未闭环 | 待观察 / 待补强 | 未闭环任务需人工 |

### 读：下一轮先读规范

`TaskSession.load_agents_instructions` 在首轮加载 AGENTS.md（人写）+
HARNESS.md（事件沉淀），拼进 `custom_rules` 注入 developer / fixer prompt。
`load_rules(max_chars=600)` 有硬上限，规范是附加约束，不能把 prompt 预算挤爆。

### 验证

```powershell
.\.venv-run\Scripts\python.exe -m pytest tests\test_harness_ledger.py -q
```

实测：同一目录连跑 4 次 create，目录里始终只有一份 HARNESS.md，
「先验证后交付」一行、`出现 4 次`，第二次起日志出现
`[Harness] 已加载 HARNESS.md 团队规范（历轮沉淀）`。
