# MAS-Engine 可运行性与 README 声明核验 —— 证据报告

- 角色：tester（可运行性与声明核验）
- 共享任务：task-3
- 仓库：`D:\Python\Agent\company-ai-toolkit\.agents\worktrees\dsh-d105fa3d-5e97`
- HEAD：`592f2d5b51e690dcafc3e10be342bf181952ee31`（与 `origin/main`、`main` 同一提交）
- 远端：`https://github.com/Neptune-23/MAS-Engine.git`
- 核验日期：2026-11-08（Asia/Shanghai），15:24–15:37（含 task-5 追加验证 `--ui`/`--http`）
- 唯一写入目录：`workspaces/review-2026-11-08/verify/`（venv、日志、脚本），仓库内未做任何源码改动（`git status --short` 前后均为空）

> 结论口径：只有实际执行并拿到输出的项才标 PASS；未执行项一律 UNVERIFIED，绝不写成 PASS。

---

## 0. 结论摘要

| # | 检查项 | 结论 | 一句话证据 |
|---|--------|------|-----------|
| 1 | venv + `pip install -e ".[dev]"`（Python 3.14.7） | **PASS** | exit 0，耗时 221.7s，77 个包全部安装成功（含 cp314 wheel） |
| 2 | `ruff check .` | **PASS** | exit 0，`All checks passed!`，0 条诊断（0.88s） |
| 3 | `pytest -q` | **PASS** | `17 passed, 2 warnings in 6.76s`，exit 0；0 failed / 0 skipped |
| 4 | 全模块导入冒烟 | **PASS** | 30/30 模块导入成功（4.3s） |
| 5 | MCP stdio 启动 + `initialize`/`initialized`/`tools/list` | **PASS** | 握手成功，返回 **5 个工具**，进程已清理，无残留 |
| 6 | README「16 automated tests」 | **FAIL（文档不符）** | 实际收集/通过 **17** 个测试（9 个测试文件） |
| 7 | README「100% pass rates」 | **PASS** | 本机 Python 3.14.7：17/17 通过；无 DB 环境复跑仍 17/17 |
| 8 | token reduction benchmark 可复现性 | **FAIL** | 只有合成数据的行数指标（99.6%，非真实 tokenizer）；`scripts/benchmark_complex_tasks.py` 运行 exit 1 |
| 9 | RSI 0-token fast-path | **PASS** | 对应单测通过；独立探针命中耗时 **0.048 ms**，无 LLM/网络调用 |
| 10 | `dataset_sft_team.json` / `dataset_dpo_team.json` 是否为空 | **是（确认为空）** | 两个文件均 2 字节，内容 `[]`（git HEAD 中同样为 `[]`） |
| 11 | `pip show mas-engine` + `mas-engine --help` | **PASS** | 0.2.0，editable 指向本仓库；`--help` exit 0 |
| 12 | 本地与 GitHub（origin/main）同步 | **PASS** | `origin/main..HEAD` 为空，`main...HEAD` diff 为空，status 干净 |
| 13 | Docker build | **UNVERIFIED** | 本机无 `docker` 命令（未安装），无法构建 |
| 14 | `--ui` 可视化工作台真实启动 | **PASS** | http://127.0.0.1:5173 HTTP 200，title=`MAS-Engine 可视化自愈工作台`，启动 4.17s，`/api/telemetry/stats` 200；进程已清理（见第 12 节） |
| 15 | `--http` MCP SSE 模式真实启动 | **PASS** | 127.0.0.1:8001 监听 4.68s；`GET /sse` 200 `text/event-stream`；POST `/messages/` 202 + initialize 回传 serverInfo（见第 12 节） |

---

## 1. 环境准备与依赖安装

### 1.1 系统 Python

```powershell
C:\Python314\python.exe -VV
```

```
Python 3.14.7 (tags/v3.14.7:823f032, Aug  5 2026, 10:51:32) [MSC v.1944 64 bit (AMD64)]
```

仓库内无预置 venv（`git ls-files` 无 venv/requirements 锁文件，`requirements.txt` 仅一行 `-e .[dev]`，11 字节）。

### 1.2 创建 scratch venv（约 15:25:05，耗时 9s）

```powershell
C:\Python314\python.exe -m venv workspaces\review-2026-11-08\verify\venv
```

```
venv exit=0 elapsed=9s
venv python: Python 3.14.7 (...)
```

### 1.3 `pip install -e ".[dev]"`（仓库根执行，15:25:15 → 15:28:57）

```powershell
workspaces\review-2026-11-08\verify\venv\Scripts\python.exe -m pip install --disable-pip-version-check -e ".[dev]"
```

关键结果（完整日志 `verify/install.log`）：

```
Successfully built mas-engine
Successfully installed ... fastmcp-4.1.6 fastmcp-slim-4.1.6 mcp-2.3.0 mcp-types-2.3.0
  pytest-9.2.0 pytest-asyncio-1.4.1.post1 ruff-0.17.4 mypy-2.4.1 mas-engine-0.2.0 ...
[EXITCODE] 0
[ELAPSED_SECONDS] 221.7
```

- **结论：PASS**。Python 3.14.7 下依赖解析/安装成功；pydantic-core、cryptography、pywin32、rpds-py、ruff、mypy 等均有 cp314 wheel，未出现编译失败。
- 网络可达 PyPI（日志中 wheel 下载约 2–6 MB/s），无代理错误。
- **版本事实（重要）**：`fastmcp>=2.0.0,<5.0.0` 实际解析为 **fastmcp 4.1.6**（并非作者当年可能使用的 2.x/3.x），mcp 2.3.0、pytest 9.2.0、ruff 0.17.4、mypy 2.4.1。
- **副作用**：editable 安装在仓库根生成 `mas_engine.egg-info/`（含 PKG-INFO 6003B、SOURCES.txt、entry_points.txt 等），已在核验后删除（见第 9 节）。

---

## 2. Ruff 静态检查（15:29:16）

```powershell
workspaces\review-2026-11-08\verify\venv\Scripts\python.exe -m ruff check .
```

```
All checks passed!
[EXITCODE] 0
[ELAPSED_SECONDS] 0.88
```

补充统计（避免缓存干扰）：

```powershell
...\python.exe -m ruff check . --statistics --no-cache
# 输出为空（0 条诊断），exit=0
```

- **结论：PASS**。按 pyproject 的 `select = [E, W, F, I, B]` 规则集，全仓库 0 告警。ruff 版本 0.17.4 比作者要求的 `>=0.4.0` 新很多，规则仍全部通过。

---

## 3. pytest 测试套件（15:29:29）

### 3.1 全量运行

```powershell
workspaces\review-2026-11-08\verify\venv\Scripts\python.exe -m pytest -q
```

关键输出（完整日志 `verify/pytest.log`）：

```
.................                                                        [100%]
============================== warnings summary ===============================
tests/test_smoke.py::test_mcp_server_import_and_prerequisites
  ...fastapi... DeprecationWarning: on_event is deprecated, use lifespan event handlers instead.
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
17 passed, 2 warnings in 6.76s

[EXITCODE] 0
[WALL_ELAPSED_SECONDS] 8.32
```

- **结论：PASS**。**17 passed / 0 failed / 0 skipped / 0 error**，pytest 自报 6.76s（含解释器启动 8.32s）。
- 2 条 warning 均为第三方/框架弃用告警（`web_server.py:37` 使用 FastAPI `on_event`；pytest-asyncio 未设置 `asyncio_default_fixture_loop_scope`），不影响结果。

### 3.2 测试清单（15:29:34）

```powershell
...\python.exe -m pytest --collect-only -q
```

```
17 tests collected in 0.14s
```

按文件统计（9 个文件）：

| 文件 | 收集数 |
|------|--------|
| tests/test_adapters.py | 3 |
| tests/test_anti_reward_hacking.py | 1 |
| tests/test_code_slicer.py | 2 |
| tests/test_evolution.py | 2 |
| tests/test_kernel_chunk.py | 2 |
| tests/test_smoke.py | 1 |
| tests/test_state_machine.py | 3 |
| tests/test_telemetry.py | 2 |
| tests/test_trajectory.py | 1 |
| **合计** | **17** |

### 3.3 无数据库降级复跑（15:31:26）

本机 127.0.0.1:3306 实际有 MySQL（root/0000/agent_db 连接成功，见第 4 节）。为验证「干净机器无 MySQL」场景，将 DB 端口指向无监听的 3307 复跑：

```powershell
$env:DB_PORT="3307"; ...\python.exe -m pytest -q
```

```
17 passed, 2 warnings in 6.43s
[EXITCODE] 0
```

- **结论：PASS**。无 DB 时状态机自动降级内存存储，测试套件仍 17/17 通过。

---

## 4. 全模块导入冒烟（15:29:42）

脚本：`verify/import_smoke.py`（覆盖 mcp_server、kernel、adapters、tools、utils、config 全部子模块）

```powershell
workspaces\review-2026-11-08\verify\venv\Scripts\python.exe workspaces\review-2026-11-08\verify\import_smoke.py
```

关键输出（完整日志 `verify/import_smoke.log`）：

```
[StateMachine] 数据库连接成功，表已就绪，_db_available 设为 True
...
SUMMARY: 30/30 imported OK
[EXITCODE] 0
[ELAPSED_SECONDS] 4.3
```

30 个模块全部 PASS，包括：`mcp_server.server`、`mcp_server.state_machine`、`mcp_server.tool_dispatcher`、`mcp_server.llm_provider`、`mcp_server.memory`、`mcp_server.web_server`、`kernel.{chunk,runner}`、`kernel.evolution.{miner,registry,synthesizer}`、`adapters.{base,python_adapter,php_adapter}`、`tools.{analysis_tools,edit_tools,exec_tools}`、`utils.{db_utils,logger,security,telemetry,trajectory_logger}`、`config.settings`。

- **结论：PASS**。
- 环境事实：本机 MySQL `127.0.0.1:3306` 可用（`agent_db` 连接成功、`task_states` 表就绪，`_db_available=True`）。这不是模拟数据，是真实连接。
- 导入副作用：`mcp_server.server` 在 import 时创建 `logs/` 目录（已被 .gitignore 覆盖，已清理）。

---

## 5. MCP 服务 stdio 启动冒烟（15:29:52–15:29:54）

脚本：`verify/mcp_smoke.py`（子进程启动 `python mcp_server/server.py`，通过 stdin/stdout 走 JSON-RPC；总超时 30s；结束 taskkill /T 清理）

```powershell
$env:MCP_TIMEOUT="30"; $env:MCP_PYTHON="...\verify\venv\Scripts\python.exe"
...\python.exe workspaces\review-2026-11-08\verify\mcp_smoke.py
```

关键输出（完整日志 `verify/mcp_smoke.log`）：

```
[initialize] << {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05",
  "capabilities":{...},"serverInfo":{"name":"Company Dev Toolkit","version":"4.1.6"}}}
handshake OK: serverInfo={'name': 'Company Dev Toolkit', 'version': '4.1.6'}, protocolVersion=2024-11-05
tools count: 5
  - analyze_project_structure
  - infer_build_steps
  - execute_shell_command
  - get_code_slice
  - edit_file
RESULT: PASS (initialize + tools/list OK, 5 tools, elapsed=7.55s)
[EXITCODE] 0
```

- **结论：PASS**。`initialize` → `notifications/initialized` → `tools/list` 完整握手成功，按实现预期返回 **5 个工具**。
- 启动方式与 README 一致：`python mcp_server/server.py`（FastMCP `mcp.run()`，默认 stdio）。
- **进程清理**：子进程 pid 40396 已被 `taskkill /F /T` 结束；随后检查无 `server.py` 残留 python 进程（输出为空）。
- 观察：
  - serverInfo 的 version 是 FastMCP 4.1.6 的版本号，而非 `mas-engine 0.2.0`。
  - FastMCP 启动时发起了外网版本检查请求：`HTTP Request: GET https://pypi.org/pypi/fastmcp/json "HTTP/1.1 200 OK"`（离线环境可能增加启动延迟，但未见失败影响握手）。
  - stderr 打印 `[MCP] stdout redirected to stderr for MCP protocol`，但实际 stdout 仍承载 JSON-RPC（握手成功即证明），该提示文案有误导性。

---

## 6. README 可验证声明逐条核验

README 文件：`README.md`（100 行，5195 字节）。

| README 声明 | 核验方式 | 结论 | 证据 |
|-------------|----------|------|------|
| 「Comprehensive test suite (16 automated tests)」 | `pytest --collect-only -q` + 通过数 | **FAIL（数字不符）** | 实际 **17** 个测试；README 列出的 8 个测试文件也遗漏了 `tests/test_smoke.py`（实际 9 个文件） |
| 「maintains 100% pass rates across its core modules」 | `pytest -q` | **PASS** | 17 passed / 0 failed（Python 3.14.7）；无 DB 复跑同样 17/17 |
| 「Benchmarked Token Reduction」 | 跑 `tests/test_code_slicer.py` 相关单测 + 独立复现脚本 | **FAIL（无可复现的真实 token 数据）** | 单测通过，但 `token_saving_percent` 是**按行数**计算的合成指标：804 行文件切 3 行 → 99.6%（非 tokenizer 计数）；仓库无真实 token 基准数据文件 |
| 「`scripts/benchmark_complex_tasks.py` 可跑」 | 直接运行 | **FAIL** | exit 1，见 6.2；该脚本是「多轮自反思自愈通过率」压测，并非 token reduction 基准，且硬依赖 `http://127.0.0.1:8000/v1` 本地 LLM |
| 「0-Token Fast-Path Self-Healing」 | `tests/test_evolution.py::test_rsi_fast_path_zero_token_fix` + 独立探针 | **PASS** | 单测通过；探针 `hit=True`、耗时 0.048 ms、全程无网络/LLM 调用，见 6.3 |
| 「Automated SFT & DPO Dataset Export」 | 检查 `dataset_sft_team.json` / `dataset_dpo_team.json`；`tests/test_telemetry.py`、`tests/test_trajectory.py` | **部分成立** | 导出代码与单测可用（测试中导出 sft=1、dpo=1），但**仓库内两个数据集文件均为空**：2 字节 `[]`（HEAD 中同样 `[]`），`data/telemetry/` 仅有 `.gitkeep`，无真实导出数据 |
| 「Python 3.11+ (tested on Python 3.13)」 | 在 Python 3.14.7 安装并跑测试 | **PASS（超出声明版本仍可用）** | 3.14.7 下安装 exit 0、17/17 通过 |
| 「`pip install -r requirements.txt`」等价可安装 | `requirements.txt` 仅 `-e .[dev]`；已执行等价 `pip install -e ".[dev]"` | **PASS** | exit 0，221.7s |
| 项目结构图（`mcp-server/`、`state_machine/`、`telemetry/`、`kernel/evolution.py`） | `git ls-files` 对照 | **FAIL（文档过时）** | 实际为 `mcp_server/`、`mcp_server/state_machine.py`、`utils/telemetry.py`、`kernel/evolution/`（包） |
| Docker 构建（Dockerfile / docker-compose） | `docker build .` | **UNVERIFIED** | 本机 `docker` 命令不存在（未安装），未执行 |

### 6.1 测试数量与 100% 通过的精确核对

- 单函数级 grep 到 17 个顶层 `test_*`（`test_anti_reward_hacking.py` 内嵌的 `test_calculator` 只是字符串夹具，不参与收集）；pytest 实际收集 **17**。
- 17/17 通过 = **100% 通过属实**；「16 个测试」这个具体数字**不属实**（当前代码/当前 pytest 下是 17）。

### 6.2 `scripts/benchmark_complex_tasks.py` 运行结果（15:30:37）

```powershell
workspaces\review-2026-11-08\verify\venv\Scripts\python.exe scripts\benchmark_complex_tasks.py
```

```
[1/3] 正在测试: Tier 1 (复杂控制流与边界值) -> merge_intervals
...
urllib.error.URLError: <urlopen error [WinError 10061] 由于目标计算机积极拒绝，无法连接。>
...
RuntimeError: 本地模型推理服务请求失败: <urlopen error [WinError 10061] ...>
[EXITCODE] 1
[ELAPSED_SECONDS] 3.6
```

- 端口 8000 无监听（`Test-NetConnection 127.0.0.1:8000` → `TcpTestSucceeded=False`）。
- **最小复现**：先启动本地 OpenAI 兼容推理服务（`http://127.0.0.1:8000/v1`，模型名 `mas-fixer-specialist` 等），再运行上述命令；否则脚本必然 exit 1。
- 同时说明：该脚本本身**不产出 token reduction 数据**，README 把「Token Reduction benchmark」与它关联属于夸大/错位。

### 6.3 RSI 0-Token fast-path 独立探针（15:30:14）

脚本：`verify/rsi_fastpath_check.py`（临时目录注册宏技能 `auto_skill_python_<sig>.py`，直接调用 `EvolvedSkillRegistry.try_fast_path_fix`）

```
error_signature = 46771eeea4e4
loaded_skills = 1 (load 10.97 ms)
hit=True skill_id=pat_verify_001 elapsed=0.048 ms
fixed_code='def calculate():\n    return 80.0\n'
RESULT: PASS (0-token fast-path hit, no LLM/network call)
```

- **结论：PASS**。命中判定与返回修复代码均正确，0.048 ms 量级，确认无 LLM 调用。

### 6.4 Token 降噪指标复现（15:30:14）

脚本：`verify/token_reduction_probe.py`（复刻 `test_token_reduction_ratio_benchmark` 的合成文件）

```
total_lines      = 804
slice_range      = [402, 404]
enclosing_symbol = function target_critical_bug
token_saving     = 99.6% (line-based, not real tokenizer)
PASS threshold   : PASS (>=85.0 required)
```

- 单测阈值（>=85%）确实能过；但这是**行数比例**，不是真实 token 数；测试文件是人工构造的 400+400 行 filler，不能代表真实项目收益。

### 6.5 数据集与打包

```powershell
Get-Item dataset_sft_team.json,dataset_dpo_team.json
git show HEAD:dataset_sft_team.json   # 输出 []
git show HEAD:dataset_dpo_team.json   # 输出 []
```

```
dataset_sft_team.json   2 字节
dataset_dpo_team.json   2 字节
```

- **结论：两个数据集文件确实为空（`[]`）**；导出器 `utils/telemetry.py::export_sft_and_dpo` 默认写 `dataset_sft_team.json` / `dataset_dpo_team.json`，但仓库未附真实数据。

```powershell
...\python.exe -m pip show mas-engine
```

```
Name: mas-engine
Version: 0.2.0
Summary: Deterministic Multi-Agent System Engine with FastMCP and AST-based Self-Healing
Location: ...\verify\venv\Lib\site-packages
Editable project location: D:\Python\Agent\company-ai-toolkit\.agents\worktrees\dsh-d105fa3d-5e97
Requires: fastapi, fastmcp, httpx, pydantic, pymysql, python-dotenv, python-multipart, uvicorn
```

```powershell
...\verify\venv\Scripts\mas-engine.exe --help
```

```
usage: ...\Scripts\mas-engine [-h] [--http] [--standalone] [--project PROJECT]
       [--create CREATE] [--lang LANG] [--ui] [--task TASK]
MAS-Engine MCP Server
...
[mas-engine --help EXITCODE] 0
```

- **结论：PASS**。控制台入口 `mas-engine = "mcp_server.server:main"` 可执行，editable 位置正确。

---

## 7. 与远端仓库对照（15:24–15:32）

```powershell
git rev-parse HEAD origin/main main
git log --oneline origin/main..HEAD
git diff --stat main...HEAD
git status --short
git remote -v
```

```
592f2d5b51e690dcafc3e10be342bf181952ee31   (HEAD)
592f2d5b51e690dcafc3e10be342bf181952ee31   (origin/main)
592f2d5b51e690dcafc3e10be342bf181952ee31   (main)

origin/main..HEAD: 0 条提交
main...HEAD diff: 空
git status --short: 空（0 行）
origin  https://github.com/Neptune-23/MAS-Engine.git (fetch)
origin  https://github.com/Neptune-23/MAS-Engine.git (push)
```

- **结论：PASS**。本地 worktree 与 GitHub `origin/main` 完全同步，无本地领先/落后提交，体检前后工作区均干净。
- 注：`workspaces/review-2026-11-08/` 被 `.gitignore` 的 `workspaces/*` 覆盖，不作为仓库改动。

---

## 8. 失败项的最小复现命令

| 失败/未验证项 | 最小复现命令 | 预期现象 |
|---------------|--------------|----------|
| benchmark 脚本不可跑 | `...\verify\venv\Scripts\python.exe scripts\benchmark_complex_tasks.py` | exit 1：`RuntimeError: 本地模型推理服务请求失败 ... WinError 10061`（需先起 `127.0.0.1:8000/v1` 本地 LLM） |
| 测试数量声明 16 与实际 17 不符 | `...\python.exe -m pytest --collect-only -q` | 末尾 `17 tests collected in ...` |
| 无真实 token 基准数据 | `...\python.exe -m pytest tests/test_code_slicer.py -q` | 通过，但 `token_saving_percent` 来自行数比例（自查 `tools/analysis_tools.py:314`） |
| 数据集为空 | `Get-Item dataset_sft_team.json,dataset_dpo_team.json` | 各 2 字节，内容 `[]` |
| Docker 构建未验证 | `docker build .` | shell 报 `docker` 不是可识别的命令（本机未安装 Docker） |

---

## 9. 只读纪律、副作用与清理记录

**仓库源码未改动**：核验前后 `git status --short` 均为空；仅写入被 gitignore 的 `workspaces/review-2026-11-08/verify/`。

运行时产生、随后清理的临时产物：

| 产物 | 来源 | 处理 |
|------|------|------|
| `mas_engine.egg-info/`（6 个文件，PKG-INFO/SOURCES.txt/entry_points.txt 等） | `pip install -e ".[dev]"` | **已删除**（按要求记录） |
| `.pytest_cache/` | pytest 运行 | 已删除 |
| `.ruff_cache/` | ruff 运行 | 已删除 |
| `logs/mcp.log`（110 字节） | `mas-engine --help` / import 创建日志目录 | 已删除 |
| 各包 `__pycache__/` | 运行/导入 | 已删除（仓库内，不含 venv） |
| `workspaces/review-2026-11-08/verify/venv/` | venv | **保留**（体检 scratch，位于 gitignore 内，~数百 MB） |

清理后复查：

```powershell
git status --short        # 0 行
Get-ChildItem -Force      # 仓库根不再有 logs/.pytest_cache/.ruff_cache/mas_engine.egg-info
```

额外副作用（仓库外，未清理）：本机 MySQL `agent_db.task_states` 表中写入了测试用 task_id 行（测试期间 `_db_available=True`）；不影响仓库，不属于本次只读违规。

---

## 10. 未验证项与剩余风险（必须随报告呈现）

**UNVERIFIED（未执行，不能视为通过）**

1. **Docker build / docker-compose**：本机无 docker。
2. **真实端到端 Agent 运行**：需要 `http://127.0.0.1:8000/v1` 本地多 LoRA 推理服务与具体模型（`mas-fixer-specialist` 等），本机无服务，核心「自主修复」链路只验证到单测级别。
3. **Python 3.10/3.11/3.13**：仅在 3.14.7 验证；Dockerfile 使用 `python:3.11-slim`，该镜像内构建未验证。
4. **真实 token reduction**：无 tokenizer 计数、无真实项目基准数据。
5. **mypy**：dev 依赖已安装但未运行（不在本任务强制项内）。
6. **MCP 其他协议版本**（2025-03-26 / 2025-06-18）与真实 IDE 客户端（Cursor/Cline）联调未验证。

> 已补验（task-5，2026-11-08 15:35–15:37，见第 12 节）：`--ui`（http://127.0.0.1:5173）与 `--http`（http://127.0.0.1:8001，MCP-over-SSE 完整 initialize 往返）均真实启动成功，**不再是 UNVERIFIED**。

**风险清单**

1. **依赖漂移风险（中）**：`fastmcp<5.0.0` 实际装到 4.1.6，远新于代码编写年代；本次 stdio 与 `--http`（`http_app(transport='sse')`）均真实可用，但代码中的 `sse_app` 回退分支在 4.1.6 已不存在、`on_event` 已弃用，未来版本升级仍可能破坏。
2. **安装耗时/网络风险（中）**：在可达 PyPI 的机器上 `pip install -e ".[dev]"` 耗时 **221.7s**、解析 77 个包；FastMCP 启动还会外呼 pypi.org 做版本检查，离线环境可能变慢或失败。
3. **README 可信度（中）**：测试数 16 vs 实际 17；结构图路径过时；Token Reduction 用合成行数指标支撑；数据集为空。求职展示时易被面试官当场核对穿帮。
4. **核心链路未端到端验证（高）**：17 个测试均为单元/冒烟级；`--standalone` Agent 循环、真实自愈、benchmark 均依赖未提供的本地 LLM，无法证明「production-grade autonomous coding agent」的端到端效果。
5. **数据库依赖已做降级验证（低）**：MySQL 可用/不可用两种情况下测试均 17/17；但 `connect_timeout=5` 在防火墙丢包场景可能拖慢启动，未模拟。
6. **测试覆盖缺口（中）**：无 `mcp_server.server.main()` 主循环、`--standalone`、LLM provider 调用的自动化测试；`--ui`/`--http` 现仅有本次真实启动冒烟（第 12 节），未纳入测试套件。
7. **脚本可运行性（中）**：`scripts/generate_training_data.py` 内嵌的种子测试代码存在明显不完整断言（如 `assert filter_positive() ==`），该数据合成脚本未纳入本次运行验证，实际大概率无法产出有效数据。

---

## 11. 复现资料索引（均在 scratch 内）

| 文件 | 说明 |
|------|------|
| `workspaces/review-2026-11-08/verify/install.log` | 完整 pip 安装日志（exit 0，221.7s） |
| `workspaces/review-2026-11-08/verify/ruff.log` | ruff 输出（All checks passed, exit 0） |
| `workspaces/review-2026-11-08/verify/pytest.log` | pytest 全量结果（17 passed，exit 0） |
| `workspaces/review-2026-11-08/verify/pytest_no_db.log` | DB 不可用场景复跑（17 passed） |
| `workspaces/review-2026-11-08/verify/pytest_collect.log` | collect-only 清单（17 tests） |
| `workspaces/review-2026-11-08/verify/import_smoke.log` | 30/30 模块导入冒烟 |
| `workspaces/review-2026-11-08/verify/mcp_smoke.log` | MCP initialize/tools-list 握手（5 tools） |
| `workspaces/review-2026-11-08/verify/entrypoint.log` | pip show + `mas-engine --help` |
| `workspaces/review-2026-11-08/verify/rsi.log` | RSI fast-path 探针（0.048 ms） |
| `workspaces/review-2026-11-08/verify/token_probe.log` | 行数口径 token saving = 99.6% |
| `workspaces/review-2026-11-08/verify/benchmark.log` | benchmark 脚本失败 traceback（exit 1） |
| `workspaces/review-2026-11-08/verify/import_smoke.py` | 导入冒烟脚本 |
| `workspaces/review-2026-11-08/verify/mcp_smoke.py` | MCP stdio 握手脚本 |
| `workspaces/review-2026-11-08/verify/rsi_fastpath_check.py` | RSI 独立探针 |
| `workspaces/review-2026-11-08/verify/token_reduction_probe.py` | token 降噪指标复现 |
| `workspaces/review-2026-11-08/verify/venv/` | 可复跑环境（Python 3.14.7） |
| `workspaces/review-2026-11-08/verify/ui_test.log` | `--ui` 启动 + HTTP 200 + title + 清理证据 |
| `workspaces/review-2026-11-08/verify/ui_stdout.log` / `ui_stderr.log` | `--ui` 子进程 stdout（0 字节，kill 前未 flush）/ stderr |
| `workspaces/review-2026-11-08/verify/http_test.log` | `--http` 启动 + `/sse` 200 + `/mcp` 404 + 清理证据 |
| `workspaces/review-2026-11-08/verify/http_sse_body.log` | SSE `event: endpoint` 首包 |
| `workspaces/review-2026-11-08/verify/http_sse_handshake.log` | MCP-over-SSE initialize 完整往返（exit 0） |
| `workspaces/review-2026-11-08/verify/http_sse_handshake.py` | SSE 握手验证脚本 |
| `workspaces/review-2026-11-08/verify/noop_browser.cmd` | 尝试抑制 `webbrowser.open` 弹窗的 BROWSER 占位脚本 |

---

## 12. 追加验证（--ui / --http）（2026-11-08 15:34–15:37）

> task-5 补验：之前第 0/10 节把两个入口标为未验证；以下全部为**真实启动**结果，使用同一 `verify/venv`。

### 12.1 代码确认（端口不是猜的）

```powershell
Select-String -Path mcp_server\web_server.py -Pattern 'def launch_web_ui|uvicorn.run|webbrowser.open'
```

```
def launch_web_ui(host: str = "127.0.0.1", port: int = 5173):
    webbrowser.open(f"http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="warning")
```

```
# mcp_server/server.py --http 分支
if hasattr(mcp, "http_app"):
    app = mcp.http_app(transport="sse")
elif hasattr(mcp, "sse_app"):
    app = mcp.sse_app()
...
uvicorn.run(app, host="127.0.0.1", port=8001)
```

- `--ui` 实际地址：**http://127.0.0.1:5173**（代码默认值 + 本次实际监听双重确认）。
- `--http` 实际地址：**http://127.0.0.1:8001**（SSE 传输）。
- FastMCP 4.1.6 API 事实（运行时 introspect）：`hasattr(FastMCP,'http_app')=True`、`hasattr(FastMCP,'sse_app')=False`；`http_app` 签名含 `transport: Literal['http','streamable-http','sse']` → 代码的 `http_app(transport="sse")` 分支在 4.1.6 下可用（此前的兼容性担忧不成立）。

### 12.2 `--ui` 可视化工作台（15:35:05 → 15:35:12）

启动方式（后台进程 + 45s 总超时轮询；`BROWSER` 指向 scratch 的 noop 脚本以尝试抑制弹窗）：

```powershell
Start-Process -FilePath 'workspaces\review-2026-11-08\verify\venv\Scripts\python.exe' `
  -ArgumentList 'mcp_server/server.py','--ui' -WorkingDirectory <repo> -PassThru -NoNewWindow
# 轮询：Invoke-WebRequest http://127.0.0.1:5173/ -TimeoutSec 3
```

实测输出（完整日志 `verify/ui_test.log`）：

```
spawned pid=38620 at 15:35:05
HTTP OK elapsed=4.17s status=200 contentType=text/html; charset=utf-8
title=MAS-Engine 可视化自愈工作台
html_len=18999
stats status=200 body={"device_id":"3d25d77e904b4246","total_sessions":0,"unique_devices_count":0,"sft_samples_count":0,"dpo_pairs_count":0}
```

- **结论：PASS**。HTTP **200** + 页面 title 证据齐全；从进程创建到首个 200 耗时 **4.17s**。
- 附加：`GET /api/telemetry/stats` 同样 200，返回真实设备指纹与统计 JSON，说明 FastAPI 路由与后端逻辑均工作，不是静态空壳。
- 进程清理（`taskkill /F /T`）：

```
SUCCESS: The process with PID 36492 (child process of PID 38620) has been terminated.
SUCCESS: The process with PID 38620 (child process of PID 24684) has been terminated.
pid_alive=False
port5173=free
leftover=none
```

- 观察：`ui_stdout.log` 为 0 字节——`print()` 的启动 banner 在进程被 kill 前未 flush（不影响 HTTP 200 结论）；stderr 显示 DB 连接成功、`.env` 不存在告警。
- 副作用说明：`launch_web_ui()` 内部会调用 `webbrowser.open`；本次用 `BROWSER=noop_browser.cmd` 尝试抑制弹窗，最多可能打开一次默认浏览器标签，无其他副作用。

**页面可见功能入口（从 HTML/JS/路由提取，无需截图）**

| 类型 | 路由/控件 | 说明 |
|------|-----------|------|
| 页面 | `GET /` | 暗色工作台（18,999 字节 HTML，含 7 阶 FSM 时间线 `#fsm-timeline`） |
| API | `POST /api/task/upload-and-run` | 上传文件/Zip 并启动沙箱任务 |
| API | `POST /api/task/stop` | 停止任务 |
| API | `GET /api/task/download/{task_id}` | 下载修复产物（单文件直下 / 多文件 zip） |
| API | `GET /api/system/health` | 探测本地 8000 LLM 服务在线状态 |
| API | `GET /api/telemetry/stats` | 数据飞轮统计（实测 200） |
| API | `POST /api/telemetry/export` | 一键导出 SFT/DPO 数据集 |
| WS | `/ws/live` | 状态/日志/Diff/测试输出实时推送 |
| UI 控件 | `#mode-select`、`#drop-zone`、`#input-task`、`#btn-run`、`#btn-stop`、`#diff-container`、`#test-output-console`、`#btn-export` | 模式选择、拖拽上传、任务输入、启动/停止、Diff 视窗、测试控制台、数据集导出 |

### 12.3 `--http` MCP SSE 模式（15:35:45 → 15:36:56）

**(a) 启动与端点探测（15:35:45 → 15:35:56，日志 `verify/http_test.log`）**

```
spawned pid=37048 at 15:35:45
LISTEN 127.0.0.1:8001 elapsed=4.68s
GET /        -> root_http_code=404          # 正常：SSE 模式没有根路由
GET /sse     -> HTTP/1.1 200 OK
                content-type: text/event-stream; charset=utf-8
                Transfer-Encoding: chunked
                curl: (28) timed out after 3001ms with 81 bytes received   # SSE 长连接，符合预期
POST /mcp    -> 404 "Not Found"             # 正常：本模式传输是 /sse，不是 streamable-http 的 /mcp
stderr: INFO: Uvicorn running on http://127.0.0.1:8001
```

- **启动结论：PASS**（监听 127.0.0.1:8001，4.68s；`/sse` 返回 200 `text/event-stream`）。

**(b) SSE 首包（15:36:18，日志 `verify/http_sse_body.log`）**

```
event: endpoint
data: /messages/?session_id=fcc6a6e544a840b2b121bfcc5a14c8cf
```

**(c) 完整 MCP-over-SSE 握手（15:36:56，脚本 `verify/http_sse_handshake.py`，日志 `verify/http_sse_handshake.log`）**

```
port 8001 listening after 4.01s
GET /sse -> 200 text/event-stream; charset=utf-8
endpoint event: /messages/?session_id=d4f0a5c07db445cb965540755a0dddfd
POST /messages/?session_id=d4f0a5c07db445cb965540755a0dddfd -> 202
initialize response: {"protocolVersion": "2024-11-05", "capabilities": {"logging": {}, "prompts": {...}, "resources": {...}, "tools": {...}}, "serverInfo": {"name": "Company Dev Toolkit", "version": "4.1.6"}}
RESULT: PASS (SSE endpoint + initialize round-trip, 4.17s)
[EXITCODE] 0
```

- **结论：PASS（完整 MCP-over-SSE 握手）**：`GET /sse` 拿到 `event: endpoint` 与 session_id → POST `/messages/?session_id=...` 返回 202 → 在 SSE 流中收到 `initialize` 的 `serverInfo` 响应（协议 2024-11-05）。
- 进程清理证据（两次 `--http` 运行均同；第三次握手脚本内部用 taskkill /T 清理后复查）：

```
SUCCESS: The process with PID 41616 (child process of PID 38376) has been terminated.
SUCCESS: The process with PID 38376 (child process of PID 14216) has been terminated.
pid_alive=False
port8001=free
leftover=none
```

（握手脚本运行后的复查输出：`leftover=none`、`port8001=free`。）

### 12.4 对总体结论的影响

- 第 0 节新增行：#14 `--ui` = **PASS**；#15 `--http` = **PASS**。
- 第 10 节 UNVERIFIED 列表移除 `--http`，`--ui`/`--http` 均转为已验证；仍未验证的是「真实 LLM 端到端 Agent 运行」。
- 展示建议：`--ui`（http://127.0.0.1:5173）最适合现场 demo——**不依赖 LLM 即可打开工作台**，可展示 7 阶状态机、上传、Diff 视窗、测试控制台与数据飞轮；但点「启动 Agent 物理自愈」仍需本地 8000 端口 LLM 服务，否则 `probeSystemHealth` 会显示「服务离线」。
- 市场/接入建议：`--http` 的 MCP SSE 入口（`http://127.0.0.1:8001/sse`）真实可用，可被支持 SSE 的 MCP 客户端接入（本次未用真实 IDE 客户端联调）。
