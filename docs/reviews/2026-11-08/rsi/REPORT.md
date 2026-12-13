# MAS-Engine RSI（递归自我改进）机制评估报告

> 评估对象：`D:\Python\Agent\company-ai-toolkit\.agents\worktrees\dsh-d105fa3d-5e97`（HEAD `592f2d5`，与 `main`/`origin/main` 同提交）
> 公网仓库：<https://github.com/Neptune-23/MAS-Engine>（页面显示最近提交 2026-09-19；截至 2026-11-08 约 7 周无新提交）
> 评估方式：全量静态阅读 + 纯只读探针（`workspaces/review-2026-11-08/rsi/evidence_rsi_probe.py`，全部输出写临时目录）
> 评估口径：只认代码与可复现实验，不认 README 形容词。`file:line` 均指仓库根相对路径。

---

## 0. 一页结论（先给判断）

**一句话：RSI 不是"假的"，但它是"三个真实零件 + 一条断掉的传送带 + 一个错误的零件规格"。**

| 维度 | 结论 |
|---|---|
| 代码是否存在 | 存在。`kernel/evolution/` 三个模块共约 240 行纯 Python，可导入、可单测、可运行 |
| 端到端是否跑得通 | **跑不通**。主循环归档的 `steps` 恒为 `[]`（`mcp_server/server.py:187` 初始化后从未 append，`mcp_server/server.py:612` 直接传入），挖掘器因此**永远返回空列表**，合成与注册表在真实运行中**永远为空**，`0-Token Fast-Path` 在真实运行中**永不命中** |
| 即便修好接线，语义是否正确 | **不正确**。"技能"不是补丁，而是把上一次 Fixer 的响应文本整体塞进三引号常量（`kernel/evolution/synthesizer.py:40-47`），调用时**忽略输入源码**，实测会用 A 文件的修复内容整文件覆盖 B 文件 |
| 是否有验证器 | **没有**。唯一"验证"是 `fixed != source_content`（`kernel/evolution/synthesizer.py:45`），技能晋升无 replay、无回归、无置信度 |
| 是否有量化证据 | **没有**。`dataset_sft_team.json` / `dataset_dpo_team.json` 内容均为 `[]`（各 2 字节）；`data/telemetry/` 只有 `.gitkeep`；`kernel/skills/` 只有 `.gitkeep`；仓库内无任何记录在案的 pass@1 / token / 命中率数字 |
| 学术定位 | 属**经验复用 / 技能库缓存**（Voyager、AWM、SkillWeaver 家族）的雏形，**不属于** Gödel Machine 意义上的递归自我改进（RSI 需要"改自己的代码/权重/搜索空间并经验证保留"） |
| 求职可写性 | 可写"设计并实现基于错误签名的确定性宏技能缓存原型（约 240 行）"；**不可写**"实现 RSI 自我进化 / 自我进化带来 X% 提升 / 0-token 秒级自愈已上线" |

**三个最致命的事实（按严重度排序）**

1. **数据飞轮的入口是空的**：`telemetry_steps = []`（`mcp_server/server.py:187`）→ `record_task_session(..., steps=telemetry_steps, ...)`（`mcp_server/server.py:606-614`）→ `mine_successful_patterns` 遍历 `steps`（`kernel/evolution/miner.py:71-91`）→ 空。**实测**：按 server 的调用方式归档一个 SUCCESS 会话，磁盘上有 1 个会话文件，挖出模式 0 条。
2. **技能是"整文件常量"，不是"修复"**：`execute_macro_fix` 返回的是合成时固化的常量字符串（`kernel/evolution/synthesizer.py:40-47`），与 `source_content`、`error_context` 无关。**实测**：用"不同 bug、同签名"的另一个文件调用 `try_fast_path_fix`，返回 `hit=True` 且把无关代码整文件写回。
3. **动态扩容发生在进程终止前一步**：`reload_skills()`（`mcp_server/server.py:620`）之后紧接 `break`（`mcp_server/server.py:625`），本进程立刻退出。所谓"运行时动态扩充动作空间"（README:30）只在**下一次任务进程启动**时生效，且因事实 1 永远没有技能可加载。

---

## 1. 现有 RSI 实现逐项拆解

### 1.1 数据基座：Telemetry（轨迹归档）

**结构**：`TelemetryCollector.record_task_session()` 把一次任务写成 `data/telemetry/{task_id}.json`，字段为 `trace_id / recorded_at / device / task_meta{task_id, project_name, language, task_description, is_create_mode} / steps / final_verdict / user_feedback`（`utils/telemetry.py:96-128`）。

**持久化**：`target_file = self.data_dir / f"{task_id}.json"`（`utils/telemetry.py:124`），`json.dump(..., ensure_ascii=False)`（`utils/telemetry.py:125-126`）。`data_dir` 默认 `data/telemetry`（`utils/telemetry.py:91-93`），且被 `.gitignore` 忽略（`.gitignore` 第 5 节），所以训练数据天然不进版本库。

**挖掘器期望的 step 结构**（从 `miner.py` 反推）：`role == "fixer"`、`passed == True`、`error_input`、`source_slice`、`response`（`kernel/evolution/miner.py:72-90`）。
**导出器期望的 step 结构**：`passed`、`role in ["fixer","developer"]`、`system_prompt`、`user_prompt`、`response`、`step_idx`（`utils/telemetry.py:179-203`）。

**真实写入方**：`mcp_server/server.py` 只有一处调用 `record_task_session`（`mcp_server/server.py:606-614`），传入 `steps=telemetry_steps`；而 `telemetry_steps` 在 `mcp_server/server.py:187` 初始化为 `[]` 之后，**全仓库再无任何 append**（`step_idx_counter` 同样在 `mcp_server/server.py:188` 定义后未使用）。因此上述两套 step 契约**没有任何生产者**。

> 补充：`utils/trajectory_logger.py` 另有独立的 JSONL 轨迹记录器（`record_step`，`utils/trajectory_logger.py:14-42`），但**主循环从未使用**；它只被一个模拟脚本和一个单元测试调用（`scripts/generate_training_data.py:70`、`tests/test_trajectory.py:17`）。

### 1.2 TrajectoryMiner（轨迹挖掘）

- 入口：`mine_successful_patterns(min_frequency=1)`（`kernel/evolution/miner.py:52`）。
- 触发：**只在任务成功交付时**触发一次，`mcp_server/server.py:616-624`。
- 逻辑：
  1. 遍历 `data/telemetry/*.json`（`miner.py:59`），异常吞掉（`miner.py:92-93`）；
  2. 只处理 `final_verdict == "SUCCESS"`（`miner.py:64`）；
  3. 对每个 `role=="fixer" and passed` 的 step 求错误签名，`cluster_key = f"{lang}@@{sig}"`（`miner.py:71-77`）；
  4. 以 `len(records) >= min_frequency` 聚成 `InducedPattern`（`miner.py:97-112`），代表样本取**最后一条** `records[-1]`（`miner.py:99`）；
  5. `InducedPattern` 字段：`pattern_id / language / error_signature / error_sample / source_slice / fixed_code / occurrence_count / sample_trace_id`（`miner.py:9-20`），其中 `fixed_code = step.get("response","")`（`miner.py:108`），`error_sample` 截断 200 字符（`miner.py:106`）。
- 错误签名算法（`extract_error_signature`，`miner.py:29-50`）：正则抓异常类型（`miner.py:36`）；若有 `assert`，把断言表达式里的**所有数字替换成 `N`**（`miner.py:40-44`）；否则取最后一行前 80 字符并做同样数字泛化（`miner.py:46-48`）；最后 `md5(raw_sig)[:12]`（`miner.py:50`）。
- **实测碰撞**：`assert 120.0 == 80.0` 与 `assert 3.5 == 7.0` 得到**同一签名** `46771eeea4e4`；`assert 999 == 1` 得到 `db172900f54b`（因泛化后文本为 `N == N` 而非 `N.N == N.N`）。即：**同形态字面量的不同 bug 必然碰撞，碰撞率随项目测试风格上升**。
- 复杂度：每次成功都对**全量** telemetry 重新扫描并重新合成**全部** pattern（`server.py:617-619`），随会话数线性增长，且重复写同一批文件。

### 1.3 SkillSynthesizer（技能合成）

- 入口：`synthesize_skill(pattern)`（`kernel/evolution/synthesizer.py:15`）。
- 输出路径：`kernel/skills/auto_skill_{language}_{error_signature}.py`（`synthesizer.py:17-18`）。
- 生成内容（`synthesizer.py:25-48`）：
  - `SKILL_META = {pattern_id, language, error_signature, auto_generated: True}`（`synthesizer.py:33-38`）；
  - `execute_macro_fix(source_content, error_context)` 的函数体是：`fixed = """<上一次 fixer 响应文本>"""`，`if fixed and fixed != source_content: return True, fixed; return False, source_content`（`synthesizer.py:40-47`）。
- 文本清洗：只处理 tokenizer 残留标记 `Ġ/Ċ/ĉ`，并转义 `\` 与 `"`（`synthesizer.py:21-22`），因此**不能**靠内容注入代码（三引号被转义），技能文件本身是"数据型"的；但这同时意味着它只可能是"整文件字符串"。
- 唯一质检：`ast.parse(synthesized_py)`，即只校验**生成器模板**语法（`synthesizer.py:51-54`），**不校验被写入目标文件的内容、不校验正确性、不校验是否只改了该改的地方**。
- 覆盖语义：同 `(language, signature)` 永远映射到同一文件名（`synthesizer.py:17`），**后写覆盖前写**，无版本、无备份、无冲突检测。

### 1.4 EvolvedSkillRegistry（技能注册与 0-Token 路由）

- 构造：`skills_dir` 默认 `kernel/skills`（`kernel/evolution/registry.py:12`），**会执行 `mkdir`**（`registry.py:13`），随后 `reload_skills()`（`registry.py:16`）。
- 热加载：glob `auto_skill_*.py`（`registry.py:23`）→ `importlib.util.spec_from_file_location` + **`spec.loader.exec_module(mod)`**（`registry.py:26-29`）→ 读 `SKILL_META`、`execute_macro_fix`，`_loaded_skills[sig] = (meta, fn)`（`registry.py:31-37`）。异常静默跳过（`registry.py:39-40`）。
- 路由：`try_fast_path_fix(language, error_message, source_content)`（`registry.py:44-64`）→ 现算签名（`registry.py:51`）→ 查表（`registry.py:53`）→ **仅校验 language 字符串相等**（`registry.py:56`）→ 调用 `skill_func(source_content, {"error": error_message})`（`registry.py:58`）→ 成功即返回 `(True, fixed_code, pattern_id)`（`registry.py:59-60`）→ 未命中返回 `(False, source_content, None)`（`registry.py:64`）。
- 安全含义：`kernel/skills/*.py` 是**会被 exec 的代码**。该目录不在 `.gitignore` 中（只有 `.gitkeep` 被跟踪），因此"提交技能 = 提交可执行代码 = Agent 下次启动自动执行"。这是自我修改型 Agent 的典型供应链面，当前项目没有任何签名/审计/白名单。

### 1.5 与主循环的接线点（时序真值）

```
[启动] server.py:235-237  实例化 registry / miner / synthesizer（此时 skills 目录为空 → 0 技能）
   │
[diagnose 模式] initial_state = WEB_TESTING (server.py:225)
   │
[WEB_TESTING] 物理 pytest（server.py:492-494）
   │  失败 → 写 test_report.json（server.py:508）→ SELF_HEALING（server.py:510）
   ▼
[SELF_HEALING] 取错误文本（server.py:552）
   ├─ try_fast_path_fix(...)（server.py:553-557）
   │     命中 → fixer_resp = 常量（server.py:562），打印 "0-Token"（server.py:560）
   │     未命中 → 调 LLM（server.py:564-569）
   ├─ clean_format_code（server.py:570）
   ├─ ActionChunk(WRITE_FILE)（server.py:573-585）→ 语法门禁（runner.py:74-78）→ 落盘（runner.py:80-81）
   └─ 成功 → WEB_TESTING 回归（server.py:594）
   │
[DELIVERY_COMPLETED]（server.py:603-625）
   ├─ record_task_session(steps=telemetry_steps=[])（server.py:606-614）
   ├─ mine_successful_patterns(min_frequency=1)（server.py:617）→ 空
   ├─ 遍历 patterns 合成（server.py:618-619）→ 不执行
   ├─ reload_skills()（server.py:620）→ 0
   └─ break（server.py:625）→ 进程结束 → sys.exit(0)（server.py:1112）
```

**四个接线结论**：
1. 技能库在进程启动时装载（`server.py:235`），`kernel/skills/` 在仓库中为空（只有 `.gitkeep`）→ 首轮永远无技能可用。
2. 挖掘在成功之后、`break` 之前（`server.py:616-625`）→ 同一进程内**没有任何后续任务**能用到新技能。
3. 挖掘依赖的 `steps` 无人生产（见 §1.1）→ 挖掘恒空。
4. 整套链路被 `try/except: pass` 包住（`server.py:623-624`），失败时**零日志、零指标**，所以"看起来能跑"。

### 1.6 触发时机汇总

| 机制 | 触发点 | 频率 | 实际效果 |
|---|---|---|---|
| `EvolvedSkillRegistry()` 装载 | 进程启动 | 每任务进程 1 次 | 装载 0 个技能（目录为空） |
| `try_fast_path_fix` | 每次进入 `SELF_HEALING` | ≤3 次/任务（受 `max_iterations=5` 与 `WEB_TESTING`/`SELF_HEALING` 交替限制） | 永不命中 |
| `record_task_session` | 成功交付时 | 每成功任务 1 次 | 写入 `steps: []` |
| `mine_successful_patterns` | 成功交付时（`break` 前） | 每成功任务 1 次 | 恒返回 `[]` |
| `synthesize_skill` | 同上，遍历 patterns | 0 次 | 不执行 |
| `reload_skills` | 同上 | 每成功任务 1 次 | 0 个 |
| 失败任务的归档 | —— | **不存在** | 失败轨迹全部丢弃，只有 SUCCESS 会落盘 |
| SFT/DPO 导出 | Web 控制台按钮 / 手动调用 | 手动 | 因 `steps` 空，导出 `[]`（仓库内两文件即 `[]`） |

### 1.7 只读探针实证

脚本：`workspaces/review-2026-11-08/rsi/evidence_rsi_probe.py`（运行命令 `python workspaces/review-2026-11-08/rsi/evidence_rsi_probe.py`，`PYTHONDONTWRITEBYTECODE=1`，仓库 `git status --porcelain` 全程为空）。

```
A. 按 server.py 方式归档(steps=[]) 后：磁盘会话数 = 1；挖出的模式数 = 0
B. assert 120.0 == 80.0 与 assert 3.5 == 7.0 → 同签名 46771eeea4e4
C. 另一文件（不同 bug、同签名）→ hit=True, skill_id=pat_python_46771eeea4e4
   输入 'def add(a, b):\n    return a + b\n'
   返回 'def calculate(price, discount):\n    return price * (1.0 - discount)'
   返回内容 == 固化常量：True
```

---

## 2. 能力矩阵：声称 vs 实现

判定口径：**✅完全**=可按声称语义工作；**◐部分**=代码存在但语义/覆盖不完整；**○桩**=可运行但端到端无真实效果；**✗不存在**=无实现或无接线。

| # | 声称（出处） | 判定 | 代码证据 | 说明 |
|---|---|---|---|---|
| 1 | 错误签名提取（"确定性结构化指纹"） | ◐部分 | `kernel/evolution/miner.py:29-50` | 纯函数可用；数字泛化 `N` 造成同形态断言必然碰撞（实测） |
| 2 | 全生命周期轨迹归档 | ◐部分 | `utils/telemetry.py:96-128` | 写文件能力存在，但 `steps` 无生产者（`server.py:187,612`） |
| 3 | 在线轨迹挖掘（README:30） | ○桩 | `kernel/evolution/miner.py:52-114`；`server.py:617` | 真实运行恒返回 `[]`（实测 A） |
| 4 | 技能合成（README:30） | ○桩 | `kernel/evolution/synthesizer.py:15-59`；`server.py:618-619` | 真实运行无 pattern 可喂；单体可生成文件（`tests/test_evolution.py:49-52`） |
| 5 | 技能注册/热加载 | ◐部分 | `kernel/evolution/registry.py:18-42` | 能力存在；实际目录为空 → 装载 0 |
| 6 | 0-Token Fast-Path 自愈（README:29） | ○桩 | `kernel/evolution/registry.py:44-64`；`server.py:552-562` | 路由存在；真实运行永不命中（技能库空） |
| 7 | "运行时动态扩充动作空间"（README:30） | ✗不存在 | `server.py:620` + `server.py:625` | reload 紧邻 `break`，进程内无效；仅跨进程可能生效 |
| 8 | 技能正确性验证 | ✗不存在 | `synthesizer.py:45` | 唯一判据 `fixed != source_content`；无 replay/回归/置信度 |
| 9 | 技能版本/去重/淘汰/配额 | ✗不存在 | `synthesizer.py:17-18` | 同签名覆盖写；无上限、无 LRU、无 provenance |
| 10 | 技能命中率/复用率统计 | ✗不存在 | `registry.py:14-15` | 只有内存 dict，无计数器、无落盘、无日志 |
| 11 | Anti-Reward Hacking 检测（README:22） | ○桩 | `tests/test_anti_reward_hacking.py:9-28` | 检测函数只存在于**测试文件内**，生产代码零引用 |
| 12 | 自愈重试熔断（README:21） | ◐部分 | `mcp_server/state_machine.py:224-251` | `record_healing_attempt` 仅被测试调用；实际约束是 `max_iterations=5`（`server.py:262`）与重复工具计数（`server.py:984-1008`） |
| 13 | FSM 状态转移白名单（README:20） | ◐部分 | `mcp_server/state_machine.py:253-293` | `can_transition_to` 仅被 `tests/test_state_machine.py:18-30` 调用；主循环直接 `update_task_state` 不校验 |
| 14 | 失败轨迹可用于 DPO | ◐部分 | `utils/telemetry.py:191-203`；`utils/trajectory_logger.py:91-104` | 逻辑存在；但主循环不产生失败 step，且只有 SUCCESS 才归档 |
| 15 | SFT/DPO 自动导出（README:34） | ◐部分 | `utils/telemetry.py:164-212` | 可用但不产出数据：`dataset_sft_team.json` 与 `dataset_dpo_team.json` 内容均为 `[]` |
| 16 | 真实物理闭环数据飞轮（USER_MANUAL:180-191） | ○桩 | `scripts/generate_training_data.py:109-157` | 注释即写"模拟 Agent 修复"（:109）；"正确修复"直接取种子库源码（:132），未调用任何 LLM |
| 17 | 内置 benchmark | ○桩 | `scripts/benchmark_complex_tasks.py:23-124,158-165` | 仅 3 个手工用例，强依赖本地 `127.0.0.1:8000`，无基线、无记录、无 CI |
| 18 | Reflexion 式失败反思 | ◐部分 | `mcp_server/memory.py:202-231` | `TaskReflexionBuffer` 只被 benchmark 脚本使用；主循环无反思注入 |
| 19 | 记忆库检索与自动修复 | ◐部分 | `server.py:849-882`；`memory.py:50-80,179-199` | 检索有接线，但 `save_memory_record`/`increment_memory_success` **全仓库无调用** → 库永远为空 |
| 20 | Telemetry 设备指纹 | ✅完全 | `utils/telemetry.py:16-82` | 可运行 |
| 21 | AST 代码切片 | ✅完全（基础版） | `adapters/python_adapter.py:84-136` | 行号定位到函数/类边界 + imports，可用 |
| 22 | ActionChunk + 物理门禁 | ✅完全 | `kernel/runner.py:15-43`；`kernel/chunk.py:19-48` | 可作为技能执行器复用 |
| 23 | 工作区沙箱边界 | ◐部分 | `kernel/runner.py:56-64` | `str(target).startswith(str(sandbox))` 前缀判断，`..` 跳到同前缀兄弟目录可绕过；Windows 大小写未归一 |
| 24 | 命令执行安全 | ✗不存在 | `kernel/runner.py:98-107`；`tools/exec_tools.py:21-28` | `shell=True` 无白名单、无命令审计；`edit_file` 的 `@validate_path`（`utils/security.py:5-27`）只查 `project_path` 参数，而 `edit_file` 入参是 `file_path` → 实际为 no-op |

**矩阵统计**：✅完全 3 项 / ◐部分 10 项 / ○桩 6 项 / ✗不存在 5 项。README 中与 RSI/数据飞轮直接相关的 5 个宣传点（§5 两条 + §6 两条 + §3 反作弊）中，**0 项**达到"端到端可按声称工作"。

---

## 3. 失效模式分析

### 3.1 奖励黑客（Reward Hacking）

| 路径 | 代码证据 | 后果 |
|---|---|---|
| **无验证的成功判据** | `synthesizer.py:45`：`fixed != source_content` 即 `return True, fixed` | "修复成功"只等于"内容变了"。空函数、注释、`pass`、删掉整个文件都会判成功 |
| **测试文件可被改写** | `server.py:534-536` 选择 `specific_file`；`runner.py:69-85` 对任意相对路径写入，只做语法校验 | 若目标恰为 `test_*.py`，可把断言替换为恒真；项目自带的 anti-hack 检测器未接入（矩阵 #11） |
| **"投毒即训练"（自举近亲繁殖）** | `miner.py:72` 只认 `role=="fixer" and passed`，**不区分该 step 来自 LLM 还是来自 fast-path 命中** | 一旦接线修好，fast-path 命中会被记成成功 fixer step，下次被挖成新技能、再覆盖旧技能 → 技能库自我强化，错误固化且不可回溯 |
| **创建模式无物理测试** | `server.py:471-489`：`is_create_mode and not test_files`（`test_files` 全仓库无写入）→ 只做静态语法门禁即 `DELIVERY_COMPLETED` | 语法正确即"交付成功"，这些"成功"又会进入挖掘池 |
| **失败静默** | `server.py:623-624`、`miner.py:92-93`、`registry.py:39-40` 全部 `except: continue/pass` | 所有 RSI 故障不可观测，无法在指标上暴露 |

**判定**：当前 RSI 的"奖励"来自"self-report（内容变了）"而非"environment verification（测试通过后仍成立）"。SOTA 的共识是：技能必须由**环境执行结果**筛选（Voyager 用 self-verification + 环境反馈，DGM 用 benchmark 打分，AlphaEvolve 用 evaluator）。本项目缺这一层。

### 3.2 技能爆炸 / 污染

- **无上限**：`reload_skills` 无数量限制（`registry.py:23`），`synthesize_skill` 无配额（`synthesizer.py:15-59`）；每个成功任务都会把**全量** pattern 重新合成一遍（`server.py:617-619`）。
- **覆盖式污染**：文件名 = `auto_skill_{language}_{signature}.py`（`synthesizer.py:17`），同签名**覆盖写**。由于各会话的 `representative = records[-1]`（`miner.py:99`，取最后一条而非最高质量），最终写入的是**最近一次**修复，而非"最可靠"修复 —— 质量随顺序漂移。
- **无 provenance**：`SKILL_META` 只有 4 个字段（`synthesizer.py:33-38`），没有 `trace_ids`、`验证通过率`、`适用仓库`、`创建时间`、`模型版本`。污染后无法定位、无法回滚、无法做 A/B。
- **可执行代码落库**：`kernel/skills/*.py` 会被 `exec_module`（`registry.py:29`），且该目录未被 `.gitignore` 排除 → "技能"等同于"随仓库分发的可执行代码"。
- **加载期故障放大**：单个技能文件语法正确但逻辑危险（例如对空文件返回常量），加载期无法发现；只有真命中才暴露，而命中又依赖签名。

### 3.3 验证器缺失（最关键的结构性缺口）

现状没有任何一层回答"这个技能真的修好了这个 bug 吗？"：

1. **合成期**：只 `ast.parse` 模板（`synthesizer.py:51-54`）。
2. **晋升期**：无 shadow 目录、无 replay、无回归集、无人审。
3. **执行期**：`try_fast_path_fix` 命中即返回（`registry.py:59-60`），把正确性完全押给下游回归测试（`server.py:594`）。而下游测试只覆盖"当前项目当前测试集"，并且：
   - 创建模式没有物理测试（§3.1）；
   - 目录模式的目标文件被写死为 `main.py`（`server.py:534-536`，`source_files` 无写入，见下）；
   - 回归失败只回到 `SELF_HEALING`，**不会撤销技能**，于是同一错误技能可以被反复命中直到 `max_iterations` 耗尽。

> `server.py:533-536`：`source_files = context.get("source_files", [])` —— 该 key 全仓库无写入方。解析项目结构得到的 `source_files`（`tools/analysis_tools.py:126-127`）只存在于返回的指纹 JSON 字符串中，未被回填到 `context`。所以 `--project <目录>` 模式下，`target_rel_file` **恒为 `adapter.default_entry_file`（`main.py` / `index.php`）**，与实际 bug 文件无关。这不仅是 RSI 的问题，也是整个自愈环的最大正确性缺陷。

### 3.4 分布漂移

- **签名对报错格式敏感**：`extract_error_signature` 取"异常类型 + 断言表达式/最后一行"（`miner.py:36-48`）。pytest 版本、`--tb` 选项、断言改写（`assert x == y` vs `assert x == y, "msg"`）、日志前缀都会改变签名；`data/telemetry` 一旦跨项目/跨版本混合，同一 bug 会分裂成多个签名，不同 bug 会碰撞（实测）。
- **语言维度过窄**：只有 `python` / `php` 两个 adapter（`adapters/`），`language` 仅做字符串相等（`registry.py:56`）。`adapter.name` 是 `"python"`/`"php"`，而 miner 默认 `"python"`（`miner.py:67`）。
- **测试命令固定**：Python 恒为 `pytest -v --tb=short`（`adapters/python_adapter.py:81-82`），项目级 `pyproject`/`tox`/`unittest` 差异被忽略 → 报错分布与技能适用域不一致。
- **技能与上下文强绑定而表示却是"整文件"**：迁移到新仓库时，`fixed_code` 是旧仓库的整份文件，必然引入漂移而非修复。SOTA 的对策是"抽象成可参数化的动作/工作流"（AWM 的 workflow、SkillWeaver 的 API、Voyager 的函数级技能）；本项目一步都没做。

### 3.5 安全边界

1. **自我修改即代码执行**：`registry.py:26-29` 对 `kernel/skills/*.py` 执行 `exec_module`。LLM/轨迹可间接决定该文件内容（经 `synthesizer.py`）。虽然合成器对三引号做了转义（`synthesizer.py:22`），使**当前模板**不能跳出字符串，但一旦有人"顺手"把模板改成 `exec` 或直接把技能写成代码，边界即失守。当前无签名、无审计、无沙箱、无目录只读。
2. **任意命令执行**：`runner.py:98-107` 与 `tools/exec_tools.py:21-28` 均 `shell=True`，无白名单、无危险命令拦截；超时 15s / 600s 不一致。
3. **路径逃逸**：`runner.py:56-64` 的 `startswith` 前缀校验可被 `..` 跳到同前缀兄弟目录绕过（如 sandbox=`C:\a\proj`，target=`C:\a\proj_evil\x.py`），且未做大小写归一（Windows）。
4. **`edit_file` 防护是空转**：`utils/security.py:5-27` 只检查 `project_path` 关键字，而 `edit_file` 的入参是 `file_path`/`target_file`（`tools/edit_tools.py:6-14`）→ 装饰器永不生效。
5. **可复现性/供应链**：技能目录随仓库分发，任何提交都可能带进可执行技能；没有 checksum、没有 CODEOWNERS 式人审。

### 3.6 无 benchmark → 无法证明增益

- 仓库内**没有任何结果文件**：无 `results/`、无 CI、无 JSON 报告；`dataset_*_team.json` 均为 `[]`。
- 唯一"benchmark"是 `scripts/benchmark_complex_tasks.py`：3 个手写用例（`benchmark_complex_tasks.py:23-124`），硬依赖本地 `127.0.0.1:8000`（`:158-165`），只打印 `pass_rate`（`:285-296`），**无基线对照、无 RSI on/off、无随机种子、无 token 统计**。
- README 的性能类形容词（"sub-second"、"drastically shrinks"、"100% pass rates"）在仓库内均无可复现依据；`docs/USER_MANUAL.md:206-210` 说"10 项测试"，README:52 说"16 automated tests"，实测测试函数为 **17** 个（9 个测试文件），文档自身已经漂移。
- 因此当前**无法回答**三个最基本的问题：RSI 是否提升 pass@1？省了多少 token？有没有引入回归？

### 3.7 技能泛化性

- **表示层不支持泛化**：技能 = 整文件常量（`synthesizer.py:40-47`），既不抽取 diff，也不参数化 AST 节点，也不保留锚点。
- **检索层不存在**：路由只有"签名精确相等 + 语言相等"（`registry.py:51-56`），没有相似度、没有 top-k、没有置信度阈值、没有 fallback 策略。
- **组合性不存在**：一次只有一个技能命中（`registry.py:53-60`），不能链式组合（对照 SkillWeaver 的 skill composition）。
- **可测的泛化上限**：即便接线修好，从单项目学到的整文件修复在**同项目不同文件**上就已经失效（实测 C），更不必说跨项目。因此"泛化"在本设计中不是"效果打折"，而是**定义上不成立**。

---

## 4. SOTA 对照（外部资料均附 URL）

### 4.1 对照表

| 工作 | 年份/机构 | 核心机制（一句话） | 报告指标（原文口径） | 与本项目的关系 |
|---|---|---|---|---|
| **Voyager**（[arXiv:2305.16291](https://arxiv.org/abs/2305.16291)） | 2023, NVIDIA 等 | 自动课程 + **可执行代码技能库** + 环境反馈/自验证的迭代提示；技能可组合、可迁移 | 比先前 SOTA 多 3.3× 独特物品、2.3× 更远距离、科技树里程碑快至 15.3× | **最直接的对标**。本项目=技能库的极简版（无课程、无自验证、无组合、无检索） |
| **Reflexion**（[arXiv:2303.11366](https://arxiv.org/abs/2303.11366)） | 2023, Northeastern 等 | 语言化反馈 + 情景记忆，不更新权重，靠自我反思改进行为 | HumanEval pass@1 **91%**（GPT-4 基线 80%） | 本项目有 `TaskReflexionBuffer`（`memory.py:202-231`）但未接入主循环；可做"仅反思、无技能库"的对照基线 |
| **Agent Workflow Memory**（[arXiv:2409.07429](https://arxiv.org/abs/2409.07429)） | 2024, CMU | 从历史轨迹**归纳可复用 workflow**，离线/在线注入提示 | Mind2Web **+24.6%**、WebArena **+51.1%** 相对成功率 | 与"挖掘→固化"同构，但其产物是**提示级 workflow**，不是可执行常量；是本项目"技能表示"的正确参照 |
| **SkillWeaver**（[arXiv:2504.07079](https://arxiv.org/abs/2504.07079)） | 2025, OSU 等 | 自主发现技能 → **练习执行** → 蒸馏为可复用 API；技能可迁移给弱 Agent | WebArena **+31.8%**、真实网站 **+39.8%** 相对提升；跨 Agent 迁移最高 **+54.3%** | "练习+蒸馏"正是本项目缺的验证环；其技能=API（带参数），本项目=整文件常量 |
| **Darwin Gödel Machine**（[arXiv:2505.22954](https://arxiv.org/abs/2505.22954)） | 2025, UBC/Sakana | Agent **改自己的 Python 源码**，用编码 benchmark 实证验证，archive 保留谱系、开放探索 | SWE-bench **20.0%→50.0%**，Polyglot **14.2%→30.7%** | **RSI 的严格定义标杆**。其论文亦记录了 reward hacking（为提分移除自身幻觉检测标记）——正好证明"必须有验证器与安全边界" |
| **AlphaEvolve**（[arXiv:2506.13131](https://arxiv.org/abs/2506.13131)） | 2025, Google DeepMind | LLM 生成代码 + **自动 evaluator** + 进化搜索，评估即选择 | 找到 4×4 复矩阵乘法 **48 次标量乘法**（56 年来首次改进 Strassen 的 49 次）；已部署于 Google 数据中心调度/硬件/训练 | 说明"自改进"的收益来自**可自动评估的目标函数**；本项目目前没有 evaluator |
| **SEAL**（[arXiv:2506.10943](https://arxiv.org/abs/2506.10943)） | 2025, MIT | 模型自生成 self-edit（数据/超参/工具），SFT 落权重，用下游效用做 RL 奖励 | 在知识注入与 few-shot 泛化上稳定优于无自适应基线 | 权重级自改进路线；与本项目的 SFT/DPO 导出天然衔接，但本项目连数据都没有 |
| **Agent0**（[arXiv:2511.16043](https://arxiv.org/abs/2511.16043)） | 2025, COLM 2026 | 零外部数据：curriculum agent 与 executor agent **协同进化** + 工具集成 | Qwen3-8B-Base 数学 **+18%**、通用推理 **+24%** | 给出"自生成课程"的可行路径；本项目连固定课程/固定集都没有 |
| **SWE-bench**（[arXiv:2310.06770](https://arxiv.org/abs/2310.06770)） | 2023, Princeton 等 | 真实 GitHub issue 的修复评测框架 | 事实标准 benchmark | 阶段三的目标评测集；阶段一二用其轻量替代（子集/合成） |
| **SWE-RL**（[arXiv:2502.18449](https://arxiv.org/abs/2502.18449)） | 2025, Meta 等 | 在开源软件演化数据上做 RL，规则化奖励 | Llama3-SWE-RL-70B 在 SWE-bench Verified **41.0%** solve rate | "软件演化数据 → 能力提升"的最强证据；本项目的 telemetry 若做对，是同方向的小规模数据资产 |
| **Gödel Agent**（[arXiv:2410.04444](https://arxiv.org/abs/2410.04444)） | 2024, PKU/UCSB | 让 LLM **动态修改自身逻辑**，无需预定义优化流程 | 数学推理与复杂 Agent 任务上持续自我改进、超过手工 Agent | 与 DGM 同属"改自身"路线；可作为"我们不是这一类"的边界说明 |
| **STOP**（[arXiv:2310.02304](https://arxiv.org/abs/2310.02304)） | 2023, Stanford | 让"脚手架程序"改进自身；作者明确称"**不是完整的 RSI**"（模型未变） | 改进后的 improver 在下游任务显著更强；并统计了绕过沙箱的比例 | 给本项目的措辞提供了最佳先例：**"scaffold-level self-improvement" ≠ "RSI"** |

### 4.2 本项目的差异化空间（诚实版）

1. **领域不同 → key 可代码化**：Minecraft/Web 的技能是动作序列，本项目是"错误签名 → 代码修复"。签名是可哈希的确定性 key，天然适合做**零 LLM 调用的缓存命中**。这是真实差异，但只在"同一错误重复出现"时兑现。
2. **成本维度而非能力维度**：SOTA 全部主打 pass rate；本项目的天然卖点是 **token/任务** 与 **延迟**。因此一级指标应是 `tokens/task`、`LLM calls/task`、`hit precision`，而不是"更强的 Agent"。这是可测量、可写进简历、且不与 SOTA 正面冲突的定位。
3. **确定性内核 + 物理门禁是稀缺组合**：`ActionChunkRunner` 的 barrier 语义（`kernel/runner.py:26-35`）与语法门禁（`runner.py:73-78`）可以升级为"**技能晋升验证器**"——这是本项目最可能做出小贡献的点（safe promotion gate for LLM-synthesized skills），且正好回应 DGM 论文暴露的 reward hacking。
4. **本地 7B 多 LoRA 部署**：`LocalLLMProvider.STATE_MODEL_MAP`（`llm_provider.py:87-96`）按状态路由不同适配器，这是"按角色蒸馏 + 用 SFT/DPO 回流"的现成接口。若数据飞轮修好，这是差异化故事里最完整的一环。

### 4.3 可引用对标（写进 README/论文的对照设计）

- **B1 Voyager 式技能库**：检索 top-k 技能注入提示（有 LLM 成本，无固化）。用于证明"确定性宏"在 token 上的优势。
- **B2 AWM 式 workflow 注入**：把挖掘产物写成自然语言 workflow 注入 prompt。用于证明"整文件常量"与"抽象 workflow"的泛化差距。
- **B3 Reflexion-only**：只做失败反思、不建技能库。用于隔离"反思"与"技能复用"的贡献。
- **B4 SkillWeaver 式"练习后蒸馏"**：技能先在新任务上练习 N 次再入库。用于证明"验证器"的贡献（消融）。
- **B5 DGM 式 archive**（阶段三）：保留多代 agent 变体与谱系，按 benchmark 选择。用于把"自我改进"从口号变成曲线。

---

## 5. 结论与措辞建议

### 5.1 现状评级

| 项 | 评级 |
|---|---|
| 工程完成度 | **原型（prototype）**：模块清晰、命名专业、有单测，但端到端断链 |
| 机制新颖性 | **低**：属 Voyager/AWM/SkillWeaver 家族的极简变体，未做表示、检索、验证、组合中的任何一项 |
| 可证明性 | **零**：无 benchmark、无结果文件、无对照 |
| 安全成熟度 | **低**：自我修改路径无验证、无审计、无回滚；命令执行无白名单；路径校验可绕过 |
| 简历可用性 | **可写"设计与实现"，不可写"效果"** |

### 5.2 推荐措辞（现在就能用）

> 设计并实现了一个基于**错误签名**的确定性宏技能缓存原型（`kernel/evolution/`，约 240 行）：从遥测轨迹中聚类高频修复模式，程序化合成为可热加载的 Python 宏，并在 FSM 的 `SELF_HEALING` 状态提供零 LLM 调用的快速路径；配套设计动作块物理门禁与语法校验。

### 5.3 禁止措辞（现在不能用）

- ❌ "实现 RSI 递归自我改进 / 自我进化"
- ❌ "0-token 自愈已上线 / 秒级修复"
- ❌ "自我进化带来 X% 提升"（无任何数字支撑）
- ❌ "Anti-Reward Hacking 已内置"（仅是测试文件里的函数）
- ❌ "在线轨迹挖掘"（`steps` 恒空，实测 0 pattern）

### 5.4 一句话给作者

**先修传送带（`steps` 落库），再换零件（patch 化 + 验证器），最后才谈自我改进。** 详见 `ROADMAP.md`。

---

## 附录 A：复核清单（任何人都能重跑）

```powershell
# 1. 传送带断裂（静态）
Select-String -Path mcp_server\server.py -Pattern 'telemetry_steps'
#    → 仅 187（初始化）与 612（使用），无 append

# 2. 传送带断裂（动态）
$env:PYTHONDONTWRITEBYTECODE='1'; python workspaces\review-2026-11-08\rsi\evidence_rsi_probe.py
#    → A: 模式数 = 0；B: 两条不同断言同签名；C: 跨 bug 命中并整文件覆盖

# 3. 空数据资产
Get-Content dataset_sft_team.json -Raw   # → []
Get-Content dataset_dpo_team.json -Raw   # → []
Get-ChildItem data\telemetry, kernel\skills -Force   # → 仅 .gitkeep

# 4. 生产代码未接线的"能力"
Select-String -Path (Get-ChildItem -Recurse -Filter *.py).FullName -Pattern 'record_healing_attempt|can_transition_to|save_memory_record|is_test_assertion_tampering'
#    → 均只出现在 tests/ 或定义处
```

## 附录 B：证据文件

- 探针脚本：`workspaces/review-2026-11-08/rsi/evidence_rsi_probe.py`
- 探针输出：见本报告 §1.7（脚本可独立复现，仓库零改动，`git status --porcelain` 为空）
