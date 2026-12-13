# MAS-Engine 项目体检报告：现状、优化方向与 RSI 路线

> 体检日期：2026-11-08（Asia/Shanghai）
> 体检对象：`Neptune-23/MAS-Engine`，HEAD `592f2d5`（与 `main`、`origin/main` 同一提交）
> 体检方式：只读静态审计 + `git archive HEAD` 快照探针 + 真实命令验证；**仓库 tracked 文件零改动**
> 证据口径：每条结论附 `file:line` 或命令输出；外部资料附 URL；未执行项标 UNVERIFIED
> 支撑材料：`arch/REPORT.md`（架构）、`rsi/REPORT.md` + `rsi/ROADMAP.md`（RSI）、`verify/EVIDENCE.md`（可运行性）、`showcase/REPORT.md`（求职展示）
> 复核状态：本稿已通过对抗性复核（ACCEPT WITH CORRECTIONS，无阻断错误）；M1–M20 修正记录见 `showcase/ADVERSARIAL_REVIEW.md`
> 决策后补充：90% 已复跑为 **18/20 样本内**（见附录 D）；修订路线见 `01-DECISIONS-REVISED-PLAN.md`

---

## 0. 一页结论

**一句话：这是一个「零件真实、装配线断了一半、展示层透支了可信度」的可运行原型。**

| 维度 | 结论 | 关键证据 |
|---|---|---|
| 能否安装运行 | ✅ 能。Python 3.14.7 下 `pip install -e ".[dev]"` 成功（221.7s，77 包），`ruff` 0 告警 | `verify/EVIDENCE.md` §1–2 |
| 单元测试 | ✅ **17/17 通过**（6.76s），无 DB 复跑仍 17/17；但全是单元/冒烟级 | `verify/pytest.log` |
| MCP 协议 | ✅ stdio 握手成功，返回 **5 个工具**；`--http` SSE 握手也成功（127.0.0.1:8001） | `verify/mcp_smoke.log`、EVIDENCE §12 |
| 可视化 Demo | ✅ `--ui` 真实启动成功：127.0.0.1:5173，HTTP 200（4.17s），标题「MAS-Engine 可视化自愈工作台」 | `verify/EVIDENCE.md` §12 |
| 端到端自主修复 | ⚠️ 控制流能跑，但**棕地模式无法定位失败文件**：实测原 `app.py` 未改、新建 `main.py`、任务失败仍 `exit 0` | `arch/e2e_diagnose_stderr.log` |
| RSI 自我进化 | ❌ **运行时死链**：`telemetry_steps` 恒为 `[]`，挖掘器永远读到空；技能目录空，快车道永不命中 | `server.py:187,612`；`rsi/REPORT.md` §1 |
| 数据飞轮 | ❌ 数据为 0：两个 `dataset_*_team.json` 都是 2 字节 `[]`；训练数据脚本是模拟生成 | EVIDENCE §6.5；`scripts/generate_training_data.py:109` |
| 核心论题「小模型≈90% 大模型」 | ⚠️ 实测 90% 已复现（18/20），但那是**训练集前 20 题的样本内 Pass@1**，不是泛化；无大模型对照；外部基准显示 repo 级任务上小模型约为前沿的 40–65% | 本报告 §6 + 附录 D |
| 对外可信度（综合评估） | ❌ README 有多处可被面试官 5 分钟内核对穿帮的错误：反作弊无实现、坏 Markdown、假目录、测试数 16/10/17 | `showcase/REPORT.md` §1–2 |
| 作为求职项目 | 🟡 **底子可用，但必须先做「可信度修复 + 一个可复现实验」**；现在直接拿出去，风险大于收益 | 本报告 §7–§9 |

**三个最重要的判断**

1. **工程质量比预期好**：能装、能跑、能测、MCP/SSE/Web UI 都能真实启动，`ruff` 全绿，代码不是玩具。
2. **但「MCP 多智能体编排」与产品面不符**：MCP 侧只有 5 个无状态工具；真正的 Agent 循环只在 CLI `--standalone` 内；FSM、chunk runner、telemetry、RSI 都不经过 MCP。所谓「MCP-based Multi-Agent System orchestration engine」目前是「MCP 工具箱 + CLI Agent」。
3. **RSI 不是假的，但它是「三个真实零件 + 一条断掉的传送带 + 一个错误的零件规格」**。不修接线、不改技能表示、不加验证器，任何 RSI 效果数字都不可信。

**建议的主线（按顺序）**

> 先修可信度（1 周）→ 再修核心链路（2–4 周）→ 然后做一个 60 题、可复现的 MVE（10 天）→ 最后才谈 RSI 三阶段。**不要先加功能，先让现有东西可被证明。**

---

## 1. 体检范围与方法

### 1.1 四个并行 workstream

| Workstream | 负责内容 | 交付 |
|---|---|---|
| 架构与实现审计 | 真实调用链、端到端数据流、模块评级、README 核对 | `arch/REPORT.md` |
| RSI 评估与路线 | 0-token 快车道、挖掘/合成/注册、失效模式、SOTA 对照、三阶段路线 | `rsi/REPORT.md`、`rsi/ROADMAP.md` |
| 可运行性验证 | 装依赖、pytest/ruff、导入冒烟、MCP stdio/SSE、`--ui`、声明核验 | `verify/EVIDENCE.md` + 原始日志 |
| 求职展示审查 | README 可信度、仓库卫生、GitHub 指标、展示策略 | `showcase/REPORT.md` |

### 1.2 只读纪律

- 架构/RSI 探针在 `git archive HEAD` 快照（`arch/probe/`）或临时目录中执行；`verify` 的安装/测试在仓库根执行，产生的 `mas_engine.egg-info`、`.pytest_cache`、`logs/` 等临时产物已清理（EVIDENCE §9）。
- 体检前后 `git status --short` 均为空；`workspaces/review-2026-11-08/` 被 `.gitignore` 的 `workspaces/*` 覆盖。
- 唯一残留副作用：探针调用真实 `TaskStateMachine` 时向本机 MySQL `agent_db.task_states` 写入了测试行（设计如此），不影响仓库。
- 未验证项：Docker build（本机无 docker）、真实 IDE 客户端联调、真实 7B 模型服务下的端到端自愈效果。

### 1.3 分支与时间事实

- `HEAD=main=origin/main=592f2d5b51e690dcafc3e10be342bf181952ee31`，本地与 GitHub 完全同步。
- 最后提交时间 **2026-09-19**，距体检约 **7 周**（不是「数月」）；最近 4 个提交是 `fix`，第 5 个是 `docs`（`11fe6df`），集中在同一天，是典型的收尾救火状态。

---

## 2. 能跑吗？—— 真实命令结果

> 这一节只回答「机器上能不能跑」，不回答「跑得好不好」。全部结果可在 `verify/` 原始日志中复核。

| # | 检查项 | 结果 | 证据 |
|---|---|---|---|
| 1 | Python 3.14.7 建 venv | PASS | EVIDENCE §1.2 |
| 2 | `pip install -e ".[dev]"` | PASS，exit 0，221.7s，77 包 | `verify/install.log` |
| 3 | 实际依赖版本 | fastmcp **4.1.6**、pytest 9.2.0、ruff 0.17.4、mypy 2.4.1 | EVIDENCE §1.3 |
| 4 | `ruff check .` | PASS，0 诊断（0.88s） | `verify/ruff.log` |
| 5 | `pytest -q` | **17 passed / 0 failed / 0 skipped**，6.76s | `verify/pytest.log` |
| 6 | 无 MySQL 复跑（DB_PORT=3307） | PASS，17/17 | `verify/pytest_no_db.log` |
| 7 | 全模块导入冒烟 | 30/30 PASS | `verify/import_smoke.log` |
| 8 | MCP stdio 握手（initialize/initialized/tools/list） | PASS，5 个工具，7.55s | `verify/mcp_smoke.log` |
| 9 | `mas-engine --help` / `pip show` | PASS，0.2.0 editable | `verify/entrypoint.log` |
| 10 | `--ui` 可视化工作台 | PASS，5173，HTTP 200，4.17s，title 正确 | EVIDENCE §12 |
| 11 | `--http` SSE | PASS，8001，`GET /sse` 200，SSE + initialize 握手通过（未做 tools/list over SSE） | EVIDENCE §12 |
| 12 | `scripts/benchmark_complex_tasks.py` | **FAIL，exit 1**：硬依赖 `127.0.0.1:8000` 本地模型服务 | `verify/benchmark.log` |
| 13 | 真实 token reduction 数据 | **FAIL**：`token_saving_percent` 是行数占比，不是 tokenizer 计数 | `verify/token_probe.log` |
| 14 | 两个数据集文件 | **空**：各 2 字节 `[]`（HEAD 中同样为空） | EVIDENCE §6.5 |
| 15 | Docker build | UNVERIFIED（本机无 docker） | EVIDENCE §0 |
| 16 | 真实端到端自愈（7B/DeepSeek） | UNVERIFIED（仓库外本地服务未提供） | EVIDENCE §10 |

**结论**：项目**能装、能跑、能测、能演示 UI 与 MCP**。但它**没有可复现的端到端效果证据**：所有「自主修复/自我进化」的演示都依赖仓库外的本地 7B 多 LoRA 服务，而这个服务（`docs/USER_MANUAL.md:82` 的 `/mnt/d/Python/Agent/LLM/serve_adapters.py`）不在仓库里。

**一个容易误判的点**：`ruff` 全绿不代表代码风格好——`pyproject.toml` 忽略了 `E501/E402`，`kernel/runner.py:51-135` 的 6/8 空格混排仍能通过。17 个测试也全是浅层单元测试，没有 `server.main()` 的集成测试。

---

## 3. 它到底是什么：三条互不相通的入口

架构审计发现，仓库里其实有**三条入口**，但只有一条是真正的 Agent 循环：

```
入口 A：MCP 客户端（stdio/SSE）
  FastMCP("Company Dev Toolkit") → 5 个无状态工具
  analyze_project_structure / infer_build_steps / execute_shell_command / get_code_slice / edit_file
  ❌ 不经过 FSM、不经过 ActionChunkRunner、不写 telemetry、不触发 RSI

入口 B：CLI（唯一真正的 Agent 循环）
  main() → argparse --create/--project/--task/--lang → while 状态机 → LLM → ActionChunkRunner → 测试/修复
  ✅ 有 FSM/chunk 的真实调用点；telemetry 与 RSI 链路存在断点（见 §4.2）

入口 C：Web UI（CLI 的远程触发壳）
  FastAPI → POST /api/task/upload-and-run → 子线程改写全局 sys.argv → 调用 main()
  ✅ 能演示，但失败也广播成功、GPU 指标是默认值伪造
```

**最大架构风险：形态错位。** README 说「Built on top of MCP … autonomous coding agent kernel」，但 MCP 侧没有 Agent 编排；MCP 客户端（Cursor/Cline）接进来只能拿到 5 个原子工具，必须自己写循环。面试官若按 README 的叙事现场演示「MCP Agent」，会直接穿帮。

**另一个结构性问题**：两条链不共享状态机与 telemetry。CLI 的自愈轨迹不会进入 MCP 工具调用记录；Web UI 也不产生 step 数据。这意味着「数据飞轮」在三种入口下都不成立。

---

## 4. 核心链路断点（按严重度排序）

### 4.1 棕地自愈无法定位失败文件（P0，已实测）

- **代码**：`server.py:533-537` 的目标文件 = `specific_file`（仅单文件输入）→ `context["source_files"]`（**全仓库从未赋值**）→ `adapter.default_entry_file`（`main.py`）。
- **实测**（stub LLM，目标项目只有 `app.py`/`test_app.py`）：
  ```
  DIAG_FILES_AFTER = ['app.py', 'main.py', 'test_app.py', 'test_report.json']
  APP_PY_UNCHANGED = True
  MAIN_PY_CREATED  = True
  最终状态          : ⚠️ 失败/中断
  EXIT_CODE        = 0
  ```
- **证据边界**：该探针环境中 `pytest` 不在 PATH，本次「失败」的直接原因是测试执行器不可用；`main.py` 被写入证明的是**目标文件选择缺陷**，二者需分开归因，真实项目影响待补上执行器后复测。
- **影响**：本次探针条件下不可用；定位逻辑本身确定会把修复写到 `main.py`（与真实 bug 文件无关），用户手册宣称的「AST 切片精准自愈」在这条链路上不成立（`get_code_slice` 在自愈链路 0 调用，整文件读、整文件覆盖）。
- **修复**：解析 pytest/phpunit 输出的 `File "x.py", line N` 与 `FAILED ...`；从 `analyze_project_structure` 回填 `source_files`；用 `adapter.get_code_slice` 取上下文；改为定点替换/diff；测试命令改 `sys.executable -m pytest` 并探测目标项目 venv。**3–5 人日**。

### 4.2 Telemetry 恒空 → RSI 与数据飞轮空转（P0）

- **代码**：`telemetry_steps = []`（`server.py:187`）初始化后**全仓库无 append**；`record_task_session(steps=telemetry_steps)`（`server.py:606-614`）。
- **实测**：按 server 方式归档一个 SUCCESS 会话，磁盘上有 1 个会话文件，`mine_successful_patterns()` 挖出 **0** 个 pattern。
- **后果**：挖掘 → 合成 → 注册表 → 快车道整条链永远空；`data/telemetry/` 与 `kernel/skills/` 只有 `.gitkeep`；两个 SFT/DPO 数据集为 `[]`。
- **修复**：在 `WEB_TESTING`/`SELF_HEALING`/`DELIVERY_COMPLETED` 等分支记录结构化 step（role/state/prompt/response/passed/error_input/source_slice/token/latency），成功与失败都归档；统一 `AgentTrajectoryLogger` 与 `TelemetryCollector` 两套 schema。**1–2 人日接线 + 1 人日统一契约**。

### 4.3 绿地模式只做语法检查，失败也报成功（P0）

- **代码**：`server.py:471-489` 在 create 且无 `test_files`（该变量从未赋值）时只跑 `adapter.validate_syntax`，然后 `DELIVERY_COMPLETED`；`sys.exit(0)` 无条件（`server.py:1112`）。
- **实测**：stub LLM 跑 create，`LLM_CALLS=2`（architect+developer），**没有任何 pytest 记录**，生成的 `main.py` 从未被执行，报告「成功」。
- **影响**：「从 0 到 1 自动构建」实际交付的是「能通过 AST 的文本」，不是可运行程序。演示时极易翻车。
- **修复**：生成 smoke test 或 `python -c "import entry"`；跑 `adapter.get_test_command`；按真实退出码设置进程退出码；报告区分「语法通过/运行通过/测试通过」。**2–3 人日**。

### 4.4 FSM 治理、熔断、反作弊是「装饰」（P1）

| 机制 | 代码 | 生产调用 | 后果 |
|---|---|---|---|
| 状态转移白名单 | `state_machine.py:253-293` | **0**（仅测试） | 任意状态可写任意状态 |
| 自愈重试熔断 | `state_machine.py:224-251` | **0**（仅测试） | 手册称 3 次熔断，实际只有 `max_iterations=5` |
| 反奖励黑客 | `tests/test_anti_reward_hacking.py:9-28` | **0**（函数只存在于测试文件） | README 的「Anti-Reward Hacking Detection」无产品实现 |
| 动态工具白名单 | `mcp_server/tool_dispatcher.py` | **从未被 import** | 注册 19 个工具名，其中 16 个在 MCP/工具层无实现 |

**修复**：在 `update_task_state` 内校验 `can_transition_to`；把重试计数写入 context；把反作弊检测下沉到 runner 的 WRITE_FILE 分支（测试文件 AST 断言恒真/删除检测）；删除或重接 `tool_dispatcher`。**约 3 人日**。

### 4.5 安全边界失效（P1/P2，本地 demo 风险中等，暴露到局域网即高危）

| 问题 | 证据 | 实测 |
|---|---|---|
| 沙箱前缀判断可绕过 | `runner.py:58` `str(target).startswith(str(sandbox))` | `../proj_evil/x` 写出沙箱成功（`arch/security_probe/`） |
| `edit_file` 路径保护空转 | `utils/security.py:12` 只找 `project_path`，而 `edit_file` 用 `file_path` | 成功改写受保护的 `references/common/best_practices.md` |
| 上传文件名未净化 | `web_server.py:425-427` 把客户端可控的 `file.filename` 直接拼进路径 | 可构造含 `../` 的文件名逃逸（代码风险；PoC 未做） |
| 任意命令执行 | `tools/exec_tools.py:21-28` `shell=True`、600s | 无白名单、无审计 |
| UI/SSE 无鉴权 | `web_server.py:558-561`、`server.py:1125-1126` | 仅绑定 localhost 降低风险 |

**修复**：`Path(target).resolve().is_relative_to(sandbox.resolve())`；`edit_file` 显式接收 `project_path` 并校验；上传文件名用 `Path(name).name` 净化并限制 zip 大小/成员数；命令白名单或 cwd 限定；UI token。**1–2 人日**。

### 4.6 Web UI 的「成功」是假的（P1）

- `web_server.py:455-456`：`except SystemExit` 一律广播 `TASK_COMPLETED status=success`，而 `main()` 无论成功失败都 `sys.exit(0)`。
- `/api/system/health` 用默认值伪造 GPU/显存/LoRA 数（`web_server.py:508-511`）。
- `/api/task/stop` 只广播不停止（`web_server.py:552-555`）。
- **影响**：现场演示会「失败也显示成功、可下载半成品」；伪造硬件数据是诚信问题。

### 4.7 死代码与契约漂移（P2）

- `server.py:627-1008`（**382 行**）通用 LLM 工具调用循环不可达；`tool_params` 里 20 个工具名中 16 个在 MCP 上不存在，且漏了 `edit_file`（这是与 §4.4 的 `tool_dispatcher` 不同的一套工具名集合）。
- `memory.py`：`memory_records` 表从未创建；`save_memory_record`/`increment_memory_success` 全仓库无调用。
- `references/` 规则库、`config/settings.py` 的 `ENGINE_CONFIG`/`TEMPLATES_DIR` 均未被读取。
- OpenAI/DeepSeek 云端后端（`llm_provider.py:22-61`，工厂 `get_llm_provider`）缺 `openai` 依赖 → 手册的云端选项开箱即 `ImportError`。

---

## 5. 宣称 vs 现实：面试穿帮清单

> 完整逐条核对见 `arch/REPORT.md` §4（26 条）与 `showcase/REPORT.md` §2（18 条）。这里只留最危险的。

| # | README/文档宣称 | 现实 | 判定 | 处置 |
|---|---|---|---|---|
| 1 | 「Anti-Reward Hacking Detection」 | 只在测试文件里有函数，生产 0 调用 | ❌ 不实 | 删除该 bullet（0.25 人日）或接入 runner（1.5 人日） |
| 2 | 「MCP-based Multi-Agent System orchestration」 | MCP 只有 5 个无状态工具，无编排 | 🟡 形态不符 | 抽 `run_task()` 暴露 `orchestrate_task`（3–5 人日），或改叙事为「MCP 工具集 + CLI Agent」 |
| 3 | 「RSI 0-Token Fast-Path / 在线技能合成」 | 零件真实，但运行时永空、技能是整文件常量 | 🟠 生产不可用 | 先修 §4.2 接线，再改技能表示（见 §8） |
| 4 | 「Benchmarked Token Reduction」 | 只有行数占比（99.6%，合成文件），无真实 tokenizer/基准 | ❌ 指标偷换 | 用 `tiktoken` 实测 1 张表（0.5–1 人日） |
| 5 | 「Automated SFT & DPO Dataset Export」 | 导出器真实，但两个数据集是 2 字节 `[]` | 🟡 产物为空 | 删空文件，附 3 条脱敏样例 |
| 6 | 「16 automated tests」 | 实测 17（9 个文件）；手册又写 10 | ❌ 数字错 | 统一为「17 tests / 9 files」 |
| 7 | Project Structure 图 | `mcp-server/`、`state_machine/`、`telemetry/` 三个目录不存在；`kernel/evolution.py` 实为包 | ❌ 不实 | 用真实 tree 生成 |
| 8 | 「production-grade / enterprise」 | 无 CI、无集成测试、无鉴权、无版本策略 | 🟡 营销词过度 | 改为「research prototype / runnable locally」或补证据 |
| 9 | 「7 阶确定性 FSM」 | 9 个状态常量（8 工作态 + HUMAN_INTERRUPT）；实际路径只覆盖 4 个（create 4 个 / diagnose 3 个） | 🟡 口径不符 | 改「8+1」并说明实际路径 |
| 10 | 手册命令 `python mcp-server/server.py`（6 处） | 目录是 `mcp_server`（下划线），照抄必失败 | ❌ 路径错 | 全局替换并逐条跑通 |

**两个展示级硬伤（不涉及能力，但直接劝退招聘方）**

1. **README 第 40 行的代码围栏从未闭合**（全文件只有 1 个 ```` ``` ````）。按 CommonMark，**Quick Start 之后全部被渲染成一个灰色代码块**；`##` 标题也缺了。GitHub 上一半内容不可读。
2. **README 全文 0 个链接、0 张图、0 个 badge**，而 v1.1.0 的旧 README 曾有 3 枚徽章 + 1 张架构图 + 手册链接——架构图在 `12e092a` 重构时删除，徽章与手册链接在 `11fe6df` 改名时删除。**现在的 README 比历史版本更弱。**

**命名/版本系统性漂移**：`MAS-Engine` / `Company AI Toolkit` / `Company Dev Toolkit` / `company-ai-toolkit` 四个名字；tag `v1.0.0`/`v1.1.0` vs `pyproject` 0.2.0；测试数 16/10/17；工具数 16/5；token 降噪 85%/90%/96.5%；端口 8000/8001。工程面试官对「数字对不上」极度敏感。

---

## 6. 核心论题评估：「以最小体量模型达到大体量模型约 90% 代码工程能力」

> 先说结论：**这是一个好问题，但当前仓库没有回答它的任何数据。** 仓库内检索不到关于「小模型能力≈大模型 90%」的定义、数据集、评测脚本或结果文件（只有与模型能力无关的「Token 降噪 90%+」文案）；README 也没有写这个卖点。
>
> **2026-11-08 补跑更新**：原脚本在作者本机环境复跑得到 **18/20 = 90.0%**（HumanEval/0–19，原 adapter/数据集，修正 PATH 后）。但该 20 题正是训练集前 20 条（训练 ~2.93 epoch），因此这是**样本内记忆率**，不是泛化精度；首次 0/20 是评测脚本用裸 `python` 调 pytest 的 PATH 伪影。详见附录 D。

### 6.1 仓库内可用的评测证据：≈0

- 唯一的基准脚本是 `scripts/benchmark_complex_tasks.py`：3 个手写 case，硬依赖仓库外 `127.0.0.1:8000` 的 `mas-fixer-specialist`，只 `print` 通过率，不落盘、无基线、无 seeds、无 token 统计。
- 无 HumanEval/MBPP/SWE-bench 等公开集接入；无「大模型 vs 小模型」对照；无 RSI on/off 消融。
- `telemetry_steps=[]`，所以连「token/任务、尝试轮次、延迟」都无法统计。

### 6.2 外部基线：repo 级任务上，「90%」目前不成立

| 模型/配置 | SWE-bench Verified | 相对前沿（约 85–95%） |
|---|---|---|
| SWE-Star-7B | 36.4%（Pass@1 32.8%） | ≈ 40% |
| SWE-Star-14B | 52.8%（Pass@1 49.8%） | ≈ 55–60% |
| SWE-Star-32B | 57.1%（Pass@1 52.4%；Pass@16 75.5%） | ≈ 60–65% |
| 前沿（Claude Fable 5 / Opus 4.8 / Sonnet 5） | 95% / 88.6% / 85.2%（厂商口径） | — |

来源：[SWE-Star 技术博客](https://logicstar.ai/blog/swe-star)（2026-02，Qwen2.5-Coder 系列 + 25 万轨迹蒸馏）、[SWE-bench Verified 榜单](https://www.respan.ai/models/benchmarks/swe-bench-verified)（2026-11 快照，厂商自报）。这些数字受 harness 影响很大，不能直接横向比较，但足以说明**数量级**：标准 repo 级任务上，小模型是前沿的 **40–65%**，不是 90%。

> 口径提醒：SWE-Star 的 57.1% 是「最多 3 次尝试」协议；与前沿单发对比时应看 Pass@1 列（32.8 / 49.8 / 52.4）。

### 6.3 但「90%」在三种条件下是可以辩护的

1. **窄任务分布 + 强脚手架**：只做「已知失败信号下的单文件/单函数修复」，配合 AST 切片、语法门禁、测试验证器、重试。这正是本项目已有的机制组合。外部证据：Scaffold Effect 研究指出 harness 与 model 的配对比单纯升级模型更能解释成本/效果差异（[Zenodo PDF](https://zenodo.org/records/19819492/files/scaffold-effects-paper.pdf?download=1)；摘要口径：harness 导致 tokens/solved 最多 40× 差异，pass-rate 差异仅 2–10pp）；受限场景下「小模型 + 可靠性护栏」可以接近前沿（如 [Forge（ACM CAIS '26）](https://doi.org/10.1145/3786335.3813193) 报告的 8B 模型 99.3% vs Sonnet 100%，18 个场景 × 50 次，属受限场景）。
2. **多小模型协作**：用规划/执行/评审多个小模型 + 文件系统通信，在窄任务集上可超过单次前沿模型。外部证据：[Memdoor 的 team-solve 实验](https://github.com/guregodevo/memdoor/blob/15d50a2130cd2772388da49fdfeb7e2a382006aa/web/public/docs/team-solve.md)（5 个 27B 智能体在 LiveCodeBench Hard 前 10 题均值 9.8/10，单次 Fable 5 为 8.0/10）。**限定**：样本仅 10 题 × 5 次，作者自家 harness 为 9.6，差异在噪声内、污染未排除，只能作为「存在性」证据，不能作为普遍结论。
3. **成本维度而非能力维度**：不宣称「一样强」，而宣称「在重复错误上，用 0-token 技能命中把 token 成本降到 X%，同时保持 pass@1 不降」。这是本项目最有差异化、也最容易量化的口径。

### 6.4 如何把「90%」变成可写进简历的数字

**最小预实验 E0（约 1 周，详见 §8.3 的正式 MVE）**：

- 20–30 个任务：15–20 个来自 HumanEval/MBPP 的单函数修复 + 5–10 个自造多文件小项目（含失败测试）。
- 3 组对照 × 3 seeds：A = 大模型单发；B = 小模型单发；C = 小模型 + MAS-Engine（切片 + 验证器 + 重试 + RSI）。
- 指标：任务级 pass@1、平均尝试次数、token/任务、P50 延迟、成本；报告 Wilson 95% CI。
- 交付：`benchmarks/run.py` 一条命令复跑；`results.json` 进仓库；README 表格；失败案例公开。

> 正式 MVE（E1）见 §8.3：60 题（36 挖掘 / 24 留出）、2×2 四条件（C0–C3）、3 seeds、10 天；E0 只用于验证评测脚本与模型可达性，不用于对外报数。

- **无论结果是多少（哪怕 60–70%），只要可复现，可信度都远高于无证据的 90%。**

### 6.5 面试措辞建议

- ✅ 可以说：「在**自建的 N 题修复基准**上，小模型 + 确定性脚手架达到前沿模型单发的 X%；在重复错误类别上 token 成本下降 Y%。」
- ✅ 可以说：「我的研究方向是**用验证器与技能缓存补小模型的能力短板**，而不是训练更大的模型。」
- ❌ 不要说：「实现了 RSI 自我进化」「小模型达到大模型 90% 能力」「0-token 自愈已上线」「production-grade」——目前都无证据。

---

## 7. 优化方向（按 ROI 排序）

> 原则：**先修可信度，再修正确性，再做可证明性，最后才做研究增量。** 不要先加新功能。

### 7.1 P0：可信度修复（约 1 周，2.5–4 人日）

| 动作 | 验收 | 工作量 |
|---|---|---|
| 重写 README 首屏 + 修 Markdown 围栏/标题 + 真实结构树 + 统一数字 | GitHub 渲染无代码块吞并；结构树与 `tree` 一致；17 tests/9 files；版本/端口/工具数各只有一套 | 0.5 人日 |
| 删除未实现的「Anti-Reward Hacking」声明（或接入实现） | README 不再出现无实现的能力；若实现，给模块路径 + 测试 | 0.25 / 1.5 人日 |
| 删除 2 字节数据集；补 `.env.example`；清理 `.gitignore` 死规则 | 仓库无空数据文件；新用户可照 README 建 `.env` | 0.25 人日 |
| 修 `docs/USER_MANUAL.md` 的 6 处 `mcp-server/` 路径、端口、测试数；补 `--ui` 场景 | 手册命令逐条可跑通；README 与手册互链 | 0.5 人日 |
| 加 CI（ruff + pytest，3.10/3.11/3.12 矩阵）+ badge | GitHub Actions 绿勾；README badge 可点 | 0.5 人日 |
| 统一命名（README 标题/结构树/FastMCP 名 → MAS-Engine）与版本策略 | 仓库内不再出现 `Company *`；`pyproject` 版本与 tag/release 对齐 | 0.5 人日 |

**这一档做完，项目从「看起来像吹的」变成「看起来是真的」。**

### 7.2 P1：核心链路补真（约 2–4 周，11–18 人日）

按依赖顺序：

1. **修 telemetry step 记录 + 统一两套数据契约**（1–2 人日）→ RSI/SFT/DPO 才有燃料。
2. **修棕地定位**：解析失败文件/行号 → `get_code_slice` → diff/定点替换 → `sys.executable -m pytest` + 目标 venv 探测（3–5 人日）→ 项目才有「真实自愈」。
3. **把 FSM 白名单/熔断接进 `update_task_state`**（1 人日）→ 「确定性治理」才成立。
4. **反作弊下沉到 runner + 测试文件保护**（1 人日）→ README 才敢写这条能力。
5. **抽 `run_task()` 并以 MCP tool 暴露**（3–5 人日）→ 「MCP Agent」叙事才成立；若不做，就改叙事，不要硬写。
6. **Web UI 失败语义修正 + 去掉伪造指标**（1–2 人日）→ demo 可信。
7. **安全边界修复**（1–2 人日）→ 至少 `..` 逃逸、`edit_file` 保护目录、上传文件名逃逸要堵住。

**这一档做完，项目从「能跑」变成「能正确跑」。**

### 7.3 P2：可证明性（约 1–2 个月）

- 60 题 MVE（见 §8.3），产出第一张 `RSI off vs on` 表。
- 真实 tokenizer 降噪表（`tiktoken`，5–10 个真实文件）。
- `--ui` 60 秒 GIF（现已验证 5173 可用）+ 一个含 bug 的示例 Zip。
- 真实 SFT/DPO 导出样例（脱敏 3 条），删除空数据集。
- CI 加集成测试：`server.main()`、MCP stdio、`--ui` 启动、`--http` 握手。

### 7.4 P3：RSI 研究化（3–6 个月）

见 §8。核心是 **Gate 0（修传送带）→ MVE（2×2 消融）→ patch 化 + 晋升验证 → archive/evaluator 脚手架自进化**。不要跳过 Gate 0 直接做「自我进化」。

### 7.5 不建议做的事

- ❌ 先加新工具/新语言适配器：现在连一条棕地链路都没打通，加宽度只会增加展示漏洞。
- ❌ 重写整个项目：零件质量尚可，重写成本高、收益低；按 §7.2 做外科手术即可。
- ❌ 把「MCP Agent」当成既成事实写进简历：要么补 `run_task()`，要么诚实地说「MCP 工具集 + CLI Agent」。
- ❌ 先做 LoRA/SFT 训练：数据为 0，训练出来也无法归因。

---

## 8. RSI 路线（浓缩版）

> 完整版见 `rsi/ROADMAP.md`（390 行，含每阶段实验设计、指标、风险、退出标准）。这里只给决策层摘要。

### 8.1 现状判定

| 项 | 结论 |
|---|---|
| 零件是否存在 | ✅ 三个模块真实存在（约 240 行）：`TrajectoryMiner`、`SkillSynthesizer`、`EvolvedSkillRegistry` |
| 端到端是否通 | ❌ 传送带断裂：`steps` 恒空 → 挖掘恒空 → 技能库空 → 快车道永不命中 |
| 技能语义是否正确 | ❌ 错误：技能 = 上次修复的**整文件常量**，忽略输入源码；实测「不同 bug 同签名」会整文件覆盖 |
| 是否有验证器 | ❌ 无：唯一判据 `fixed != source_content` |
| 是否有量化证据 | ❌ 无：数据集 `[]`，无命中日志，无 benchmark |
| 学术定位 | Voyager / Agent Workflow Memory / SkillWeaver 家族的**经验复用雏形**，不是 DGM 意义上的 RSI |
| 求职可写性 | 可写「设计与实现」，不可写任何效果数字 |

**三个致命事实**

1. `telemetry_steps = []`（`server.py:187`）后全仓无 append；实测归档 1 个 SUCCESS 会话，挖出 0 pattern。
2. `reload_skills()` 后紧接 `break`（`server.py:620-625`），本进程内「动态扩容」无效；下次启动又因技能库空而无技能。
3. 技能晋升无 replay/回归/置信度；`kernel/skills/*.py` 会被 `importlib` 执行，且目录不在 gitignore 内——**「技能」= 随仓库分发的可执行代码**，供应链风险。

### 8.2 Gate 0：修传送带（第 1 周，3–4 天）

| 任务 | 验收 |
|---|---|
| G0-1 轨迹落库：在 `WEB_TESTING`/`SELF_HEALING` 追加结构化 step | 20 个任务跑完，≥18 个会话 `steps` 非空；挖出 ≥3 条 pattern；失败任务也归档 ≥10 条 |
| G0-2 修复目标定位：回填 `source_files`/`test_files`，解析 traceback 首个项目内文件 | 10 个分布在 5 个文件的 bug，10/10 写对文件（当前 0/10） |
| G0-3 技能表示改 patch：锚定编辑，不存整文件 | 同签名不同文件 → `hit=False`；同文件 → 只改目标片段；三引号/Unicode 安全 |
| G0-4 最小晋升验证器：候选目录 + replay + 幂等 + 锚点唯一 | 3 条投毒技能 100% 拒；5 条真技能 100% 晋升 |
| G0-5 安全边界：路径/命令/技能 manifest | 6 个 `..` 逃逸 6/6 拦截；危险命令 4/4 拒；篡改技能启动即拒 |

**Gate 0 完成标志**：同一台机器跑 20 个任务 → ≥3 个技能生成 → 第 2 轮有命中 → 有命中日志与计数。**这是从 0 到 1 的分界线，也是简历第一句话成立的前提。**

### 8.3 阶段一：MVE（0–1 月，10 天）

**2×2 消融 + 留出集**：

| 条件 | 技能表示 | 晋升验证 |
|---|---|---|
| C0（基线） | 无技能库 | — |
| C1 | 整文件常量（现状） | 无 |
| C2 | 锚定 patch | 无 |
| C3 | 锚定 patch | replay + 幂等 + 锚点唯一 |

- 数据：60 题 = 36 挖掘 / 24 留出；12 个种子模块 × 5 类变异；3 seeds。
- 指标：留出集 `pass@1`、`tokens/task`、`skill_hit_rate`、`skill_precision`（≥0.85）、`false_hit_rate`（≤0.15）、`regression_rate`（=0）。
- 成功判据：C3 相对 C0 `tokens/task` ≤0.70，`pass@1` 不降；或 `pass@1` +5pp。
- 交付：`bench/mve/` + `results/*.json` + README 6 行「Measured Results」+ 复现命令。

**简历口径（MVE 完成后）**：
> 在自建 60 题修复基准（36 挖掘/24 留出，3 seeds）上，实现错误签名驱动的确定性技能缓存与晋升验证器：留出集 pass@1 从 A% 到 B%（+Xpp），重复错误类别的 tokens/task 下降 Y%，技能命中精度 Z%，零回归。

### 8.4 阶段二：从「缓存」到「可泛化技能库」（1–3 月）

- **表示层**：`{op, anchor(AST 归一化), replacement, params, preconditions}`；支持 `replace_expr`/`insert_guard`/`rename_symbol`；拒绝整文件替换与触碰测试文件。
- **检索层**：签名 + 栈帧函数名 + 语言 + embedding，top-k + 置信度阈值；未命中回落 LLM。
- **验证层**：测试文件哈希白名单、变异测试、双留出（promotion replay 集 / 最终 holdout）。
- **组合层**：技能链（≤3），整链 replay 通过才晋升。
- **实验**：120 题（80 挖掘/40 留出）× 3 seeds；跨项目 A→B；4 组消融；20 个安全红队用例。
- **退出标准**：跨项目 +3pp；4 组消融能解释每个组件；红队 100% 拦截；4–6 页技术报告。

### 8.5 阶段三：脚手架级自进化（3–6 月）

- 可进化对象 = agent 配置（prompt 模板、FSM 转移表、工具白名单、检索策略、重试策略），**不含**评测脚本/测试/.env/安全模块。
- Archive + 谱系 + `score = pass@1 − λ·tokens/task`；独立子进程 + 沙箱评测；50 题封闭集只在 Gate 打开一次。
- 指标：5 代后 dev +8pp、封闭集 +5pp；红队 0 成功；同 seed 复现差异 ≤2pp。
- 边界：**只叫 scaffold-level self-improvement**，不要叫 RSI；引用 STOP 的措辞先例（"not full recursive self-improvement"）。

### 8.6 差异化定位（诚实版）

- **成本维度**：`tokens/task`、`LLM calls/task`、命中率/精度——不与 SOTA 正面比 pass rate。
- **安全晋升门**：LLM 合成技能 → replay/回归/锚点唯一 → 才入库。这正好回应 DGM 论文自曝的 reward hacking，是本项目最可能做出小贡献的点。
- **确定性内核 + 物理门禁**：`ActionChunkRunner` 的 barrier 语义与语法门禁可升级为「技能晋升验证器」。

### 8.7 红线

1. 不改/不删测试文件来「通过」；测试文件哈希白名单是硬门禁。
2. 不用评测/留出集做挖掘或调参；封闭集只在 Gate 打开。
3. 技能不得写入仓库可提交路径；运行时只读 + manifest 校验。
4. 自修改产物必须沙箱评测 + 人审 + 可回滚；评测器不可被修改。
5. 不得把「脚手架级自改进」写成「RSI/递归自我改进」。
6. 任何提升声明必须附：数据集规模、留出协议、seeds、复现命令。

---

## 9. 求职展示方案

### 9.1 重新定位（一句话）

> **MAS-Engine：一个确定性的代码修复智能体内核**——用 FSM 治理、ActionChunk 原子执行、AST 切片与测试验证器，在重复失败上做零 LLM 调用的技能回放，并给出可复现的成本/通过率数据。

比「production-grade 自主编码内核」「MCP 多智能体编排」更可信，也更容易用现有资产证明。

### 9.2 README 重构（首屏 20 行内给 3 个可验证入口）

```
# MAS-Engine
> 确定性代码修复智能体内核：8+1 状态 FSM + AST 切片 + 物理测试闭环 + 可验证的技能回放。

[CI 绿] [pytest 17 passed] [Python 3.10–3.12] [MIT]

[60 秒 GIF：--ui 上传含 bug 项目 → 自愈 → diff → 测试绿]

## 60 秒验证
pytest -q                              # → 17 passed
python mcp_server/server.py --ui       # → http://127.0.0.1:5173
python benchmarks/run_mve.py           # → 结果表（做完 MVE 后）

## 它解决什么问题（每条 1 行 + 对应机制）
## 架构图（mermaid）+ 真实目录树
## 可复现指标（表：任务集/通过率/尝试次数/耗时/token）
## 快速开始（每步给预期输出）
## 已知限制 / 路线图（诚实：Python/PHP；RSI 仅命中已挖掘签名）
## License / 作者 / 联系方式
```

### 9.3 三个可展示 Demo（按现有资产）

| Demo | 现状 | 要补什么 | 指标 |
|---|---|---|---|
| A. `--ui` 可视化自愈工作台 | ✅ 已实测启动成功（5173，HTTP 200，4.17s）；页面有 7 步任务时间线（UI 展示；真实 FSM 为 8+1 状态）、上传/任务、Diff、测试控制台、数据集导出 | 录 60–90s GIF；准备含 bug 示例 Zip；README 首屏嵌入；`--ui` 需本地 8000 模型服务才能跑「物理自愈」 | 修复前后 diff、pytest 绿、状态步数、总耗时 |
| B. RSI 0-Token 快车道 | ✅ 单测 + 独立探针：命中 0.048ms，无 LLM/网络；❌ 真实运行时技能库为空 | 先做 Gate 0；再录「失败→挖掘→合成→二次命中」脚本 | 命中耗时、LLM 调用=0、技能数、命中精度 |
| C. AST 切片降噪 | ✅ 切片真实；❌ 指标是行数比 | 用 `tiktoken` 对 5–10 个真实文件测全文 vs 切片 | 平均 tokens 降幅、enclosing_symbol 命中率 |

### 9.4 面试叙事（90 秒）

1. **问题**（15s）：LLM 写代码在真实工程里三个失效——大文件上下文迷失、失败后死循环烧钱、为过测试偷改断言。
2. **方案**（30s）：控制面 8+1 状态 FSM（白名单迁移 + 熔断 + 人工中断），执行面 ActionChunk/ActionPrimitive，上下文 AST 切片，修复后物理 pytest 回归，失败模式固化为技能（下次零 LLM 调用命中）。
3. **证据**（25s）：17/17 单测、ruff 全绿、MCP stdio/SSE 握手、`--ui` 可现场演示、RSI 命中 0.048ms（本地日志）；MVE 通过率/token 表（做完后）。
4. **量化**（15s）：自愈通过率、平均尝试轮次、上下文 tokens 降幅、单次修复延迟。
5. **边界**（5s）：仅 Python/PHP；RSI 依赖历史签名；反作弊是正则级（实现后）。

**高频追问口径**：

- 「为什么不用 ReAct/LangGraph？」→ FSM 保证确定性迁移与可审计轨迹；ReAct 无法保证不跳到非法状态。
- 「90% 有数据吗？」→ 现在没有，所以我先做 60 题 MVE；我关心的是「窄任务 + 验证器下小模型能否接近前沿」，不是全量 SWE-bench。
- 「RSI 合成的代码直接执行，安全吗？」→ 承认是原型级，已设计候选目录 + replay + manifest 的晋升门（Gate 0 后）。
- 「为什么只有 2 stars？」→ 项目未推广 + 近期在重构；重点转向可验证指标。

### 9.5 仓库卫生清单（发布前）

- GitHub About 描述改掉已删除的「progressive tool discovery」；加 topics：`mcp`、`coding-agent`、`llm`、`python`、`self-improving`。
- 删 `dataset_*_team.json` 空文件；补 `.env.example`；修 `.gitignore` 死规则。
- `pyproject.toml`：`license = "MIT"` + `license-files`、`project.urls`、`classifiers`、`keywords`；版本与 release 对齐。
- Dockerfile 的 `CMD` 从 `pytest -v` 改为服务入口；compose 暴露端口；非 root 用户。
- Release notes 重写或删除旧 release（当前 v1.0.0 的「16 工具/降本 85%」与代码不符）。
- 补 `docs/ARCHITECTURE.md`（mermaid 六层 + 状态迁移图）与 `CHANGELOG.md`。

### 9.6 措辞红线（现在不能用）

- ❌ 「实现 RSI 递归自我改进 / 自我进化」
- ❌ 「0-token 自愈已上线 / 秒级修复」
- ❌ 「自我进化带来 X% 提升」
- ❌ 「Anti-Reward Hacking 已内置」
- ❌ 「production-grade / enterprise」
- ❌ 「小模型达到大模型 90% 能力」（无数据前）

---

## 10. 需要你决策的事 + 剩余风险

### 10.1 决策点

| # | 决策 | 选项 | 影响 |
|---|---|---|---|
| D1 | 「90%」是已有实测数据，还是设计目标？ | A. 有外部/本地数据 → 补进仓库；B. 没有 → 改口径为「窄任务 + 验证器」并做 MVE | 决定简历主叙事与 P2 工作量 |
| D2 | 求职投递时间线（2 周 / 1 个月 / 3 个月）？ | 2 周 → 只做 P0；1 个月 → P0+P1；3 个月 → P0+P1+P2 | 决定取舍 |
| D3 | 本地 7B 多 LoRA 运行时（`serve_adapters.py` + 权重）能否公开/录屏？ | 能 → 补进仓库或 docker；不能 → 改 DeepSeek API 复现，并诚实标注 | 决定端到端 demo 的可复现性 |
| D4 | 项目定位：MCP 原生 Agent vs MCP 工具集 + CLI Agent？ | 前者需 `run_task()` MCP tool（3–5 人日）；后者改 README 叙事（0.5 人日） | 决定最大架构风险的处置 |
| D5 | MySQL 是否改为可选/默认 SQLite？ | 改 → 降低 onboarding 摩擦；不改 → 保留降级但文档写清 | 影响 5 分钟上手体验 |

### 10.2 剩余风险

1. **e2e 探针用 stub LLM**：只验证控制流，不评价真实模型质量；真实 7B/DeepSeek 的效果仍未测。
2. **外部基准数字受 harness 影响**：SWE-Star/榜单数字用于数量级判断，不能直接横向比较。
3. **合成 benchmark 的外推性**：MVE 的 60 题若太简单，结论不能代表真实工程；需补 5–10 个真实 bug 副实验。
4. **评测成本**：720 runs 总量（60 题 × 3 seeds × 4 条件，每条件 180）需要机时；本地 7B 约 15–30s/题。
5. **技能执行安全**：`kernel/skills/*.py` 被 `importlib` 执行，供应链面真实存在；Gate 0-5 必须先做。
6. **FastMCP 版本漂移**：当前 4.1.6 下 stdio/SSE 均可用，但代码写于 2.x 时代；`--http` 的 `sse_app` 已不存在（用 `http_app(transport='sse')`），升级需回归。
7. **README 修复的边际收益递减**：P0 只解决「看起来可信」，不解决「真的有效」；不要停在 P0。
8. **未验证项**：Docker build、真实 IDE 客户端、真实模型下的端到端自愈、mypy。

---

## 附录 A：证据索引

| 材料 | 路径 | 说明 |
|---|---|---|
| 架构审计 | `workspaces/review-2026-11-08/arch/REPORT.md` | 445 行；mermaid 调用链、逐跳 file:line、模块评级、26 条 README 核对、Top 10 |
| RSI 评估 | `workspaces/review-2026-11-08/rsi/REPORT.md` | 330 行；现状拆解、24 行能力矩阵、失效模式、SOTA 对照 |
| RSI 路线 | `workspaces/review-2026-11-08/rsi/ROADMAP.md` | 390 行；Gate 0 + 三阶段 + 10 天 MVE + 指标公式 + 红线 |
| 可运行性证据 | `workspaces/review-2026-11-08/verify/EVIDENCE.md` | 604 行（含 §12 追加验证）；所有命令/输出/退出码/时间戳 |
| 求职展示审查 | `workspaces/review-2026-11-08/showcase/REPORT.md` | 458 行；README 可信度、仓库卫生、展示策略、Top 10 |
| 对抗性复核 | `workspaces/review-2026-11-08/showcase/ADVERSARIAL_REVIEW.md` | 200 行；a–m 逐项核对与 M1–M20 修正记录 |
| RSI 探针 | `workspaces/review-2026-11-08/rsi/evidence_rsi_probe.py` | 可独立复现「挖 0 条/同签名碰撞/整文件覆盖」 |
| 架构探针 | `workspaces/review-2026-11-08/arch/probes/*.py` | 静态/导入/e2e/安全/MCP stdio 五类探针 |
| 原始日志 | `workspaces/review-2026-11-08/verify/*.log` | install/pytest/ruff/import/mcp/ui/http/benchmark/token/rsi |

## 附录 B：30 天行动清单（建议）

**第 1 周：可信度**
- [ ] 修 README 围栏/标题/结构树/数字；删反作弊声明；统一命名与版本
- [ ] 删空数据集；补 `.env.example`；修手册 6 处路径/端口/测试数
- [ ] 加 CI（ruff + pytest + 集成测试骨架）+ badge
- [ ] 用 `tiktoken` 出真实降噪表（半天）

**第 2 周：核心链路**
- [ ] telemetry step 落库 + 统一数据契约
- [ ] 棕地定位：traceback → 文件/行号 → 切片 → 定点替换
- [ ] FSM 白名单/熔断接入 + 反作弊下沉 runner
- [ ] `--ui` 录 60s GIF + 示例 Zip

**第 3 周：MVE**
- [ ] 60 题数据集（36 挖掘/24 留出）+ 3 seeds
- [ ] 2×2 消融（C0/C1/C2/C3）+ 结果 JSON + README 表
- [ ] 技能晋升验证器（replay + 幂等 + 锚点唯一）

**第 4 周：复盘与展示**
- [ ] 按结果重写简历/README 数字
- [ ] 补 4–6 页技术报告（含失败分析）
- [ ] 决定是否进入阶段二（可泛化技能库）

## 附录 C：外部参考

- SWE-Star: https://logicstar.ai/blog/swe-star
- SWE-bench Verified 榜单（2026-11 快照）: https://www.respan.ai/models/benchmarks/swe-bench-verified
- The Scaffold Effect（Zenodo）: https://zenodo.org/records/19819492/files/scaffold-effects-paper.pdf?download=1
- Memdoor team-solve: https://github.com/guregodevo/memdoor/blob/15d50a2130cd2772388da49fdfeb7e2a382006aa/web/public/docs/team-solve.md
- Voyager: https://arxiv.org/abs/2305.16291
- Reflexion: https://arxiv.org/abs/2303.11366
- Agent Workflow Memory: https://arxiv.org/abs/2409.07429
- SkillWeaver: https://arxiv.org/abs/2504.07079
- Darwin Gödel Machine: https://arxiv.org/abs/2505.22954
- AlphaEvolve: https://arxiv.org/abs/2506.13131
- SEAL: https://arxiv.org/abs/2506.10943
- STOP（scaffold 自改进边界）: https://arxiv.org/abs/2310.02304

## 附录 D：90% 复跑结果（2026-11-08 决策后补充）

- **复跑**：作者原脚本 `benchmark_model_suite.py`、原 adapter、原数据集、同机 RTX 4060；修正 PATH（脚本内裸 `python` → 有 pytest 的 `mas-llm` env）后，**Pass@1 = 18/20 = 90.0%**，format_rate 100%，TPS 14.39，失败题 HumanEval/06、/19（/19 为 `sort_numbers('')` 的 `KeyError` 空串边界 bug）。
- **首次 0/20 作废**：原因是评测脚本内部用裸 `python -m pytest`，落到没有 pytest 的 base conda，20/20 全失败；不是模型问题，也不是 LoRA 未挂载（诊断确认 PeftModel、r=32、80M 可训练参数）。
- **定性**：该 20 题 = `dataset_developer_sft.json` 前 20 条（HumanEval/0–19），adapter 训练用了这 164 条约 2.93 epoch → 这是**样本内 Pass@1（训练集记忆率）**，不是泛化精度。
- **对外表述**：可以说「20 题 HumanEval 样本内 Pass@1 = 90%（18/20），已复现」；不能说「精确度 90%」「达到大模型 90% 能力」。发布前需补：留出集重训/重评、base（无 LoRA）对照、大模型对照、结果 JSON 落盘。
- 证据：`rsi/EVIDENCE-90.md` §7、`rsi/EVAL-DIAGNOSIS.md`、`rsi/suite20_fixed.log`。

---

> **最后一句**：这个项目最诚实的定位是「一个可运行的代码修复智能体机制原型 + MCP 工具集」。它离「可展示」只差两步：**把宣称与证据对齐（1 周）**，以及**做出一个可复现的 MVE（2–3 周）**。做完这两步，它足以支撑一次有说服力的面试；在那之前，任何「RSI/90%/production-grade」的表述都是负资产。
