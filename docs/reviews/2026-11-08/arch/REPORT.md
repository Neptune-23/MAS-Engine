# MAS-Engine 架构与实现审计报告

> 审计对象：`D:\Python\Agent\company-ai-toolkit\.agents\worktrees\dsh-d105fa3d-5e97`
> HEAD：`592f2d5`（`main` / `origin/main` 均为同一提交；`git rev-list --left-right --count` = 0/0，`git diff main...HEAD` 为空）
> 审计日期：2026-11-08；最后提交时间：2026-09-19（距审计约 7 周，不是“数月”）
> 方法：全量静态阅读 + 在 `git archive HEAD` 快照中运行的只读探针（`arch/probes/`）+ 交叉引用 tester 的真实命令证据（`verify/`）
> 口径：只认代码与可复现实验，不认 README 形容词。所有 `file:line` 相对仓库根。
> 只读声明：仓库 tracked 文件零改动（`git status --porcelain` 为空）；全部实验在 `workspaces/review-2026-11-08/arch/probe/` 快照中执行。

---

## 0. 一页结论（先给判断）

**一句话：MAS-Engine 是一个“零件真实、主装配线只接通了一半”的原型——MCP 工具箱、adapter、chunk runner、telemetry、RSI 零件都能单独运行，但最核心的“MCP 驱动的自主编码 Agent”“棕地精准自愈”“可量化的自我进化”三条主线在生产调用链上都断了。**

| # | 结论 | 关键证据 |
|---|---|---|
| 1 | **MCP 入口没有 Agent，只有 5 个无状态工具**。FSM、chunk runner、telemetry、evolution 都不经过 MCP；自主 Agent 只存在于 `--standalone/--create/--project` CLI 里 | 5 个 `@mcp.tool()`（`mcp_server/server.py:75-104`）；MCP 分支只 `mcp.run()`（`:1114-1130`）；实测 `initialize`+`tools/list` 返回 5 工具 |
| 2 | **棕地（`--project`）自愈无法定位失败文件**：不解析 pytest 输出、不调用 `analyze_project_structure`，目标文件回退到 `main.py`；实测把修复写到新建的 `main.py`，原 `app.py` 一字未改 | `mcp_server/server.py:533-537`；`arch/e2e_diagnose_stderr.log`：`MAIN_PY_CREATED=True`、`APP_PY_UNCHANGED=True` |
| 3 | **Telemetry 轨迹恒为空 → RSI 与 SFT/DPO 全链路空转**：`telemetry_steps = []` 初始化后从未 append，直接归档；挖掘器永远拿不到 fixer step；仓库数据集为 `[]`（各 2 字节） | `server.py:187, 606-614`；`kernel/evolution/miner.py:71-91`；`data/telemetry/` 只有 `.gitkeep`；`dataset_sft_team.json`/`dataset_dpo_team.json` 十六进制 `5B 5D` |
| 4 | **FSM 治理、自愈熔断、反奖励黑客、动态工具白名单在生产均为“死代码/仅测试”**：`can_transition_to` 生产 0 调用；`record_healing_attempt` 仅测试调用；anti-reward 检测器只定义在测试文件里；`DynamicToolDispatcher` 从未被 import | 静态探针：`CALL can_transition_to prod=[]`、`record_healing_attempt prod=[]`、`DynamicToolDispatcher total=0`；`tests/test_anti_reward_hacking.py:9-28` |
| 5 | **README 的结构图/命令/测试数大面积失真**：顶层无 `state_machine/`、`telemetry/`、`mcp-server/`；`kernel/evolution` 是包不是 `evolution.py`；测试实数 17 不是 16（手册写 10）；SSE 端口代码是 8001 而手册写 8000；`--ui` 完全未文档化 | `Test-Path` 结果；AST 统计 `COLLECTED_TEST_FUNCS=17`；`server.py:1125-1126`；手册 `docs/USER_MANUAL.md:176,206,210` |

**三个最高杠杆的修复（按投入产出排序）**

1. **把 CLI 主循环抽成 `run_task()` 并以一个 MCP tool（如 `orchestrate_task`）暴露；同时把 `can_transition_to`、`record_healing_attempt` 真正接到状态更新路径上。** 这一刀同时修复“MCP 无 Agent”和“FSM 治理是装饰”两个最伤可信度的问题。约 3-5 人日。
2. **修棕地链路：从测试输出解析失败文件/行号 → `adapter.get_code_slice` 取上下文 → 生成 diff/整文件 → 测试命令改用 `sys.executable -m pytest` 并探测目标项目 venv。** 这是唯一能演示“小模型靠验证器补能力”的功能。约 3-5 人日。
3. **接通 telemetry step 记录并产出第一份可复现 eval（20-30 个人工缺陷任务，报 pass@1、token/任务、尝试次数；脚本+JSON+日志进仓库）。** 修 `steps=[]` 本身只需 1-2 人日；评测再加 3-5 人日。没有这组数字，简历上“小模型≈90% 大模型”只能是主张，不能是证据。

---

## 1. 真实架构：三条互不相通的入口

### 1.1 Mermaid 调用链（实线 = 真实调用；虚线 = 存在代码但未接线/不可达）

```mermaid
flowchart TB
  subgraph EA["入口 A：MCP 客户端（stdio / SSE）"]
    M1["FastMCP('Company Dev Toolkit')<br/>server.py:59"]
    M2["5 × @mcp.tool()<br/>server.py:75-104"]
    M3["tools/*_impl<br/>analysis_tools.py:7,135,225<br/>exec_tools.py:7 · edit_tools.py:6"]
  end

  subgraph EB["入口 B：CLI（唯一真正的 Agent 循环）"]
    C1["main()<br/>server.py:127"]
    C2["argparse --create/--project/--task/--lang<br/>server.py:134-150"]
    LOOP["while iteration &lt; 5<br/>server.py:319-1008"]
    FSM["TaskStateMachine<br/>state_machine.py:43<br/>update/get :193/:157"]
  end

  subgraph EC["入口 C：Web Dashboard（未文档化）"]
    W1["FastAPI app<br/>web_server.py:25"]
    W2["POST /api/task/upload-and-run<br/>web_server.py:412-462"]
    W3["Thread + 改写全局 sys.argv<br/>web_server.py:437-461"]
  end

  LLM["LLMProvider.generate_response<br/>llm_provider.py:121 / :32 / :63<br/>LocalLLMProvider STATE_MODEL_MAP :87-96"]
  RUN["ActionChunkRunner.execute<br/>kernel/runner.py:15"]
  DISP["_dispatch_primitive<br/>kernel/runner.py:45-138"]
  ADP["detect_adapter / get_adapter<br/>adapters/__init__.py:15-36"]
  FS[("写文件（先 validate_syntax）<br/>runner.py:74-85")]
  SH["execute_shell_command_impl<br/>tools/exec_tools.py:7-53<br/>subprocess shell=True"]
  TEL["TelemetryCollector.record_task_session<br/>utils/telemetry.py:96-128"]
  MINER["TrajectoryMiner.mine_successful_patterns<br/>kernel/evolution/miner.py:52-114"]
  SYN["SkillSynthesizer.synthesize_skill<br/>kernel/evolution/synthesizer.py:15-59"]
  REG["EvolvedSkillRegistry.reload_skills<br/>kernel/evolution/registry.py:18-42"]
  FAST["try_fast_path_fix<br/>registry.py:44-64"]

  M1 --> M2 --> M3
  C1 --> C2 --> LOOP
  W2 --> W3 -->|"import server; main()"| C1
  LOOP --> FSM
  LOOP --> LLM
  FSM --> RUN
  LOOP -->|"WRITE_FILE chunk"| RUN
  RUN --> DISP --> ADP --> FS
  LOOP -->|"WEB_TESTING"| SH
  LOOP -->|"DELIVERY_COMPLETED"| TEL
  TEL -.->|"steps=[]（server.py:187,612）"| MINER
  MINER -.->|"永远空结果"| SYN
  SYN -.-> REG
  REG -.-> FAST
  FAST -.->|"注册表为空，永不命中"| LOOP
  M2 -.->|"❌ 不存在这条边"| FSM
  M2 -.->|"❌ 不存在这条边"| RUN
  M3 -.->|"❌ 不存在这条边"| TEL

  classDef dead fill:#ffe6e6,stroke:#cc0000,stroke-dasharray: 4 3,color:#660000;
  class MINER,SYN,REG,FAST dead;
```

**文字版链路（含真实函数名）**

- **A. MCP**：`mcp.run()`（`server.py:1130`）→ FastMCP 分发 → `analyze_project_structure` / `infer_build_steps` / `execute_shell_command` / `get_code_slice` / `edit_file`（`server.py:75-104`）→ `tools.analysis_tools.*` / `tools.exec_tools.execute_shell_command_impl` / `tools.edit_tools.edit_file`。**这条链不 import `TaskStateMachine`、不创建 `ActionChunkRunner`、不写 telemetry。**
- **B. CLI**：`main()`（`:127`）→ 解析参数（`:134-150`）→ standalone 分支（`:168-1112`）→ `TaskStateMachine`（`:60`，`state_machine.py:43`）→ `while` 状态分派（`:319-625`）→ `LLMProvider.generate_response`（`:385,426,564`）→ `ActionChunkRunner.execute`（`:449,585`；`runner.py:15`）→ `_dispatch_primitive`（`runner.py:45`）→ `adapter.validate_syntax`（`runner.py:74`）→ 写文件（`runner.py:80`）或 `subprocess`（`runner.py:100`；`tools/exec_tools.py:21`）→ 交付时 `record_task_session`（`:606`）→ `mine_successful_patterns`（`:617`）/`synthesize_skill`（`:619`）/`reload_skills`（`:620`）。
- **C. Web**：`launch_web_ui`（`web_server.py:558-561`）→ `POST /api/task/upload-and-run`（`:412`）→ 子线程 `run_sandbox_worker`（`:437`）→ `from server import main`（`:438`）→ 改写**全局** `sys.argv`（`:447`）→ `main()`（`:453`）→ 结果通过 `sync_broadcast`（`:55-59`）/WebSocket（`:540-549`）推送。**它是 CLI 的远程触发壳，不是独立架构。**

### 1.2 三条入口的“真实 / 宣称”关系

| 入口 | 真实能力 | README 隐含宣称 | 差距 |
|---|---|---|---|
| MCP stdio/SSE | 5 个原子工具（分析/推理/执行/切片/替换） | “autonomous coding agent kernel … built on MCP”（README:3,9） | Agent 编排不在 MCP 侧；MCP 客户端（Cline/Cursor）必须自己写循环 |
| CLI | create 单向跑通（只做语法检查）；diagnose 跑通但定位失效 | “production-grade”“reliable engineering guarantees”（README:3,9） | 无 eval、无 CI、无集成测试；diagnose 不能定位文件 |
| Web UI | FastAPI+WS+HTML 仪表盘可启动 | **完全未文档化**（README/手册均无 `--ui`） | 失败也广播成功；GPU/显存数据是默认值伪造 |

---

## 2. 端到端数据流（逐跳 + 断点）

### 2.1 先回答“从 MCP 请求到修改代码到验证”这条链是否存在

**不存在。** 实测 MCP 会话（探针 `probe_mcp_stdio.py`，使用 tester venv 在 HEAD 快照中启动）：

```
INITIALIZE_OK= True
SERVER_INFO= {"name": "Company Dev Toolkit", "version": "4.1.6"}
PROTOCOL= 2024-11-05
TOOLS_LIST_OK= True
TOOLS_COUNT= 5
TOOL= analyze_project_structure | required= ['project_path']
TOOL= infer_build_steps | required= ['fingerprint_json']
TOOL= execute_shell_command | required= ['command']
TOOL= get_code_slice | required= ['file_path']
TOOL= edit_file | required= ['file_path', 'old_string', 'new_string']
STDOUT_TOTAL_LINES= 2 NON_JSON_LINES= 0
```

- stdio 协议本身是通的（最近一次 commit 声称的“restore stdio stdout pipe”属实），stdout 只有 2 行 JSON-RPC，无污染。
- 但 MCP 只能做单次工具调用：`edit_file` 改完文件**不会**触发 `validate_syntax`、不会跑测试、不会记 telemetry、不会进 FSM。所谓“修改代码到验证”需要 MCP 客户端自己串。README 的 “Agent kernel over MCP” 与实际产品面不符。
- 另外 `edit_file` 的路径校验是空转的（见 5.9 与 6.1），任意路径可改；`execute_shell_command` 无命令白名单（`tools/exec_tools.py:21-28`，`shell=True`，600s 超时）。

### 2.2 CLI `--create`（绿地）真实链路

| # | 跳 | file:line | 实测/说明 |
|---|---|---|---|
| 1 | `main()` 解析参数，`--create` 自动打开 standalone | `server.py:127,150,160-161,191-214` | 目标目录不存在则 `os.makedirs`（`:210`） |
| 2 | 选择 adapter / runner / RSI 零件 | `server.py:229-237`；`adapters/__init__.py:21-36` | 空目录 `detect_adapter` 默认 Python |
| 3 | 状态初始化 `REQUIREMENT_ANALYSIS` | `server.py:216-222,243-255` | DB 可用则写 MySQL `task_states`；否则内存降级（`state_machine.py:65,96-102`） |
| 4 | 循环取状态 | `server.py:319-333` → `state_machine.py:157-191` | 实测 DB 可用（`db_available=True`） |
| 5 | Architect 生成文件清单 | `server.py:372-410`；LLM 调用 `:385`；JSON 解析 `:393-399` | 失败回退单文件（`:401-402`） |
| 6 | Developer 逐文件生成源码 | `server.py:415-441`；LLM `:426`；`clean_format_code` `:432` | 全部放进 `WRITE_FILE` primitives（`:434-441`） |
| 7 | ActionChunk 原子执行 | `server.py:444-449` → `kernel/runner.py:15-43` | 先沙箱前缀检查（`runner.py:56-64`，有前缀绕过漏洞），再 `validate_syntax`（`:74-78`），最后写盘（`:80-85`） |
| 8 | 成功 → 进入 `WEB_TESTING` | `server.py:451-455` | — |
| 9 | **“验证”= 只做静态语法检查** | `server.py:465-489`（`471` 条件为 create 且无 test_files） | **实测不会执行任何测试/入口程序**；条件恒真（test_files 从未被赋值），物理测试分支被短路 |
| 10 | 直接判定 `DELIVERY_COMPLETED` | `server.py:484-489` | 没有 build、没有 run、没有单测 |
| 11 | 归档 telemetry：`steps=[]` | `server.py:603-614`（`:187` 初始化，`:612` 传入） | 实测 `LATEST_SESSION steps= 0 verdict= SUCCESS` |
| 12 | RSI：挖掘空、合成空、reload 0 | `server.py:615-624` → `miner.py:52-114` | 实测 `RSI_SKILLS_GENERATED= 0`；且 `reload` 后立刻 `break`（`:625`），本进程不会再命中 |
| 13 | 打印任务报告，**无条件 `sys.exit(0)`** | `server.py:1037-1112` | 实测 `EXIT_CODE= 0` |

**绿地实测（stub LLM，仅验证控制流）**：`arch/e2e_create_stderr.log` — `LLM_CALLS=2`（architect + developer），`LLM_STATES=['requirement_analysis','code_construction']`，日志只有“静态门禁验证通过”，没有任何 `pytest` 记录；生成的 `main.py` 内容正确但**从未被执行**。

### 2.3 CLI `--project`（棕地）真实链路与断点

| # | 跳 | file:line | 断点/问题 |
|---|---|---|---|
| 1 | 初始状态直接 `WEB_TESTING` | `server.py:225-227` | 跳过需求/资源阶段（合理），但项目指纹从未采集 |
| 2 | 取测试命令 | `server.py:492` → `adapters/python_adapter.py:81-82` | 硬编码 `pytest -v --tb=short`；不探测目标 venv / pyproject / tox |
| 3 | 通过 shell 执行 | `server.py:493` → `tools/exec_tools.py:21-28` | 用服务进程环境的 PATH；实测系统 Python 下直接 `'pytest' is not recognized` |
| 4 | 失败写 `test_report.json` 并转 `SELF_HEALING` | `server.py:500-510` | 报告写进**用户项目根目录**（副作用污染） |
| 5 | 选择要修的文件 | `server.py:533-537` | **核心断点**：`context["source_files"]` 从未被赋值（`analyze_project_structure` 未调用），目录输入时 `specific_file=None` → 回退 `adapter.default_entry_file` = `main.py` |
| 6 | 读取源码（整文件） | `server.py:539-542` | 不是 AST 切片；`get_code_slice` 在此链路 0 调用 |
| 7 | Fixer prompt | `server.py:545-546` | 只喂 `error_message[:400]` + 整文件；无失败文件/行号 |
| 8 | RSI 快车道尝试 | `server.py:553-557` → `registry.py:44-64` | 注册表为空 → 必 miss（实测无命中日志） |
| 9 | LLM 生成整文件替换 | `server.py:564-570` | 无 diff、无 patch 校验、无回滚；旧内容被整文件覆盖 |
| 10 | Chunk 写盘（语法门禁） | `server.py:573-585` → `runner.py:69-85` | 只保证 AST 可解析，不保证逻辑/测试通过 |
| 11 | 回 `WEB_TESTING` 重测 | `server.py:587-595` | 失败原地 `continue`（`:596-598`），无失败记忆注入（`TaskReflexionBuffer` 未使用） |
| 12 | 5 轮上限后判失败 | `server.py:1010-1036`（`max_iterations=5`，`:262`） | 手册宣称“3 次熔断”（`USER_MANUAL.md:242`），实际是 5 轮上限；`fix_apply_loop_count` 熔断条件依赖 `FIX_APPLY`，而生产从不进入该状态（`:337-351`） |
| 13 | 报告 + `sys.exit(0)` | `server.py:1037-1112` | **失败也返回 0**；Web 侧据此广播成功（`web_server.py:455-456`） |

**棕地实测（stub LLM，目标项目只有 `app.py`/`test_app.py`）**：`arch/e2e_diagnose_stderr.log` —

```
EXIT_CODE= 0
LLM_STATES= ['self_healing', 'self_healing']
DIAG_FILES_AFTER= ['app.py', 'main.py', 'test_app.py', 'test_report.json']
APP_PY_UNCHANGED= True
MAIN_PY_CREATED= True
最终状态      : ⚠️ 失败/中断
```

即：引擎在“修复”一个它从未定位到的问题——新建 `main.py` 并往里写 Fixer 的整文件输出，原 `app.py` 完全没碰；任务失败但进程退出码 0。

### 2.4 断点 / 桩 / 未接线总表

| 类型 | 位置 | 影响 |
|---|---|---|
| **不可达代码** | `server.py:627-1008`（382 行通用 LLM 工具调用循环）| 两条入口的状态分支都以 `continue/break` 结束，实际永不落入；`tool_params`（`:694-715`）20 个工具名中 16 个在 MCP 上不存在，且漏了 `edit_file` |
| **未接线** | `can_transition_to`（`state_machine.py:253-293`）| 生产 0 调用，状态可任意跳转 |
| **未接线** | `record_healing_attempt`（`state_machine.py:224-251`）| 生产 0 调用；手册的“3 次熔断”不生效 |
| **未接线** | `DynamicToolDispatcher`（`tool_dispatcher.py:190-226`）| 从未被 import；其注册表里 16 个工具已不存在 |
| **未接线** | `AgentTrajectoryLogger`（`utils/trajectory_logger.py`）| 仅 `scripts/generate_training_data.py` 用；与 `TrajectoryMiner` 读的 `data/telemetry/*.json` 不是同一数据格式/目录 |
| **未接线** | `retrieve_memory`（`mcp_server/memory.py:148`）| 只在死代码 `server.py:849` 调用；`memory_records` 表从未被创建（全仓库只有 `task_states` 建表，`state_machine.py:86`） |
| **未接线** | `ActionType.READ_SLICE/RUN_COMMAND/VALIDATE_SYNTAX` | 仅 `runner.py` 实现 + 测试使用；生产只构造 `WRITE_FILE`（`server.py:436,578`） |
| **恒空数据** | `telemetry_steps`（`server.py:187`）| 从未 append；RSI/SFT/DPO 都拿不到数据 |
| **空目录** | `data/telemetry/` 仅 `.gitkeep`；`kernel/skills/` 仅 `.gitkeep` | 无历史轨迹、无已进化技能 |
| **空数据集** | `dataset_sft_team.json`、`dataset_dpo_team.json`（各 2 字节 `[]`）| “自动导出的 SFT/DPO”没有样本 |
| **外部依赖** | `USER_MANUAL.md:82` 的 `serve_adapters.py` 在仓库外 | 本地 7B 多 LoRA 运行时不可复现 |

---

## 3. 模块评级

> 口径：1-5 分；实现完成度、代码质量越高越好；耦合度 **5 = 松耦合/易替换，1 = 紧耦合**；测试覆盖按“该模块是否有针对性测试、是否覆盖主路径”评。

| 模块 | 完成度 | 质量 | 耦合度 | 测试 | 一句话理由 |
|---|---:|---:|---:|---:|---|
| `mcp_server/server.py`（1,134 行，占全部 Python 21%） | 2 | 1 | 1 | 0 | 两条单向流程可跑，但 382 行死代码、8 处重复 import/sys.path、2/4/6 空格混排、无任何集成测试 |
| `mcp_server/state_machine.py` | 3 | 3 | 2 | 2 | 持久化/TTL/内存降级真实；白名单与熔断生产不调用；每步 `_log` 噪音大；DB `port` 被忽略（`:67-78` vs `config/settings.py:21`） |
| `mcp_server/web_server.py` | 3 | 2 | 2 | 0 | Dashboard 真能起、WS 真能推；但失败=成功、假 GPU 指标、zip-slip、无鉴权、全局 `sys.argv` 竞态 |
| `mcp_server/llm_provider.py` | 4 | 3 | 2 | 0 | 三后端 + 状态→模型路由真实；`openai` 未列入依赖（`pyproject.toml:16-25`），云端后端开箱即挂 |
| `mcp_server/memory.py` | 1 | 2 | 1 | 0 | 仅 MySQL、表不存在、`print()` 到 stdout（在 stdio 模式下若被调用会污染协议）、只被死代码调用 |
| `mcp_server/tool_dispatcher.py` | 1 | 2 | 1 | 0 | 状态×角色工具白名单的“设计”存在，但从未装配；注册的 16 个工具全部不存在 |
| `kernel/chunk.py` | 4 | 4 | 5 | 2 | 纯 dataclass，契约清晰；`stop_barrier` 字段从未被读取 |
| `kernel/runner.py` | 3 | 2 | 3 | 2 | 四种原语真实、barrier 逻辑正确；沙箱前缀绕过（`:58`）、`RUN_COMMAND` 任意 `shell=True`、缩进混乱（`:51-135` 6/8 空格） |
| `kernel/evolution/*` | 3 | 2 | 3 | 2 | 三个零件真实可单测；数据入口空、技能是“整文件常量”、reload 在 break 前一步 |
| `adapters/*` | 4 | 3 | 3 | 3 | Python/PHP 真实；PHP 依赖 `php -l`，缺 PHP 时退化为花括号计数（`php_adapter.py:110-113`）；`get_code_slice` 签名违反基类契约 |
| `tools/*` | 4 | 3 | 3 | 2 | 指纹/切片/命令执行真实；`edit_file` 安全装饰器空转；`get_code_slice` 与 adapter 实现重复约 90 行 |
| `utils/telemetry.py` | 3 | 2 | 3 | 2 | 设备指纹与导出器真实；`steps` 恒空；目录默认相对 CWD（`:91`），换工作目录即写错位置 |
| `utils/trajectory_logger.py` | 2 | 2 | 4 | 1 | 记录器真实但主循环不用；与 miner 的数据契约不兼容；成功判定 `any(step_success)`（`:56-59`）过宽 |
| `utils/security.py` | 1 | 2 | 1 | 0 | 装饰器只找 `project_path` 而 `edit_file` 用 `file_path` → 完全不校验；`from server import BASE_DIR` 双重导入风险；禁用列表写的是不存在的 `mcp-server/` |
| `config/settings.py` | 3 | 3 | 4 | 0 | 配置项真实；`ENGINE_CONFIG`/`REFERENCES_DIR`/`TEMPLATES_DIR` 全未使用（`assets/` 不存在） |
| `scripts/*` | 1 | 1 | 2 | 0 | benchmark 需仓库外模型、不落盘结果；训练数据脚本的种子数据本身含语法错误（`:35,47,62`）且 PHP 种子写进 `.py` 跑 pytest，必然收集失败 |
| `tests/*` | 2 | 2 | 3 | — | 17/17 通过属实，但全是单元级；无 `server.main` 集成测试；anti-reward 测试测的是测试文件里自定义的函数 |

**总体：2.1 / 5。** 机制原型成立，产品完成度不足；作为“求职展示项目”，当前代码能证明“我理解这些机制”，不能证明“这些机制在真实任务上有效”。

---

## 4. “README 声明 vs 代码现实”逐条核对

> 判定：✅ 真实实现 / 🟡 部分实现 / 🟠 仅有名字（有代码但生产不可用或未接线）/ ❌ 不存在（文档写了代码里没有，或路径/事实错误）

| # | 声明（行号） | 代码现实（file:line） | 判定 |
|---|---|---|---|
| 1 | “production-grade … autonomous coding agent kernel and MCP toolchain service”（README:3） | 工具链真实（5 tools），Agent 循环只在 CLI；无 CI、无集成测试、无鉴权 | 🟡 部分实现 |
| 2 | 基于 MCP 的 Agent（README:9,42-43） | MCP 只有 5 个无状态工具（`server.py:75-104`）；`mcp.run()` 分支无编排（`:1114-1130`） | 🟡 部分实现（工具链真，Agent 不在 MCP 里） |
| 3 | 确定性 FSM 治理（README:9,19-22） | 9 个状态常量（`state_machine.py:31-40`）；生产实际只走 4 个（REQUIREMENT_ANALYSIS/CODE_CONSTRUCTION/WEB_TESTING/SELF_HEALING/DELIVERY）；`FIX_APPLY`/`RESOURCE_LOADING`/`REQUIREMENT_EXTRACTION` 从未进入 | 🟡 部分实现 |
| 4 | 显式状态转移白名单（README:20） | `can_transition_to` 存在（`state_machine.py:253-293`），生产 0 调用（静态探针 `prod=[]`） | 🟠 仅有名字 |
| 5 | TTL 缓存（README:21） | DB 可用时真实（`state_machine.py:171-190`，`CACHE_TTL=5`）；DB 不可用时退化为“永不淘汰”内存（`:160-168`） | 🟡 部分实现 |
| 6 | 自愈指数退避/熔断：3 次重试（README:21；手册:242） | `record_healing_attempt` 仅测试调用；`fix_apply_loop_count` 条件依赖不存在的 `FIX_APPLY` 路径（`server.py:337-351`）；真实上限是 `max_iterations=5`（`:262`） | 🟠 仅有名字 |
| 7 | 反奖励黑客：识别改测试/空实现（README:22） | 生产代码无任何 detector；唯一实现是测试文件里的局部函数（`tests/test_anti_reward_hacking.py:9-28`）；`grep reward` 仅命中测试 | 🟠 仅有名字 |
| 8 | 多语言 AST 适配器，自动探测（README:12-13） | Python/PHP 两个适配器 + 注册表真实（`adapters/__init__.py:9-36`），探测逻辑真实 | ✅ 真实实现（语言数=2） |
| 9 | AST 精准切片 + Token 降噪（README:25） | 真实：`tools/analysis_tools.py:225-327`、`adapters/python_adapter.py:84-136`；但棕地自愈链路不使用切片（整文件读，`server.py:540-542`） | 🟡 部分实现（工具真实，未接入核心链路） |
| 10 | “Benchmarked Token Reduction”（README:26；测试描述:90） | 只有 `tests/test_code_slicer.py:54-78` 对合成 400+ 行文件断言 ≥85%；无 benchmark 脚本、无真实项目数据、无前后对比 | 🟡 部分实现（有合成断言，无 benchmark 证据） |
| 11 | ActionChunk + barrier“连续/非阻塞执行”（README:16-17） | chunk/runner/barrier 真实（`kernel/chunk.py`、`runner.py:15-43`）；执行是同步 for 循环，不是 non-blocking；生产只用 `WRITE_FILE` | 🟡 部分实现 |
| 12 | RSI 0-Token fast-path（README:29） | 代码真实（`registry.py:44-64`），但注册表恒空（技能目录只有 `.gitkeep`）→ 生产永不命中；技能语义是“整文件常量覆盖”（`synthesizer.py:40-47`） | 🟠 仅有名字（生产不可用） |
| 13 | 在线轨迹挖掘 + 技能合成（README:30） | 零件真实可单测；`mine` 读 `data/telemetry/*.json` 的 `steps`，而主循环写入的 `steps` 恒空（`server.py:187,612`）；`reload` 后立刻 `break`（`:620-625`） | 🟡 部分实现（离线零件，未接通） |
| 14 | Telemetry：全生命周期、逐 step 延迟、状态迁移、任务判定（README:33） | 设备指纹/会话/判定字段真实（`utils/telemetry.py:63-128`）；`steps=[]` → 无逐 step 延迟、无状态迁移记录 | 🟡 部分实现 |
| 15 | 自动导出 SFT/DPO（README:34） | 导出器真实且有单测（`utils/telemetry.py:164-211`）；生产只归档不导出（导出仅在 Web 按钮/脚本）；仓库数据集 2 字节 `[]` | 🟡 部分实现 |
| 16 | “16 automated tests / 100% pass”（README:52,84） | 实测 **17 passed**（`verify/pytest.log`，6.76s，exit 0）；100% 通过属实，数量错；测试均为浅层单元测试 | 🟡 部分实现（数字错，结论半真） |
| 17 | Project Structure：`mcp-server/`、`state_machine/`、`telemetry/`、`kernel/evolution.py`（README:42-52） | `Test-Path`：全部 False；真实是 `mcp_server/`、`mcp_server/state_machine.py`、`utils/telemetry.py`、`kernel/evolution/`（包） | ❌ 不存在（结构图错误） |
| 18 | Quick Start `pip install -r requirements.txt` + `python mcp_server/server.py`（README:70,80） | `requirements.txt` = `-e .[dev]`；tester `pip install -e ".[dev]"` exit 0（221.7s）；stdio 实测 initialize/tools/list 成功 | ✅ 真实实现 |
| 19 | HTTP/SSE 模式（手册:170-176） | `--http` 真实（`server.py:1115-1126`），但绑定 `127.0.0.1:8001`，手册写 `0.0.0.0:8000` | 🟡 部分实现（功能真，文档错） |
| 20 | 手册所有命令 `python mcp-server/server.py …`（手册:107,113,128,134,167,173） | 目录不存在（`mcp-server` vs `mcp_server`），照抄必 `can't open file` | ❌ 不存在（路径错误） |
| 21 | 本地 7B 多 LoRA 运行时（手册:77-85,82） | 仓库内只有客户端路由（`llm_provider.py:84-160`）；`serve_adapters.py` 在仓库外，无权重/训练/服务代码 | ❌ 不存在（不可复现） |
| 22 | 云端 DeepSeek/OpenAI 后端（手册:87-94） | 代码真实（`llm_provider.py:22-81`），但 `openai` 不在依赖中；tester 安装日志无 openai → 开箱即 `ImportError`（`:30,61`） | 🟡 部分实现（缺依赖） |
| 23 | Web 可视化控制台（代码存在，README/手册未提 `--ui`） | `server.py:146-157` + `web_server.py` 真实；但失败广播成功（`:455-456`）、GPU 指标 fallback 伪造（`:508-511`）、zip 解压无路径校验（`:430-433`）、无鉴权 | 🟡 部分实现（未文档化 + 诚实性问题） |
| 24 | Docker/服务化（Dockerfile, docker-compose） | Dockerfile 真实、compose 带 MySQL 健康检查；CMD 是 `pytest -v`（Dockerfile:33；compose:22），不是服务；无 `.github/`、无 CI | 🟡 部分实现 |
| 25 | `docs/` 手册（用户背景称 docs 疑似空） | 只有 `docs/USER_MANUAL.md`（8,463 B），内容与代码多处不一致（见 #19/#20/#21 与 3 次熔断） | 🟡 部分实现（有手册，准确性差） |
| 26 | `references/` 规则库（README 未提，但目录存在） | 4 个 md + `diagnostic_rules.json`；全仓库无任何代码读取（`grep` 仅 `config/settings.py:42` 定义常量），是纯静态资产 | 🟠 仅有名字（未被加载） |

**README 可信度总结**：能跑的命令（安装、stdio、CLI create）基本属实；“能力性/量化性”形容词（production-grade、benchmarked、0-token、100%）多数夸大或缺少证据；“结构/路径/计数”类事实错误密集，面试官 5 分钟内即可发现。

---

## 5. Top 10 缺陷与技术债（按影响排序）

> 影响：对“项目能否被演示/被相信/被维护”的破坏程度；修复成本：1 人日 ≈ 6 小时，估算为熟悉该代码的工程师。

### 5.1 MCP 入口没有 Agent 编排（P0）
- **证据**：MCP 侧 5 个工具（`mcp_server/server.py:75-104`）全部无状态；`mcp.run()` 分支仅启动服务（`:1114-1130`）；`TaskStateMachine` / `ActionChunkRunner` 只在 `main()` 的 standalone 分支创建（`:168-237`）；实测 `tools/list`=5。
- **影响**：简历/README 的核心卖点“基于 MCP 的自主编码 Agent”无法通过 MCP 演示；用 Cline/Cursor 接入只能得到 5 个原子工具（分析/推理/命令/切片/替换），没有“启动任务并自愈”的入口。`tool_dispatcher` 的状态/角色工具白名单（`tool_dispatcher.py:22-184`）也随之失效。
- **修复**：把 `main()` 的循环抽成 `run_task(task, project_path, mode)`（约 600 行中抽 300 行），注册 `orchestrate_task`/`get_task_status` 两个 MCP tool；`async` 化或线程池 + 任务 id。成本：**3-5 人日**，收益最高。

### 5.2 棕地自愈无法定位失败文件（P0）
- **证据**：`server.py:533-537` 目标文件 = `specific_file`（仅单文件输入才有，`:200-206`）或 `source_files[0]`（从未赋值）或 `main.py`；测试输出只作为 400 字字符串进 prompt（`:546`）；`get_code_slice` 在自愈链路 0 调用；实测 `app.py` 未改、新建 `main.py`（`arch/e2e_diagnose_stderr.log`）。
- **影响**：`--project` 模式对真实项目的成功率接近 0（除非项目恰好有 `main.py` 且整文件重写可接受）；手册宣称的“AST 切片精准自愈”（`USER_MANUAL.md:138`）不成立。
- **修复**：解析 pytest/phpunit 输出中的 `File "x.py", line N` 和 `FAILED ...`；用 `analyze_project_structure` 填 `source_files`；用 `adapter.get_code_slice` 取窗口；把“整文件覆盖”改为 `edit_file` 的定点替换或 unified diff；测试命令改 `sys.executable -m pytest` 并探测目标 venv。成本：**3-5 人日**。

### 5.3 Telemetry 恒空 → RSI 与数据飞轮空转（P0）
- **证据**：`telemetry_steps = []`（`server.py:187`）→ `record_task_session(steps=telemetry_steps)`（`:606-614`）→ `miner` 只认 `role=="fixer" and passed`（`miner.py:71-91`）→ 空；`data/telemetry/` 仅 `.gitkeep`；`dataset_*_team.json` 2 字节 `[]`；实测 create 会话 `steps=0`。
- **影响**：README 的两个 headline（RSI 自我进化、SFT/DPO 数据飞轮）都没有燃料；所有“0-token 命中率/训练样本数/DPO 对数”都无法展示。
- **修复**：在 4 个状态分支里记录 `{role, state, system_prompt, user_prompt, response, passed, error_input, source_slice, step_idx, token/latency}`；统一 `AgentTrajectoryLogger` 与 `TelemetryCollector` 的数据格式；成功/失败都归档（DPO 需要负样本）。成本：**1-2 人日**接线 + 1 人日统一契约。

### 5.4 绿地模式只做语法检查，失败也报成功（P0）
- **证据**：`server.py:471-489` 在 create 且无 `test_files` 时只跑 `adapter.validate_syntax`，然后 `DELIVERY_COMPLETED`；`test_files` 全仓库无赋值点；`sys.exit(0)`（`:1112`）无条件；实测生成 `main.py` 未执行、报告“✅ 成功”。
- **影响**：“从 0 到 1 自动构建”实际交付的是“能通过 AST 的文本”，不是可运行程序；演示时极易翻车（比如生成的代码 import 不存在、运行时异常）。
- **修复**：生成至少一个 smoke test 或 `python -c "import <entry>"`；跑 `adapter.get_test_command`；按真实退出码设置进程退出码；报告里区分“语法通过/运行通过/测试通过”。成本：**2-3 人日**（含生成测试）。

### 5.5 Web 控制台把任何 `SystemExit` 当成功 + 伪造指标（P1）
- **证据**：`web_server.py:455-456` `except SystemExit: sync_broadcast("TASK_COMPLETED", {"status": "success"})`；`main()` 无论成功失败都 `sys.exit(0)`（`server.py:1112`）；`/api/system/health` 用默认值伪造 GPU/显存/LoRA 数（`:508-511`）；`/api/task/stop` 只广播不停止（`:552-555`）。
- **影响**：现场演示会“失败也显示成功、可下载半成品”；伪造硬件数据一旦被追问就是诚信问题。
- **修复**：`main()` 返回结构化 `TaskResult`（成功/失败/中断），worker 按结果广播；health 接口不返回假数据；stop 用 `threading.Event` 真正中断。成本：**1-2 人日**。

### 5.6 缺少可复现的 eval/benchmark（P1，对求职展示是 P0）
- **证据**：唯一的压测 `scripts/benchmark_complex_tasks.py` 只有 3 个手写 case（`:23-124`），依赖仓库外 `127.0.0.1:8000` 的 `mas-fixer-specialist`（`:159-165`），只 `print` 通过率（`:285-296`），不落盘、无基线、无重复实验；README 的 “Benchmarked”（`:26`）无任何数字。
- **影响**：“小模型≈90% 大模型”无法被验证；面试官问“你的 90% 怎么量的”时无答案。
- **修复**：见第 6.3 节的最小实验设计。成本：**3-5 人日**（脚本 + 20-30 任务 + 结果 JSON + README 表格）。

### 5.7 FSM 治理/熔断是装饰（P1）
- **证据**：`can_transition_to` 生产 0 调用（静态探针 `prod=[]`，仅 `tests/test_state_machine.py`）；`update_task_state` 不校验合法性（`state_machine.py:193-199`）；`record_healing_attempt` 生产 0 调用（`:224-251`）；`fix_apply_loop_count` 依赖从不出现的 `FIX_APPLY`（`server.py:337-351`）；死代码里的“连续 2 次重复工具→强制跳转”也永不执行（`:959-1008`）。
- **影响**：任何状态都能被写成任何状态；“7 阶治理”在架构图上存在、运行时不存在；熔断只剩 `max_iterations=5` 这一层。
- **修复**：在 `update_task_state` 里 `assert can_transition_to`（或返回 False + 日志）；把重试计数写入 context 并在每次 SELF_HEALING 前后递增，达到 3 次进 `HUMAN_INTERRUPT`；补一个“非法转移被拒”的集成测试。成本：**1 人日**。

### 5.8 反奖励黑客只存在于测试文件（P1）
- **证据**：`tests/test_anti_reward_hacking.py:9-28` 定义 `is_test_assertion_tampering`，只在同文件 `:31-51` 测试；生产代码无调用；`grep -i reward` 只命中该测试文件；Fixer 写盘路径没有任何“目标是否为测试文件”的检查（`server.py:573-585`、`runner.py:69-85`）。
- **影响**：README 的“Anti-Reward Hacking Detection”是空头支票；更糟的是 Fixer 可以整文件覆盖测试文件（若 `specific_file` 是测试文件或 LLM 指定），从而“作弊通过”。
- **修复**：把 detector 下沉到 runner 的 WRITE_FILE 分支（对 `.py` 的测试文件做 AST 断言恒真/删除检测 + diff 检查），并记录拦截事件；在 prompt/回复里明确禁止修改测试。成本：**1 人日**。

### 5.9 安全边界失效（P1/P2，取决于是否联网暴露）
- **证据**：① 沙箱前缀比较 `str(target).startswith(str(sandbox))`（`runner.py:58`），实测 `../proj_evil/x` 可写出沙箱（`arch/security_probe/workspace/proj_evil/escaped.py`）；② `validate_path` 只找 `project_path`（`utils/security.py:12`），而 `edit_file` 参数是 `file_path`（`tools/edit_tools.py:6`），实测可写快照的 `references/`（受保护目录）；③ zip 解压 `extractall` 无成员校验（`web_server.py:430-433`，zip-slip）；④ `execute_shell_command` 任意命令 + `shell=True`（`tools/exec_tools.py:21-28`），SSE 绑定 localhost 但无鉴权（`server.py:1125-1126`），Web UI 无鉴权（`web_server.py:558-561`）。
- **影响**：本地 demo 风险中等；一旦把 MCP/SSE/UI 暴露到局域网就是 RCE/路径穿越。
- **修复**：`Path.is_relative_to()`（3.9+）+ 解析符号链接；`edit_file` 改为显式 `project_path/file_path` 双参并校验；zip 成员 `..`/绝对路径拒绝；命令白名单或至少 cwd 限定在 workspace；UI 加 token。成本：**1-2 人日**。

### 5.10 死代码 380 行 + 陈旧调度器 + 文档/结构漂移（P2）
- **证据**：`server.py:627-1008` 不可达；`tool_params` 20 个工具名中 16 个不存在（`:694-715`）；`all_tools` 定义未用（`:295-301`）；`read_shared_file` 未用（`:108-121`）；`ENGINE_CONFIG`/`TEMPLATES_DIR`/`REFERENCES_DIR` 未用（`config/settings.py:32-43`）；`tool_dispatcher.py` 整文件未 import；README 结构图 4 处错（`:42,47,48,51`）、手册 6 处命令路径错、测试数 16/17/10 三个版本、SSE 端口 8000/8001 不一致、`--ui` 未文档化。
- **影响**：新读者（面试官）会先被误导，再发现落差；维护者容易在死代码上浪费时间；`tool_params` 的失配还会在有人重接通用循环时直接报错。
- **修复**：删除死代码或重接；统一目录名（`mcp_server`）；用脚本生成结构图；把命令逐条跑通后再写文档；README 只保留能验证的断言。成本：**1-2 人日**。

---

## 6. 与核心论题的关系：“以最小体量模型达到大体量模型约 90% 代码工程能力”

> 先说事实：仓库内没有任何地方定义或量化“90%”。README 只有形容词（production-grade / benchmarked），也没有任何 baseline、数据集、评测脚本或结果文件的引用。因此这道题目前只能回答“机制上哪些可能支撑、还缺什么证据”。

### 6.1 现有机制中真正支撑论题的“杠杆”

| 机制 | 为什么可能支撑小模型 | 现状 |
|---|---|---|
| **验证器在环（test→fix→retest）** | 小模型不需要一次写对，只需在失败信号下迭代；这是“小模型+验证器≈大模型单发”的核心 | 框架存在（`server.py:465-598`），但棕地定位断（5.2） |
| **语法/AST 门禁** | 用确定性检查替代模型判断，降低幻觉代码落盘 | 真实（`runner.py:74-85`、`python_adapter.py:13-40`） |
| **AST 切片降上下文** | 小模型上下文窗口小，切片直接降低 token 与干扰 | 真实（`tools/analysis_tools.py:225-327`），但核心链路不用（5.2） |
| **角色专用小模型路由** | 每个状态用专门 LoRA（architect/developer/tester/fixer/auditor），用“专才”抵“通才” | 路由真实（`llm_provider.py:87-96`）；服务在仓库外，不可复现 |
| **技能缓存（RSI fast-path）** | 把重复错误→修复固化为 0-token 查表，摊薄推理成本 | 零件真实（`registry.py`），数据入口空（5.3）、语义错（整文件常量） |
| **SFT/DPO 数据飞轮** | 用自己产生的验证通过轨迹继续训练小模型，形成数据壁垒 | 导出器真实（`utils/telemetry.py:164-211`），但数据恒空、数据集 2 字节 |

### 6.2 缺什么证据（按“面试官会怎么问”排序）

1. **指标定义缺失**：“90%”是 pass@1？任务完成率？token 节省？修复成功率？在哪个人工/公开基准上？README 无定义。
2. **没有 baseline**：没有“大模型单发 vs 小模型+本引擎”的对照实验；`scripts/benchmark_complex_tasks.py` 只跑小模型自身，且不保存结果。
3. **没有公开基准**：未接 HumanEval/MBPP/SWE-bench Lite 等任何标准集；3 个手写 case（区间合并/折扣/LRU）不足以证明工程能力。
4. **没有重复与显著性**：无 seeds、无重复次数、无置信区间；LLM 采样方差会让单次结果不可信。
5. **没有成本口径**：telemetry `steps=[]`，所以没有 token/任务、LLM 调用次数、延迟、GPU 时长；`benchmark_complex_tasks.py:222` 只记录单步延迟，不落盘。
6. **没有 ablate**：无法回答“切片有没有用”“RSI 有没有用”“验证器有没有用”；没有 on/off 对照。
7. **没有可复现资产**：本地模型服务/权重/LoRA 训练代码不在仓库；数据集 2 字节；无 CI；环境是 Python 3.14 + 外部模型服务，别人 clone 后跑不出同样数字。
8. **没有真实任务分布**：3 个算法题 ≠ 代码工程（多文件、依赖、构建、回归）；而棕地链路当前连失败文件都定位不到（5.2），更不可能在 SWE 类任务上产出可信数字。

### 6.3 最小可证明实验（1-2 周，能写进 README/简历的具体数字）

**目标**：用一组可复现实验回答“在 X 类任务上，小模型+MAS-Engine 的 pass@1 / token 成本 / 修复轮次，相对大模型单发和相对小模型单发的增益是多少”。

1. **修数据入口**（1-2 天）：每次 LLM/工具/测试调用 append step（role、state、prompt、response、passed、tokens、latency、error_input、source_slice）；落 `data/telemetry/*.json`；复用 `export_sft_and_dpo` 产出 SFT/DPO（含负样本）。
2. **修棕地定位 + 测试命令**（2-3 天）：解析失败文件/行号；`get_code_slice` 取上下文；`sys.executable -m pytest`；目标项目 venv 探测；每次修复产生 diff 而非整文件覆盖。
3. **建 20-30 个任务集**（2 天）：从 HumanEval/MBPP 选 15-20 个 + 5-10 个自造多文件小项目（含失败测试）；每个任务固定初始 commit、固定测试命令、固定评分脚本。
4. **跑 3 组对照**（1-2 天机时）：A = 大模型单发；B = 小模型单发；C = 小模型 + MAS-Engine（切片/验证器/重试）；每组 ≥3 seeds，记录 pass@1、平均尝试次数、token/任务、P50 延迟、成本。
5. **落盘与展示**（1 天）：`benchmarks/results.json` + `benchmarks/run.py` + README 表格 + 失败案例分析；把“90%”改写成实测数字（哪怕只有 60-70%，只要可复现，可信度远高于无证据的 90%）。
6. **可选 ablations**：C 去掉切片、去掉 RSI、去掉语法门禁各跑一组，回答“哪个机制在起作用”。

**验收标准（写进 README 的硬指标）**：脚本一条命令可复跑；结果 JSON 进仓库；每个数字有 seeds、样本数、日期、模型版本；失败案例公开。做到这四点，“小模型≈90%”就从口号变成可讨论的工程结论。

---

## 附录 A：证据与复现

### A.1 本报告使用的探针（全部在 `git archive HEAD` 快照中运行，未改仓库）

| 探针 | 作用 | 关键输出 |
|---|---|---|
| `arch/probes/probe_static.py` | AST 解析全部 42 个 py 文件、统计测试函数、扫描“机制是否被调用” | `PY_FILES=42 SYNTAX_OK=42`；`COLLECTED_TEST_FUNCS=17`；`can_transition_to prod=[]`；`record_healing_attempt prod=[]`；`DynamicToolDispatcher total=0`；`validate_path` 仅装饰器；生产 `ActionType` 只有 `WRITE_FILE`（`server.py:436,578`） |
| `arch/probes/probe_import.py` | 导入 `mcp_server.server`，列 MCP 工具、验证 `@mcp.tool()` 返回值可调用、DB 状态 | `TOOL_COUNT=5`；5 个函数均为 `builtins.function`（`tool_map` 直接调用可行）；`db_available=True`；内存/DB 状态可读写 |
| `arch/probes/probe_e2e.py` | 用 stub LLM 跑真实 `main()` 的 create / diagnose 两条流程 | create：`EXIT_CODE=0`，2 次 LLM（architect+developer），无 pytest，`steps=0`，`skills=0`；diagnose：`EXIT_CODE=0`，`app.py` 未改、新建 `main.py`、最终“⚠️ 失败/中断” |
| `arch/probes/probe_security.py` | 沙箱前缀绕过 / `edit_file` 保护目录 / 绝对路径对照 | `PREFIX_BYPASS status=COMPLETED`、文件写到 `proj_evil/`；绝对外部路径被拦截（对照有效）；`edit_file` 成功改写受保护的 `references/common/best_practices.md` |
| `arch/probes/probe_mcp_stdio.py` | 真实 stdio MCP 握手（tester venv） | `INITIALIZE_OK=True`，`TOOLS_COUNT=5`，stdout 仅 2 行 JSON、非 JSON 行 0 |

复现命令（在仓库根）：

```powershell
# 快照（只读导出 HEAD 的 tracked 文件）
git archive --format=tar HEAD -o workspaces\review-2026-11-08\arch\repo.tar
tar -xf workspaces\review-2026-11-08\arch\repo.tar -C workspaces\review-2026-11-08\arch\probe
# 探针（cwd = arch\probe）
python -B ..\probes\probe_static.py .
python -B ..\probes\probe_import.py
python -B ..\probes\probe_e2e.py
python -B ..\probes\probe_security.py
python -B ..\probes\probe_mcp_stdio.py
```

### A.2 交叉证据（tester，真实命令）

| 证据 | 结果 | 文件 |
|---|---|---|
| `pip install -e ".[dev]"` | exit 0，221.7s；fastmcp 4.1.6、fastapi 0.162.2、pytest 9.2.0；**无 openai** | `workspaces/review-2026-11-08/verify/install.log` |
| `python -m pytest -q` | **17 passed**, 2 warnings, 6.76s, exit 0 | `workspaces/review-2026-11-08/verify/pytest.log` |
| `ruff check .` | All checks passed，exit 0 | `workspaces/review-2026-11-08/verify/ruff.log` |
| 全模块导入冒烟 | 30/30 PASS | `workspaces/review-2026-11-08/verify/import_smoke.log` |

> 注：`ruff` 全过不代表风格好——ruff 配置忽略 `E501/E402`，`kernel/runner.py:51-135` 的 6/8 空格缩进仍能通过检查（`pyproject.toml:45-57`）。

### A.3 文档与事实核验命令

```text
Test-Path state_machine  -> False
Test-Path telemetry      -> False
Test-Path mcp-server     -> False
Test-Path .github        -> False
docs/ 下仅 USER_MANUAL.md (8463 B)
dataset_sft_team.json    -> 5B 5D ("[]")
dataset_dpo_team.json    -> 5B 5D ("[]")
mcp_server/server.py     -> 57,819 bytes / 1,134 行（提示中的“120KB/1002 行”不准确）
Python 文件               -> 42 个 / 5,431 行（mcp_server 2,635 行，占 48%）
git log -1               -> 592f2d5 2026-09-19 15:46:42 +0800
git ls-files | wc        -> 61 个 tracked 文件
```

---

## 附录 B：只读与仓库状态

- `git rev-parse HEAD main origin/main` 三者均为 `592f2d5b51e690dcafc3e10be342bf181952ee31`；`git rev-list --left-right --count main...HEAD` = `0 0`；`git diff main...HEAD` 为空。
- `git status --porcelain` 为空（tracked 文件零改动）。仓库中新增的 `logs/`、`.pytest_cache/` 是 tester 的验证运行产生的 gitignored 运行时目录；`workspaces/` 下全部是体检 scratch（`.gitignore` 第 4 节忽略）。
- 探针调用了真实 `TaskStateMachine`，因此会向本地 MySQL `agent_db.task_states` 写入 `probe_task` / `standalone_*` 测试行（该设计本身如此）；未触碰仓库文件。若需彻底干净，可在验收后清理这些测试行。
- 全部新增文件清单：`arch/REPORT.md`、`arch/probes/*.py`、`arch/e2e_create_stderr.log`、`arch/e2e_diagnose_stderr.log`、`arch/e2e/`、`arch/security_probe/`、`arch/probe/`（HEAD 快照）。

---

## 附录 C：对“已知事实/任务简报”的复核结果

| 简报中的说法 | 复核结论 | 证据 |
|---|---|---|
| 顶层没有 `state_machine/`、`telemetry/`，README 声称有 | ✅ 属实；README 结构图还写了不存在的 `mcp-server/` 和 `kernel/evolution.py` | `Test-Path`；`README.md:42,47,48,51` |
| 实际状态机在 `mcp_server/state_machine.py`，telemetry 在 `utils/telemetry.py` | ✅ 属实 | 文件存在 |
| `docs/` 只有 `USER_MANUAL.md` | ✅ 属实（8,463 B） | `Get-ChildItem docs` |
| 两个 dataset 文件仅 2 字节 | ✅ 属实，内容 `[]` | `Format-Hex` |
| 没有 `.github/CI` | ✅ 属实 | `Test-Path .github = False` |
| README 声称 16 个测试、100% 通过、有 token benchmark | 🟡 半真：实数 **17**（100% 通过属实，`verify/pytest.log`）；token 只有合成单测断言，无 benchmark 数据 | `probe_static`；`verify/pytest.log`；`README.md:26,52,84,90` |
| `mcp_server/server.py` 是 120KB 核心 | ❌ 不准确：实测 57,819 B / 1,134 行（仍占全部 Python 的 21%） | `Get-Item`；Python `splitlines()` |
| 作者“数月未维护” | 🟡 不准确：最后提交 2026-09-19，距审计约 7 周；最后 5 个提交集中在同一天且全是 `fix` | `git log -5` |
| 分支与 main/origin/main 同一提交 `592f2d5` | ✅ 属实，0 ahead / 0 behind | `git rev-parse`；`git rev-list --left-right --count` |

---

## 结语（给 Lead 的一句话）

**这份代码目前最诚实的定位是：一个可运行的“小模型编码 Agent 机制原型 + MCP 工具集”，而不是“production-grade 的自主编码内核”。** 它最值得保留/展示的是：ActionChunk+语法门禁、adapter 抽象、AST 切片、设备指纹/数据导出这几块真实零件；最需要补齐的是：一条真正打通的棕地修复链、一份可复现的 eval、以及一套与代码一致的文档。把 5.2 + 5.3 + 5.6 做掉，项目就能从“看起来像”变成“拿得出数字”。
