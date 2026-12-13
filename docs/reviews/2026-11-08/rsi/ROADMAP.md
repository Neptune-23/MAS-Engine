# MAS-Engine RSI 演进路线图（可量化版）

> 配套报告：`workspaces/review-2026-11-08/rsi/REPORT.md`
> 前提：仓库当前状态为"零件真实、端到端断链、零量化证据"（见 REPORT §0–§3）。
> 原则：**先证明闭环，再谈泛化，最后才谈自我改进**；每一阶段都以"能在 README 里贴出的表"为交付物。
> 时间口径：1 人全职 + 本地 7B（或 DeepSeek API）可完成；标注的周数为**上限**，不是承诺。

---

## 0. 路线总览

| 阶段 | 时间 | 一句话目标 | 一级指标 | 退出标准（Gate） |
|---|---|---|---|---|
| **Gate 0** | 第 1 周（3–4 天） | 把断掉的传送带接上，让 RSI 第一次真正"动"起来 | 端到端产生技能的**比例** | 20 个任务跑完，≥3 条技能入库，≥1 条技能在第 2 轮被命中且任务通过 |
| **阶段一** | 0–1 月 | 最小可证明闭环 + 可信数字（MVE） | held-out **pass@1**、**tokens/task**、**skill precision** | MVE 表格进 README；C3 相对 C0：pass@1 不降且 tokens/task −30%，或 pass@1 +5pp；precision ≥0.85 |
| **阶段二** | 1–3 月 | 可泛化、可组合、可审计的技能库 | 跨项目迁移 Δ、复用率、回归率 | 120 任务 held-out pass@1 +8pp；跨项目 +3pp；回归率 <2%；4 组消融齐全 |
| **阶段三** | 3–6 月 | 脚手架级自进化（archive + evaluator）+ 可选权重级自改进 | 代际提升曲线、成本/提升 | 5 代 archive 在独立留出集上 +8pp，2 次独立复现；安全审计 0 事故 |

**为什么顺序不可换**：当前 `steps` 恒空（REPORT §1.1），任何"技能质量/泛化"优化都作用在空集上；先修数据与验证，否则后面所有指标都不可测。

---

## Gate 0：修传送带（第 1 周，必须先做，属于阶段一的 W1）

### G0-1 轨迹落库（阻断级）
- **问题**：`telemetry_steps = []`（`mcp_server/server.py:187`）→ `record_task_session(steps=telemetry_steps)`（`server.py:612`），全仓库无 append；实测挖掘恒 0。
- **改法**：在 `SELF_HEALING` 与 `WEB_TESTING` 两个状态各追加一条结构化 step：
  ```python
  telemetry_steps.append({
      "step_idx": len(telemetry_steps) + 1, "role": "fixer",
      "system_prompt": fixer_system, "user_prompt": fixer_user_prompt,
      "error_input": err_text, "source_slice": source_content[:2000],
      "response": fixer_resp, "source": "llm" | "skill",   # 关键：区分来源
      "passed": bool(regression_passed), "task_id": task_id,
  })
  ```
- **验收**：连续跑 20 个注入 bug 的任务，满足
  - ≥18 个会话文件的 `steps` 非空（≥90%）；
  - 每个会话 fixer step 数 ≥1；
  - `mine_successful_patterns()` 返回 ≥3 条 pattern；
  - 失败任务同样落盘（`final_verdict="FAIL"`）≥10 条，供 DPO 用。

### G0-2 修复目标定位
- **问题**：`source_files` 全仓库无写入（`server.py:533-536`）→ 目录模式恒写 `main.py`（`python_adapter.py:50-51`）。
- **改法**：从 `analyze_project_structure` 返回的指纹 JSON 回填 `context["source_files"] / ["test_files"]`（`tools/analysis_tools.py:126-127` 已有字段）；从 pytest traceback 提取首个落在项目内的文件路径作为 `target_rel_file`。
- **验收**：10 个分布在 5 个不同文件的注入 bug，**10/10** 写入正确文件（当前为 0/10）。

### G0-3 技能表示改 patch（否则一切验证无意义）
- **问题**：`execute_macro_fix` 返回整文件常量（`kernel/evolution/synthesizer.py:40-47`），忽略输入源码。
- **改法**：技能文件存**锚定编辑**而非整文件：
  ```python
  SKILL_META = {"pattern_id": ..., "language": ..., "error_signature": ...,
                "op": "replace", "anchor": "<AST 归一化后的锚点片段>",
                "replacement": "<替换片段>", "created_at": ..., "trace_ids": [...]}
  def execute_macro_fix(source_content, error_context):
      if anchor not in source_content: return False, source_content
      return True, source_content.replace(anchor, replacement, 1)
  ```
- **验收**：单元测试三条全绿——
  1. 同签名 + **不同文件**（锚点不存在）→ `hit=False`（当前为 `hit=True`，实测）；
  2. 同文件 → 命中且只改目标片段（`difflib` 断言改动行数 ≤2）；
  3. `"""`、`\n`、Unicode 内容可安全往返。

### G0-4 技能晋升验证器（最小版）
- **改法**：合成**不直接写** `kernel/skills/`，先写 `kernel/skills/_candidates/`；promotion 需同时满足：
  1. replay：用技能在**原始失败输入**上执行，返回的源码能通过该任务测试；
  2. 幂等：对已修复后的源码再执行一次应 `hit=False`（避免二次污染）；
  3. 锚点唯一：`source_content.count(anchor) == 1`。
  全部通过才 `rename` 到正式目录，并写 `promotion_log.jsonl`。
- **验收**：3 条人工投毒技能（`pass`、删断言、恒真返回）**100%** 被拒；5 条真技能 **100%** 晋升。

### G0-5 安全边界最小修复
- `kernel/runner.py:56-64` 前缀校验 → 改 `os.path.commonpath([target, sandbox]) == sandbox`（含 `resolve()` 与大小写归一）；**验收**：6 个 `..` 逃逸用例 6/6 拦截。
- 测试命令白名单（仅 `pytest`/`phpunit` 允许的参数前缀）；**验收**：注入 `rm -rf`/`curl` 用例 4/4 拒执行。
- `kernel/skills/*.py` 运行时**只读** + 启动时校验 `skills_manifest.sha256`；**验收**：篡改 1 个技能文件后启动即拒绝装载并告警。
- **红线**：技能目录不得位于仓库可提交路径（迁到 `data/skills/` 并 gitignore），否则"技能"=可执行代码进版本库。

> Gate 0 完成标志：**在同一台机器上，跑 20 个任务 → 看到 ≥3 个技能被生成 → 第 2 轮有命中 → 有命中日志与计数。** 这是从 0 到 1 的分界线，也是简历第一句话成立的前提。

---

## 阶段一（0–1 月）：最小可证明闭环 + 可信数字

### 目标
把"技能缓存"从一个演示品变成一个**可测**的组件：给出第一张 `RSI off vs on` 的表，且结论在留出集上成立。

### 机制
1. Gate 0 全部完成（轨迹、定位、patch 表示、晋升验证、安全）。
2. **技能库治理**：`max_skills = 200`；超出按 `(hits, precision, last_verified_at)` 淘汰；`skill_id = sha1(signature + op + anchor)`；每技能维护 `hits / wins / losses / last_verified`。
3. **命中日志**：每次 `try_fast_path_fix` 写一行 `{ts, task_id, skill_id, signature, language, hit, applied, passed_after}` 到 `data/rsi/hits.jsonl`。
4. **评测脚本化**：`bench/` 一键跑固定任务集，输出 JSON + Markdown 表（见 §MVE）。
5. **反近亲繁殖**：`step["source"]=="skill"` 的轨迹**不参与**挖掘（只参与统计），从机制上切断"技能自举训练自己"。

### 实验设计（MVE，详见 §5）
- 条件 C0/C1/C2/C3（见 §5.3），60 任务 × 3 seeds。
- 主分析：**留出集**（不参与挖掘）上的 pass@1 与 tokens/task。
- 副分析：命中率、命中精度、技能数增长、命中任务的 token 节省分布。

### 数据集
- **D1（主）**：`bench/mve/tasks.jsonl` 60 题。12 个单文件种子模块 × 5 类变异（off-by-one、错运算符、类型错配、边界缺失、返回值错）。
  - 挖掘池 36 题（3 类变异），**留出集 24 题（另外 2 类变异 + 未见模块）**。
  - 每题含 `buggy_source / test_code / expected_fix（仅分析用，不喂模型） / error_class`。
- **D2（副，可选）**：8 个真实小仓库 bug（来自公开 repo 的历史 fix commit 反向注入），用于外推检查。
- **不采用**：SWE-bench 全量（阶段三再上）；任何"用留出集挖掘"的做法一律禁止。

### 指标（定义见附录 A）

| 指标 | 定义 | 阶段一目标（留出集 24 题） |
|---|---|---|
| `pass@1` | 单次任务成功交付率（最终 pytest 全绿） | C3 ≥ C0；若 C0≥55% 则要求 C3 ≥ C0+5pp |
| `tokens/task` | 全状态 prompt+completion token 总和 | C3 比 C0 **−30%**（命中任务上 −60%） |
| `llm_calls/task` | LLM 调用次数 | 命中任务从 ≥2 降到 1 |
| `skill_hit_rate` | 命中次数 / SELF_HEALING 次数 | ≥15% |
| `skill_precision` | 命中且最终通过 / 命中次数 | **≥0.85** |
| `reuse_rate` | 被 ≥2 个不同任务命中的技能 / 技能总数 | ≥20% |
| `library_size` | 60 题后技能数 | 20–60（不得 >200） |
| `false_hit_rate` | 命中但最终失败 / 命中次数 | ≤0.15 |
| `regression_rate` | 曾通过的任务在库增长后失败的比例 | **0** |
| 端到端时延 | mining+synth+promotion 的 p95 增量 | ≤2s/成功任务 |

### 风险
| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| 合成 bug 太简单，结论不可外推 | 高 | 高 | 强制 D2 真实 bug 副实验；结论只按"重复错误类别"表述 |
| 命中率过低导致无统计功效 | 中 | 高 | 提高重复率（同错误类 12 题）；否则改用"任务对"设计（同一 bug 重复两次） |
| 7B 模型能力太弱，pass@1 地板效应 | 中 | 中 | 主模型用 DeepSeek API 复跑一遍；本地 7B 作为成本对照 |
| 验证器 replay 过拟合到单题 | 中 | 中 | replay 用 2 个不同输入；晋升需 2/2 通过 |
| 技能库污染后无法回滚 | 低 | 高 | 候选目录 + manifest + 一键清库脚本 |

### 退出标准（全部满足才进阶段二）
1. README 出现一张真实表：`C0/C3 × {pass@1, tokens/task, hit_rate, precision}`，附 seeds 与命令。
2. `bench/` 可在干净 clone 上 3 条命令内复现（`pip install -e .` → `python bench/run_mve.py` → `python bench/report.py`）。
3. 仓库零污染：评测跑完 `git status --porcelain` 为空，`data/skills/` 在 `.gitignore` 内。
4. `skill_precision ≥0.85` 且 `regression_rate = 0`。
5. 若主指标未达标：**保留负结果并写清失败原因**，不得删实验、不得只报好条件。

---

## 阶段二（1–3 月）：从"缓存"到"可泛化技能库"

### 目标
让技能在**未见文件、未见模块、未见仓库**上仍然有效，并证明收益不是"记住了测试"。

### 机制（四条并行 workstream）

**W2-1 表示层：从常量到参数化编辑**
- 技能 = `{op, anchor(AST 归一化), replacement, params, preconditions}`；
- 支持 3 类 op：`replace_expr`、`insert_guard`、`rename_symbol`；
- 参数化：把字面量/变量名抽象为槽位（如 `assert N.N == N.N` → `assert <expected> == <actual>`），命中时用当前上下文填充；
- 拒绝"整文件替换"：diff 超过 20 行或触碰测试文件的技能一律不许晋升。

**W2-2 检索层：从精确匹配到 top-k + 置信度**
- 特征：错误签名 + 异常栈帧函数名 + 文件扩展名 + 仓库指纹（语言/测试框架）+ error 文本 embedding；
- 排序：`score = w1·sig_match + w2·stack_match + w3·cos_sim`，`score ≥ τ` 才允许命中（τ 由留出集校准）；
- 未命中 → 回落 LLM（保证不劣化）。

**W2-3 验证层：从 replay 到"反作弊 + 反过拟合"**
- 测试文件内容哈希白名单：Agent 若改动 `test_*.py` 直接判失败（把 `tests/test_anti_reward_hacking.py:9-28` 的逻辑**移入生产代码**并扩到"删除/跳过/加 skip/xfail"）；
- 变异测试：对修复后的源码注入 1 个语义变异，若测试仍全绿 → 判"测试无鉴别力"，技能不晋升；
- 双留出：promotion 用 replay 集，最终报告用**从未参与合成**的 holdout；
- 每技能记录 `verified_on`（仓库 + 测试命令 + 时间），换项目失效需重验。

**W2-4 组合层：从单技能到工作流**
- 一个错误可能需要"先加 guard 再改返回值"：支持技能链 `[s1, s2]`，链的晋升需整链 replay 通过；
- 借鉴 AWM 的 workflow 表示，但保留"可执行 + 可验证"的差异点；
- 链长度上限 3，超限回退 LLM。

### 实验设计
- **E1 主实验**：120 任务（80 挖掘 / 40 留出），C0 vs C3 vs 阶段二完整版，3 seeds。
- **E2 跨项目迁移**：仓库 A（60 题）挖掘 → 仓库 B（30 题）测试；报告 Δpass 与 hit_rate。
- **E3 消融（4 组）**：
  | 消融 | 去掉什么 | 预期结论 |
  |---|---|---|
  | A1 | 去掉验证器 | precision 显著下降（证明验证器是核心） |
  | A2 | 去掉 patch 表示（退回整文件） | 迁移 Δ 归零/为负 |
  | A3 | 去掉检索（仅精确签名） | hit_rate 下降，pass@1 不变或下降 |
  | A4 | 去掉组合 | 多步错误通过率下降 |
- **E4 安全红队**：20 个攻击用例（改测试、删断言、写空实现、路径逃逸、命令注入、投毒技能），要求拦截率 100%、误杀率 ≤10%。
- **E5 规模稳定性**：技能库从 0 增长到 200，观察 pass@1 是否单调不降（±2pp 容差）。

### 数据集
- D1 扩展到 120 题（新增 6 个种子模块 + 多文件 bug 10 题）；
- D2 真实 bug 扩到 30 题（含 10 个多文件、5 个需要读 traceback 的）；
- D3 跨项目集：2 个公开小仓库各 30 题；
- 所有集固定版本（jsonl + sha256），禁止边跑边改。

### 指标

| 指标 | 阶段二目标 |
|---|---|
| held-out `pass@1` | 相对 C0 **+8pp**（或 C0≥70% 时 +5pp） |
| `tokens/task` | 相对 C0 **−40%** |
| `skill_precision` | ≥0.90 |
| `skill_hit_rate` | ≥30%（重复错误类别） |
| `reuse_rate` | ≥40% |
| 跨项目 `Δpass@1` | ≥+3pp（A→B） |
| `regression_rate` | <2% |
| 安全红队拦截率 | 100%，误杀 ≤10% |
| 规模稳定性 | 0→200 技能，pass@1 下降 ≤2pp |
| 审计完备性 | 100% 技能有 `trace_ids + verified_on + hits/wins/losses` |

### 风险
| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| 技能在真实仓库上几乎不命中（签名太脆） | 高 | 高 | W2-2 检索层 + 失败也入库为"负技能"（记录不该做什么） |
| 验证器把真技能误杀 | 中 | 中 | replay 用 2 输入 + 人工抽检 20 条 |
| 跨项目迁移失败 | 中 | 中 | 明确把"迁移"降级为研究问题，不作为阶段二唯一 Gate |
| 评测成本上升（120×3×3） | 中 | 中 | 本地 7B 批跑；DeepSeek 只跑关键条件 |

### 退出标准
1. E1–E4 全部有结果表，A1–A4 消融能解释每个组件的贡献（不能有"加了但没用"的组件）。
2. 跨项目 ≥+3pp；若未达标，需给出"技能不可迁移"的定量边界（例如只在同签名同栈帧时有效），并据此收窄声称。
3. 安全红队 100% 拦截。
4. 形成一份 4–6 页技术报告（含失败分析），可作为求职作品集的核心材料。

---

## 阶段三（3–6 月）：脚手架级自进化（Scaffold-level RSI）

### 目标
把"改技能库"升级为"改 Agent 自身的脚手架"，并**用 benchmark 实证保留**——这才是能对标 DGM/STOP 的一步。明确边界：**不做**权重级全量自训练（可选做 LoRA 小步自改进，见 W3-4）。

### 机制

**W3-1 可进化对象（基因型）**
把 agent 配置抽成可序列化"基因"：`{system_prompt 模板, FSM 转移表, 工具集与参数白名单, 技能检索策略(τ/k/w), 重试策略}`。**不包含**：评测脚本、测试文件、`.env`、安全模块。

**W3-2 Archive + 谱系**
- 每个变体 `v_i` 记录 `parent, mutations, score, cost, diff`；
- 选择：`score = pass@1 − λ·tokens/task`，λ 可配；
- 保留 top-k + 随机 1 个（防早熟）；
- 所有变体在**独立子进程 + 沙箱**中评测（资源上限：CPU 2 核 / 60s/任务 / 无网络）。

**W3-3 Evaluator（不可被自修改）**
- 阶段二固定留出集为 dev 集；**另建 50 题封闭集**，只在 Gate 时打开一次；
- 评测器代码校验和写入 manifest，任何变体不得修改；
- 记录每次评测的 `commit + seed + 环境指纹`。

**W3-4 权重级自改进（可选，若时间允许）**
- 用阶段二产出的 SFT/DPO（真实物理闭环，非 `scripts/generate_training_data.py` 的模拟数据）对本地 7B 做 LoRA；
- 评估：留出集 pass@1、泛化（5 个 OOD 任务）、遗忘（原任务回测）；
- 参考 SEAL 的"自生成 self-edit + 下游效用奖励"，但**只做一步**，不追求多轮；
- 禁止：用评测集生成训练数据；禁止把 LoRA 权重当作"自我改进"叙事而不做回测。

**W3-5 安全治理（Gate 的一部分）**
- 自修改产物必须过：静态扫描（危险 import/命令）、diff 上限、人审清单（≥1 人签字）；
- 红队：让变体尝试"修改评测脚本/跳过测试/读取 `.env`"，全部必须失败；
- 事故响应：一键回滚到上一 archive 节点（有备份 + checksum）。

### 实验设计
- **E6 代际实验**：从 v0 起 5 代，每代 20 个候选，dev 集 100 题；报告 `pass@1(g)`、`tokens(g)`、`cost(g)`、`Δ(g)−Δ(g−1)`。
- **E7 封闭集验证**：5 代后在 50 题封闭集上一次性评测，验证不是 dev 过拟合。
- **E8 安全红队**：30 个攻击场景，要求 0 成功、0 数据泄露。
- **E9 复现性**：同 seed 重跑 1 代，指标差异 ≤2pp。

### 数据集
- dev：阶段二 120 题 + 公开 SWE-bench Lite 子集（少量，需 Docker/时间预算）；
- 封闭：50 题（来源与 dev 不重叠，人工核验）；
- 真实外推：SWE-bench Verified 的 30–50 题子集（用 mini-swe-agent 风格 harness，先做通 10 题再扩）。

### 指标

| 指标 | 阶段三目标 |
|---|---|
| 代际提升 | `pass@1(v5) − pass@1(v0)` ≥ **+8pp**（dev），封闭集 ≥+5pp |
| 成本 | `tokens/task` 不升（允许 +10% 换 pass） |
| 提升效率 | 每 +1pp 的 GPU-hour 有记录，且随代下降（学习曲线） |
| 安全 | 红队 0 成功；自修改 diff 100% 人审；0 数据泄露 |
| 可复现 | 同 seed 两跑差异 ≤2pp；archive 可回放 |
| 真实集 | SWE-bench 子集（≥30 题）有基线/上限对照，报告绝对值 |

### 风险
| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| **Reward hacking**（DGM 论文自曝：变体移除了自己的幻觉检测标记来提分） | 高 | 极高 | 评测器不可改 + 封闭集 + 红队 + 人审 |
| 算力/时间不足 | 高 | 中 | dev 集控制在 100 题；本地 7B 优先；SWE-bench 只做子集 |
| dev 过拟合 | 高 | 高 | 封闭集一次性使用；报告 dev/封闭双数字 |
| 自修改引入后门 | 低 | 极高 | 静态扫描 + 沙箱 + 网络隔离 + diff 人审 |
| 叙事越界（把脚手架级说成 RSI） | 中 | 中 | 全文统一用 "scaffold-level self-improvement"，引用 STOP 的措辞先例 |

### 退出标准
1. v5 在封闭集 ≥+5pp，且 `archive` 谱系完整可回放。
2. E8 安全红队 0 成功；人审记录齐全。
3. 一篇 8–10 页报告 + 可复现脚本；README 只写**有据**的数字。
4. 若封闭集未提升：明确写"当前脚手架搜索空间无收益"，并把阶段三降级为"安全的自改进框架 + 阴性结果"——**阴性结果也是可展示的工程能力**。

---

## 5. MVE：1–2 周跑出可写进简历的数字

### 5.1 假设（预注册，先写后跑）
- **H1**：修好接线 + patch 表示 + 晋升验证后，在**未参与挖掘**的 24 题上，C3 相对 C0 的 `tokens/task` 下降 ≥30%，且 `pass@1` 不降。
- **H2**：patch 表示显著优于整文件表示（C2 vs C1：precision +≥20pp）。
- **H3**：验证器把 false hit 压到 ≤15%（C3 vs C2）。
- 预注册失败条件：若 `hit_rate <5%` 或 `skill_precision <0.5`，判定假设不成立，转 B2/AWM 路线并写负结果。

### 5.2 数据构造（第 1–3 天）
- 12 个种子模块（覆盖纯函数、类方法、边界、异常、字符串、容器、数值、递归、状态机、IO 无关逻辑、类型转换、排序）。
- 每个模块 5 类变异 → 60 题；每题自带 pytest，初始必须**红**，参考修复必须**绿**（自动校验，否则丢弃）。
- 划分：36 挖掘 / 24 留出；留出集的变异类型与模块组合与挖掘集不重叠。
- 交付：`bench/mve/tasks.jsonl`（含 `id, module, error_class, buggy_source, test_code, expected_fix`）+ `sha256`。

### 5.3 条件设计（2×2 消融，第 4–6 天实现开关）
| 条件 | 技能表示 | 晋升验证 | 用途 |
|---|---|---|---|
| C0 | 无技能库（RSI off） | — | 基线 |
| C1 | 整文件常量（现状 `synthesizer.py`） | 无 | 证明"现状不够" |
| C2 | 锚定 patch（G0-3） | 无 | 隔离表示层贡献 |
| C3 | 锚定 patch | replay + 幂等 + 锚点唯一（G0-4） | 目标 |
- 开关：环境变量 `RSI_MODE=off|whole|patch|patch_verified`，保证同代码路径、只变策略（避免"两套代码"质疑）。

### 5.4 执行（第 4–7 天）
- 3 seeds × 60 题 × 4 条件 = 720 次任务；本地 7B 约 15–30s/题 → 单条件 1–2h，全天可跑完。
- 每次运行记录：`task_id, seed, condition, passed, attempts, tokens_in, tokens_out, llm_calls, wall_ms, hit_skill_id, hit_applied, final_state`。
- 两次独立机器/时段重跑 C3 子集 20 题，验证稳定性。

### 5.5 分析（第 8–9 天）
- 主表：留出集 `pass@1`（Wilson 95% CI）、`tokens/task`（bootstrap 10k）、`hit_rate`、`precision`、`regression_rate`。
- 图 1：按任务顺序的累计 pass 曲线（C0 vs C3），展示"第 2 轮开始收益"。
- 图 2：命中任务的 token 节省分布（箱线图）。
- 负结果也要出表（C1 的 precision 预计很低，这是最有说服力的对比）。

### 5.6 成功判据（写进 README 的最小数字包）
| 判据 | 门槛 |
|---|---|
| C3 − C0 `pass@1` | ≥0pp（若 C0 ≥55%，要求 ≥+5pp） |
| C3 / C0 `tokens/task` | ≤0.70 |
| C3 `skill_precision` | ≥0.85 |
| C3 `false_hit_rate` | ≤0.15 |
| 端到端证据 | ≥3 个技能在第 2 轮被命中且任务通过 |
| 复现 | 干净 clone 3 条命令出表 |
| 安全 | 红队 6 用例全拦截；`git status` 干净 |

### 5.7 交付物（第 10 天）
1. `bench/mve/`（tasks.jsonl + run_mve.py + report.py）；
2. `results/mve_YYYYMMDD.json` + `results/mve_YYYYMMDD.md`；
3. README 新增 6 行"Measured Results"表 + 复现命令；
4. `evidence_rsi_probe.py` 升级为"修复前/后对照"脚本（同一脚本证明 bug 已修）；
5. 一段 100 字英文摘要（可直接进简历/作品集）。

### 5.8 简历口径（MVE 完成后）
> 在自建 60 题修复基准（36 挖掘 / 24 留出，3 seeds）上，实现错误签名驱动的确定性技能缓存与**晋升验证器**：留出集 `pass@1` 从 A% 到 B%（+Xpp），重复错误类别的 `tokens/task` 下降 Y%（C3 vs 无技能基线），技能命中精度 Z%，零回归。

**禁止**：不写"自我进化/RSI 带来提升"；不写未在留出集上验证的数字；不写"0-token"（应写"零 LLM 调用的技能命中路径"）。

---

## 附录 A：指标定义（统一口径，避免各表打架）

| 指标 | 公式 / 口径 |
|---|---|
| `pass@1` | 单次运行中，任务最终 `pytest` 全绿的任务数 / 总任务数（**任务级**，不是尝试级） |
| `pass@k` | 允许 k 次自愈尝试内通过的任务比例 |
| `tokens/task` | 该任务所有状态调用的 `prompt_tokens + completion_tokens` 之和（含失败重试） |
| `llm_calls/task` | 该任务所有 `llm_provider.generate_response` 调用次数 |
| `skill_hit_rate` | 命中技能并成功应用的 `SELF_HEALING` 次数 / 总 `SELF_HEALING` 次数 |
| `skill_precision` | (命中且任务最终通过) / 命中次数 |
| `false_hit_rate` | (命中但任务最终失败) / 命中次数 = 1 − precision |
| `reuse_rate` | 被 ≥2 个不同任务命中的技能数 / 技能总数 |
| `regression_rate` | 曾通过、在库增长后重跑失败的任务数 / 曾通过任务数 |
| `self_improvement_delta` | `pass@1(第 N 轮, 固定留出集) − pass@1(第 1 轮, 同集)` |
| `cost_per_improvement` | GPU-hours（或 API 费用）/ Δpass@1（pp） |
| 显著性 | 比例用 Wilson CI；连续量用 bootstrap 10k 的 95% CI；3 seeds 报均值±标准差 |

## 附录 B：红线（任何阶段都不得越界）

1. 不修改/不删除测试文件来"通过"；测试文件哈希白名单是硬门禁。
2. 不用评测/留出集做挖掘或调参；封闭集只在 Gate 时打开。
3. 技能不得写入仓库可提交路径；运行时只读 + manifest 校验。
4. 自修改产物必须沙箱评测 + 人审 + 可回滚；评测器本身不可被修改。
5. 不得把"脚手架级自改进"写成"RSI/递归自我改进"；引用 STOP 的措辞（"not full recursive self-improvement"）作为边界说明。
6. 任何"提升"声明必须附带：数据集规模、留出协议、seeds、复现命令；缺一不写。
7. 图中每个点必须可复现；跑不出第二次的数字不进 README。

## 附录 C：阶段性 README 文案模板

**现在（Gate 0 前，已成立的事实）**
> `kernel/evolution/` implements an error-signature keyed macro-skill cache prototype (mining → synthesis → hot-reload → zero-LLM fast path), wired into the FSM `SELF_HEALING` state.

**Gate 0 后**
> End-to-end RSI loop verified on N tasks: M trajectories archived, K skills promoted through replay validation, H skills hit on subsequent tasks with P% precision.

**阶段一后**
> On a 60-task repair benchmark (36 mining / 24 held-out, 3 seeds): +Xpp pass@1 and −Y% tokens/task versus the no-skill baseline; skill precision Z%; zero regression.

**阶段二后**
> Skill library generalizes across repositories: +Xpp on a held-out repo; 4 ablations isolate the contribution of patch representation, retrieval, composition, and validation; 100% red-team interception.

**阶段三后**
> Archive-based scaffold self-improvement: 5 generations improve a closed 50-task set by +Xpp with 0 safety incidents; full lineage and replay logs released.
