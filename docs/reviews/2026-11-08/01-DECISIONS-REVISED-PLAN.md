# 决策后修订：MAS-Engine 的下一步（2026-11-08）

> 依据：作者对 5 个决策点的回答 + `arch/REVISED-PLAN.md`（641 行）+ `rsi/EVIDENCE-90.md` + `rsi/EVAL-DIAGNOSIS.md`
> 90% 最新结论：**原脚本原 adapter 复跑 = 18/20 = 90.0%（A 级可复现），但该 20 题是训练集前 20 条，属样本内 Pass@1，不是泛化精度。**
> 结论口径：**先修「数字可信」，再修「链路正确」，最后才谈 RSI 研究**；无截止日期不等于可以先做研究。

---

## 0. 你的 5 个回答改变了什么

| 你的回答 | 对方案的影响 |
|---|---|
| 90% 是实测精度；90% 大模型能力是设计目标 | **两个 90% 必须彻底分开**。实测 90% 已复现为 **18/20 样本内 Pass@1**；设计目标前加「暂无对照数据」 |
| 投递时间无限期 | 不再做「2 周速成」取舍；按 Phase A–E 排 4–6 个月，每阶段有量化 Gate，无数字不进下一阶段 |
| 7B 是 DeepSeek-Coder 6.7B 后训练，已录屏公开 | 这是项目最强资产；但**录屏本地未找到、评测脚本有污染/坏 fixture**，先把运行时与评测做成可复现资产 |
| MCP 是历史遗留，原意是公司内部套件 | **砍掉「MCP 原生 Agent」投入**（省 3–5 人日）；MCP 只保留为 5 个工具的集成接口；叙事改为 CLI/standalone 内核 |
| 可改 SQLite，但没用过 | 推荐 **SQLite-only（WAL）**，删 MySQL 直连；给可直接照做的骨架+坑+测试，工作量 2.5–4.25 人日 |

---

## 1. 最重要的发现：「90%」现在不可复现

### 1.1 证据链现状

- 本地有完整资产：`deepseek-ai/deepseek-coder-6.7b-instruct` + 5 个 LoRA（r=32，各 ≈305MB）+ 合并版 `MAS-Coder-7B-Unified`（13GB）+ WSL conda env。
- 评测脚本只 `print`，**无任何结果落盘**；5 个 adapter 的模型卡是空模板；本地未发现录屏/截图文件。
- **训练与评测同源**：developer adapter 训练用 `D:\Python\Agent\Date\dataset_developer_sft.json`；`benchmark_model_suite.py:111-112` 也读同一文件，`eval_count = min(20, len(dev_dataset))` 取**前 20 条**；trainer_state 显示全量数据被训练 ~2.93 epoch → 所谓 20 题 Pass@1 是**样本内记忆**。
- **本次复跑原脚本**（WSL，作者本机环境，原 adapter/数据集）：第一次 **0/20** 是 runner 的 PATH 伪影——脚本 `benchmark_model_suite.py:145` 用裸 `python -m pytest`，落到没有 pytest 的 base conda；不是模型问题，也不是 LoRA 未挂载（诊断确认 `PeftModelForCausalLM`、r=32、80M 可训练参数）。修正 PATH 后 **Pass@1 = 18/20 = 90.0%**，format_rate 100%，TPS 14.39，失败题 HumanEval/06、/19（/19 为 `sort_numbers('')` 的 `KeyError` 边界 bug）。**「90%」数字真实且可复现（A 级）。**
- **但它是样本内**：`benchmark_model_suite.py:111-112,152` 读的就是 `dataset_developer_sft.json` 前 20 条（HumanEval/0–19），而 adapter 训练用了这 164 条约 2.93 epoch → 90% 是「训练集记忆率」，不是泛化精度。

### 1.2 可以对外说什么

| 场景 | 不能说 | 可以说 |
|---|---|---|
| 简历/README | 「精确度 90%（实测）」 | 「20 题 HumanEval **样本内** Pass@1 = 90%（18/20），训练/评测同源，不能当泛化」 |
| 简历/README | 「小模型达到大模型 90% 能力」 | 「设计目标：7B 在窄域修复任务上接近前沿；当前无大模型对照数据」 |
| 面试 | 「我们测过 90%」 | 「90% 是样本内、训练集重叠的数字；我已原样复现，接下来补留出集、base 与大模型对照」 |
| 归因 | 「90% 来自 RSI」 | 「90% 与 RSI 无关；RSI 链路当前是断的，命中率尚无数据」 |

**规则**：在拿到「留出集 + base 对照 + 大模型对照 + 结果文件」之前，90% 只能写成「样本内 Pass@1 = 90%」，不能写成「精确度/泛化能力」。

### 1.3 重建评测（样本内已完成；剩 3 个对照约 2–3 小时）

1. ~~显式加载 base + PeftModel，确认 adapter 生效~~ → **已完成**：PeftModel、r=32、80M 可训练参数。
2. ~~**样本内** 20 题：记录 Pass@1 + format_rate + 逐题输出~~ → **已完成**：18/20（90.0%），format_rate 100%。
3. **基座对照**：同 20 题，base（无 LoRA）。
4. **真留出**：164 条中随机抽 20 条，从训练集剔除后重训 developer adapter（4060 约 40–60 分钟），再评。
5. **大模型对照**：DeepSeek API 同 20 题（temp=0，单发），成本 < ¥10。
6. 落盘 `benchmarks/results/*.json` + 一行命令复现 + README 表；每个数字带 N/温度/模型版本/日期。

---

## 2. 定位修订：从「MCP 多智能体」到「确定性修复内核」

### 2.1 新一句话

> **MAS-Engine：一个角色专用的确定性代码修复内核**——5 个 LoRA 角色（Architect/Developer/Tester/Fixer/Auditor）+ FSM 状态治理 + ActionChunk 原子执行 + AST 切片 + 测试验证器；MCP 仅作为可选工具接口。

### 2.2 MCP 怎么处理

| 动作 | 内容 | 工作量 |
|---|---|---|
| 保留 | 5 个 MCP tool + stdio；作为 Cursor/Cline/IDE 的工具面 | 0 |
| 降级 | `--http` 标 experimental/仅 localhost；README 不再把 MCP 当核心叙事 | 0.5 人日 |
| 删除 | `tool_dispatcher.py`（19 个工具名/16 个无实现）、`tool_params`/`all_tools` 幽灵集合、`server.py:627-1008` 382 行不可达循环 | 1 人日 |
| **不做** | `run_task()` MCP tool（原计划 3–5 人日，MCP 降级后不需要） | 节省 3–5 人日 |

### 2.3 为什么不建议现在做「多智能体编排研究」

当前代码是**单智能体 + 顺序角色路由**（5 个 LoRA 按状态切换），不是多智能体；真正的多智能体需要编排协议、权限/隔离、通信、评测，约 1–2 个月，且会把「一个可证明的修复内核」推迟。建议把它写成「Future Work」，不要写进当前主线。

---

## 3. SQLite：推荐 SQLite-only（WAL），2.5–4.25 人日

- 新建 `mcp_server/state_store.py`：`StateStore` 接口 + `SQLiteStateStore`；删除 `pymysql` 直连与 MySQL 降级分支。
- 表：`task_states(task_id TEXT PK, current_state TEXT, context TEXT/*JSON*/, created_at, updated_at)`；可选 `task_events`（补 telemetry step）。
- 关键坑：WAL 模式；`check_same_thread=False` + 每操作短连接或线程局部连接；JSON 用 `json.dumps/loads`；建表幂等；事务顺序；旧 MySQL 数据不迁移（本地单用户）。
- 测试 10 条：建表/CRUD/TTL/并发/损坏库/JSON 往返/事件追加/失败降级/路径端口/清理。
- 收益：CI 不再需要 MySQL；`--ui` demo 可一键跑；onboarding 从「装 MySQL」变成「零依赖」。

---

## 4. 修订后的 0–6 个月路线（无截止日期）

| Phase | 时间 | 目标 | 退出 Gate |
|---|---|---|---|
| **A 可信度与基线** | 2–3 周 | README/Markdown/数字统一；删假声明与空数据集；合并主 checkout 未提交改动（60 passed，需 4 处修复）；SQLite 落地；CI | `git clone` 后 3 条命令可跑；README 每个数字可追溯 |
| **B 棕地链路 + 验证器** | 3–4 周 | telemetry step 落库；traceback→文件/行→AST 切片→diff；FSM 白名单/熔断接入；反作弊下沉 runner；修 PHP fixture | 10 个真实 bug 10/10 定位正确；技能晋升验证器可拒投毒 |
| **C 指标与 MVE** | 3–4 周 | 重建 90% 评测（留出+base+大模型）；60 题 MVE（36 挖掘/24 留出 × 2×2 × 3 seeds）；真实 tokenizer 表 | README 出现可复现结果表；Pass@1/tokens/precision 有 CI 证据 |
| **D RSI / 技能缓存研究** | 4–8 周 | Gate 0 → patch 化技能 → 晋升验证 → 检索/组合；技能库 0→200 稳定性 | 留出集 pass@1 不降 + tokens −30%；precision ≥0.85；零回归 |
| **E 作品集包装** | 2–3 周 | 技术报告（4–6 页）、demo 视频、HF 模型卡/数据卡、README 重构 | 陌生人按 README 可复现；面试官 5 分钟能核对每个数字 |

**No-Go**：不做 MCP 原生 Agent；不扩语言（PHP 先修 fixture）；不做权重预训练；不做 SWE-bench 全量；不在 Phase C 达标前启动 Phase D。

---

## 5. 未提交改动：保留，先修 4 处再合并

主 checkout 未提交改动（`llm_provider.py` +100 行、`pyproject` 加 `openai`、`benchmark` 模型名修正、`utils/token_budget.py` + 4 测试）在快照上实测 **60 passed / 7.22s**、ruff 全过，建议保留合并。合并前必修：

1. 新异常（`TruncatedError` 等）接到 `server.py:385/426/564` 的真实调用点。
2. 预算默认值改 2048/512，并接 `build_fix_prompt`（当前 570 token 会超 388 上限）。
3. 启动即 `probe()`，避免服务不可用时静默失败。
4. 整文件 prompt 换 AST 切片，避免预算被整文件吃光。

---

## 6. 本地 7B 作品集：先修「数字不可信」，再发布

**三个硬阻断**（修完才能对外）：

1. **Python 评测污染**：训练/评测同源（前 20 条训练 ~3 epoch）；需留出集重训+重评。
2. **PHP fixture 3/10 坏**：坏 fixture 导致上限 70%；修 fixture 后才能报 PHP Pass@1。
3. **超参不一致**：根 `train_specialist.py` 是 r=16，实际部署 adapter 是 r=32（`refresh_all_clean_specialists.py`）；文档必须写实际值。

**发布清单**：`llm/` 或独立 repo `mas-coder-7b`：`mas_service.py`（推荐的 4-bit 运行时）+ `environment.yml` + 5 个 adapter 模型卡（base/数据/超参/评测口径）+ 评测脚本 + `results/*.json` + 数据卡（HumanEval 派生，MIT）。权重默认先公开 LoRA adapter（约 305MB/个），合并版 13GB 与 base 权重按 DeepSeek-Coder 许可证再定。

---

## 7. 接下来 14 天（建议直接执行）

1. **D1–D2**：合并主 checkout 未提交改动（先修 4 处）；`ruff` + `pytest` 全绿；提交。
2. **D2–D4**：SQLite 迁移（2.5 人日）+ 事件表（1.5 人日）；CI 去掉 MySQL。
3. **D3–D7**：90% 评测重建（显式 adapter、留出集、base/大模型对照），结果落盘。
4. **D5–D10**：README 重构（新定位/MCP 降级/真实数字/可验证入口）+ 删空数据集/假声明。
5. **D8–D14**：棕地链路第一刀（traceback→切片→diff），用 10 个真实 bug 验收。

## 8. 需要你提供/确认

1. **90% 的原始分子/分母**：18/20？9/10？format_rate？哪个脚本？哪天？是否样本内？
2. **录屏的公开链接**（本地未找到；若有 URL 直接补进 README）。
3. 是否允许我们**直接修改主 checkout**（合并未提交改动 + SQLite + 评测落盘），还是继续在 worktree 做？
4. 先做哪一档：A（可信度+SQLite，~2 周）还是 C（先重建 90% 评测，~1 周）？我的建议：**先 C（拿到真数字），并行 A 的 README 修复**。
