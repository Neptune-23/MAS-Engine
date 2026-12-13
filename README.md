# Company AI Toolkit (MAS-Engine)

> A production-grade, self-evolving autonomous coding agent kernel and MCP toolchain service engineered for enterprise development workflows.

---

## 📌 Architecture & Key Features

Built on top of the **Model Context Protocol (MCP)**, this project combines a deterministic finite state machine (FSM) with an action chunk execution pipeline to achieve both LLM reasoning power and reliable engineering guarantees.

### 1. 🔌 Dedicated Language Adapters
- **Multi-Language AST Support**: Built-in specialized adapters for languages including Python and PHP, with automatic runtime detection.
- **Syntax Validation & Sanitization**: Pre-execution AST syntax verification and automated code cleaning to prevent malformed code from propagating downstream.

### 2. ⚡ Kernel Action Chunk & Runner
- **Atomic Action Pipelines**: Translates high-level LLM outputs into structured `ActionPrimitive` sequences grouped into executable `ActionChunk` units.
- **Continuous Execution with Barriers**: Supports non-blocking continuous execution while intercepting uncertain boundaries via barrier mechanics for automated verification.

### 3. 🛡️ State Machine Governance & Circuit Breakers
- **Explicit Transition Whitelist**: Enforces strict state transitions across task lifecycles to prevent invalid execution paths.
- **TTL Cache & Healing Circuit Breaker**: Features automated cache TTL invalidation and a self-healing retry circuit breaker to prevent infinite repair loops and token exhaustion.
- **Anti-Reward Hacking Detection**: Identifies and blocks degenerate agent behaviors, such as test-suite bypassing, mock passes, or empty implementations.

### 4. ✂️ AST-Guided Code Slicer
- **Precision Context Extraction**: Analyzes dependency graphs via AST to isolate affected classes, functions, and minimal relevant context.
- **Benchmarked Token Reduction**: Drastically shrinks prompt token footprints, improving inference throughput while minimizing LLM hallucination risks.

### 5. 🌱 RSI Recursive Self-Improvement Engine
- **0-Token Fast-Path Self-Healing**: Automatically matches known error signatures against cataloged macro skills (`EvolvedSkillRegistry`) for instant, sub-second remediation without LLM inference overhead.
- **Online Trajectory Mining & Skill Synthesis**: Upon task completion, `TrajectoryMiner` discovers recurring success patterns, and `SkillSynthesizer` compiles them into executable macro skills to dynamically expand the agent's action space at runtime.

### 6. 📊 Telemetry & Data Flywheel
- **End-to-End Session Tracking**: Tracks complete lifecycle events, device fingerprints, per-step latencies, state transitions, and task verdicts.
- **Automated SFT & DPO Dataset Export**: Automatically formats and exports execution trajectories into standard SFT and DPO alignment datasets to power ongoing model fine-tuning.

---

## 📂 Project Structure

```
company-ai-toolkit/
├── mcp_server/                 # 入口层：协议、状态机、模型接入
│   ├── server.py               # 201 行 CLI 入口（main / BASE_DIR / mcp 注册）
│   ├── web_server.py           # HTTP / SSE 服务
│   ├── state_machine.py        # 任务状态机 + TTL 缓存 + 熔断
│   ├── llm_provider.py         # 云端 / 本地 6.7B 双通道 + ContextBudget
│   ├── tool_dispatcher.py      # MCP 工具派发
│   └── memory.py               # 早期 SQL 记忆（已被 runtime 取代）
├── runtime/                    # 编排层（Harness 主体）
│   ├── session.py              # TaskSession：8 阶段任务生命周期
│   ├── task.py                 # 任务规格与阶段定义
│   ├── store.py                # append-only 事件流（MySQL 5.7 + JSONL 降级）
│   ├── gates.py                # 四层门控（observe / enforce）
│   ├── toolset.py              # 受控工具集
│   ├── standalone.py           # 单机直跑（--standalone）
│   ├── lineage.py              # 团队规范账本（单文件 HARNESS.md 原地回填）
│   ├── curator.py              # 跨任务聚合，按不同 task_id 计数
│   ├── contracts.py          # 契约候选聚类（只出候选不自动生效）
│   └── recall.py               # 召回近 N 个同类任务摘要
├── evaluator/
│   └── verdict.py              # 独立验收：pytest 摘要解析 + 错误摘要提取
├── kernel/                     # 执行内核
│   ├── chunk.py                # ActionChunk / ActionPrimitive
│   ├── runner.py               # 流水线执行器
│   ├── plan.py                 # 函数级规划 DSL + 边界契约通道
│   ├── fill.py                 # 函数级填充（AST 取片段 + 子进程断言）
│   ├── evolution/              # 轨迹挖掘与技能合成
│   └── skills/                 # 已沉淀的宏技能
├── adapters/                   # 语言适配器（python / php）
├── tools/                      # 分析、编辑、执行工具
├── utils/                      # 日志、DB、安全、token 预算、遥测
├── config/                     # 配置加载
├── scripts/
│   ├── probes/                 # 11 个实测探针（填充 / 规划 / 契约 / 聚合）
│   ├── benchmark_complex_tasks.py
│   └── generate_training_data.py
├── tests/                      # 23 个测试文件，186 用例
├── docs/                       # 设计与实测记录
│   └── reviews/2026-11-08/     # 历史评审报告（含 arch / rsi / showcase / verify）
├── backups/                    # 旧版 server 留档（1134 行）
├── references/                 # 语言规范参考（python / nodejs / frontend / common）
├── data/telemetry/             # 任务遥测落盘
├── trajectories/               # 轨迹 JSONL
├── logs/  workspaces/  assets/  skills/
├── .env  .gitignore  pyproject.toml  requirements.txt
├── Dockerfile  docker-compose.yml  .dockerignore  LICENSE
└── .venv-run/                  # 唯一可用虚拟环境（已 gitignore）
```

## 🚀 Quick Start

```powershell
# 1. 环境（本机唯一可用解释器）
.\.venv-run\Scripts\python.exe -V

# 2. 依赖
.\.venv-run\Scripts\python.exe -m pip install -r requirements.txt

# 3. 质检与测试
.\.venv-run\Scripts\python.exe -m ruff check kernel runtime tests scripts
.\.venv-run\Scripts\python.exe -m pytest -q

# 4. 单机直跑一个构建任务
.\.venv-run\Scripts\python.exe -m mcp_server.server --standalone `
    --create "D:\tmp\demo" --lang python --task "实现一个队列模块"

# 5. 起 MCP 服务
.\.venv-run\Scripts\python.exe mcp_server\server.py
```

本地 7B 推理服务（WSL2 + RTX 4060）开关：

```powershell
# 启动（约 70s 后可用，日志 _mas_v2.log）
Start-Process wsl.exe -ArgumentList '-d','Ubuntu','--','bash','/mnt/d/Python/Agent/_start_service_v2.sh' -PassThru -WindowStyle Hidden

# 探活
Invoke-WebRequest http://127.0.0.1:8000/health

# 关闭
wsl -d Ubuntu -- bash -lc "pkill -f '[s]erve_mas_hardened'"
```

## 🧪 Test Suite Overview

当前基线 **186 passed**（23 个测试文件），`ruff check kernel runtime tests scripts` 全绿。

| 分组 | 文件 | 覆盖 |
| --- | --- | --- |
| 编排层 | `test_runtime_layer.py` / `test_build_guards.py` | TaskSession 8 阶段、门控、事件流、构建防护 |
| 规划与填充 | `test_plan.py` / `test_fill.py` | DSL 解析（六种签名写法）、AST 取片段、断言子进程 |
| 团队规范 | `test_harness_ledger.py` / `test_relevance.py` | 单文件原地回填、时间戳、标签过滤与回退 |
| 契约沉淀 | `test_curator.py` / `test_contracts.py` | 不同 task_id 计数、函数形态聚类、候选不自动生效 |
| 记忆召回 | `test_recall.py` | 同项目近 N 任务摘要注入 |
| 内核与治理 | `test_kernel_chunk.py` / `test_state_machine.py` / `test_anti_reward_hacking.py` | 屏障拦截、状态白名单、反奖励作弊 |
| 适配与工具 | `test_adapters.py` / `test_code_slicer.py` / `test_token_budget.py` | 多语言适配、AST 切片、预算裁剪 |
| 遥测与飞轮 | `test_telemetry.py` / `test_trajectory.py` / `test_evolution.py` | 指纹、SFT/DPO 导出、技能合成 |
| 依赖防护 | `test_dependency_decl.py` / `test_llm_provider_hardening.py` | 第三方 import 必须在 pyproject 声明、模型接入硬化 |
