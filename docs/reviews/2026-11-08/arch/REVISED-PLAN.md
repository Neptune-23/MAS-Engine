# MAS-Engine 决策落地修订方案（MCP 降级 · SQLite · 无限期路线）

> 依据：`_mas_review_2026-11-08/arch/REPORT.md`（架构审计）、`_mas_review_2026-11-08/00-EXECUTIVE-SUMMARY.md`、`D:\Python\Agent\plan_v1.md`（作者自订 P0–P4），以及作者 2026-11-08 的五条决策。
> 基线：**主 checkout `D:\Python\Agent\company-ai-toolkit`（HEAD `592f2d5` + 未提交改动）**，不是 7 周前的 worktree HEAD。未提交改动已在本方案第 1 节评估；其余 `file:line` 若未特别说明，均指主 checkout 基线。
> 约束：仓库只读；本文件与证据放在 `workspaces/review-2026-11-08/arch/`。所有“人日”按 1 人日 ≈ 6 小时估算，假设熟悉本代码。
> 写作规则：**「90% 精确度」= 已测得的指标；「大模型 90% 能力」= 设计目标。两者在 README、简历、面试中必须分开写，禁止合并成一句。**

---

## 0. 决策清单（一页）

| # | 决策 | 结论 | 理由 | 成本/节省 |
|---|---|---|---|---|
| D1 | 项目定位 | **CLI/standalone 确定性代码修复内核 + 可选 MCP 工具接口**；不再自称 “MCP-based multi-agent orchestration” | 代码现实：MCP 侧只有 5 个无状态工具，Agent 只在 CLI（`mcp_server/server.py:75-104` vs `:1114-1130`）；MCP 是历史遗留（作者决策 4） | 改叙事 0.5–1 人日；**省下 3–5 人日**（不做 MCP 原生 Agent） |
| D2 | `run_task()` MCP tool | **不做**（至少 6 个月内不做） | 长任务与 MCP 请求/响应模型不匹配，要做就得加 job id + 进度通知 + 取消 + 持久化，等于重做一遍 CLI；5 个工具已满足 IDE 集成 | 省 3–5 人日 |
| D3 | `--http` SSE | **保留为可选/实验性接口，降级文档**；不进 Quick Start，不承诺稳定性 | 代码已存在（`server.py:1115-1126`），维护成本低；但无鉴权、无测试，不宜作为主打 | 文档 0.2 人日 |
| D4 | `tool_dispatcher.py` + 16 个幽灵工具 | **删除** `tool_dispatcher.py`、`server.py:694-715` 的幽灵 `tool_params`、`:295-301` 的 `all_tools`；通用 LLM 工具循环 `:627-1008` 一并删除（或移到 `legacy/` 并明确不维护） | 从未被 import / 不可达；保留只会误导维护者，且是安全面 | 删除 0.5–1 人日 |
| D5 | 存储 | **SQLite-only 默认**（WAL），删除 MySQL 直连；`StateStore` 接口留给未来可选后端，但本期不实现 MySQL adapter | 唯一用户是作者本人；MySQL 引入部署摩擦与未测路径（`state_machine.py:67-78` 还漏了 `port`）；SQLite 零依赖、单文件、可测试 | 2–3 人日（见第 3 节） |
| D6 | 本地 7B 定位 | **“DeepSeek-Coder-6.7B + 5 个角色 LoRA”作为可复现资产发布**（脚本/数据/评测/模型卡），权重是否公开按许可证定 | 资产真实存在（第 6 节盘点），但当前不可复现（硬编码 `/mnt/d` 路径、训练脚本与权重不匹配、评测污染） | 3–5 人日（包装）+ 2–3 人日（修复评测） |
| D7 | 路线节奏 | **无限期，按研究质量与作品集完整度排期**；先可信度/链路，再指标/MVE，最后 RSI 研究 | 作者决策 2；当前最大问题是“没有可复现数字”，不是“缺功能” | 见第 4 节 |
| D8 | 定位选择 | **单智能体确定性修复内核 + 可验证技能缓存**（不是多智能体编排研究） | 代码、市场、面试可信度三方面都更优 | 见第 5 节 |
| D9 | 未提交改动 | **保留并合并**（60/60 测试通过，见 1.2），但合并前做 4 个接线/校准修复 | 直接修复了审计中的 openai 依赖、幽灵模型名、token 统计缺失等问题 | 1–1.5 人日（接线） |

---

## 1. 基线更新：主 checkout 未提交改动怎么处理

### 1.1 改动清单（主 checkout `git status`）

| 文件 | 状态 | 内容 | 修复了审计里的哪条 |
|---|---|---|---|
| `mcp_server/llm_provider.py` | 改（+100 行） | 新增 `TruncatedError`（`:87-96`）、`KNOWN_ROLES`（`:101-107`）、`probe()`（`:153-178`）、预算闸（`:195`）、`max_tokens`（`:204`）、`last_metrics` 埋点（`:236-245`）、截断即失败（`:247-254`）、超时 120→300s（`:221`）、`top_p` 透传（`:186,206-207`） | 5.6 “无 token 统计”、静默 fallback、截断污染（新发现） |
| `utils/token_budget.py` | 新增 128 行 | `ContextBudget`（`:26-52`）、`estimate_tokens`（`:55-59`）、`clamp_trace`（`:72-82`）、`clamp_file`（`:85-98`）、`build_fix_prompt`（`:101-128`） | 5.2 棕地整文件 prompt、5.6 token 口径 |
| `pyproject.toml` | 改 | `openai>=1.30.0`（`:19`） | 审计 4.22 “云端后端缺依赖” |
| `scripts/benchmark_complex_tasks.py` | 改 | `default_model` 从 `mas-fixer-specialist` 改为 `mas-fixer` | 幽灵模型名 → 服务端静默 fallback 到 architect，数字失真 |
| `tests/test_token_budget.py` | 新 187 行 | 16+ 个预算/估算/切片用例 | 新层回归 |
| `tests/test_llm_provider_hardening.py` | 新 290 行 | 17+ 个 provider 契约/截断/预算/probe/metrics 用例 | 新层回归 |
| `tests/test_call_site_convergence.py` | 新 34 行 | 扫描所有 `"mas-*"` 引用，必须属于 `KNOWN_ROLES` | 防再写幽灵模型名 |
| `tests/test_dependency_decl.py` | 新 84 行 | 扫描生产 import，与 `pyproject` 依赖对账 | 防再漏声明依赖 |

### 1.2 验证结果（本方案新跑，主 checkout 快照）

```text
# 快照构建：git -C 主checkout archive HEAD → 覆盖 3 个改动文件 + 5 个新增文件
# 解释器：workspaces/review-2026-11-08/verify/venv/Scripts/python.exe（Python 3.14.7）
python -m pytest -q -p no:cacheprovider
=> 60 passed, 2 warnings in 7.22s

ruff check mcp_server/llm_provider.py utils/token_budget.py tests/test_*.py
=> All checks passed! (exit 0)
```

结论：**保留并合并，风险低。** 注意 60 = 原 17 + 新 43（含参数化展开）；tester 之前的 `17 passed` 基线不受影响。

### 1.3 合并前必须做的 4 个修复（否则新层是“库可用、主线不可用”）

| # | 问题 | 证据 | 动作 |
|---|---|---|---|
| P1 | 新异常只被“死代码”捕获：`server.py:636` 的 `except RuntimeError` 在 `:627-1008` 不可达路径里；真正的状态机调用点 `:385`（architect）、`:426`（developer）、`:564`（fixer）没有 try | 实际调用点见 `server.py:385,426,564`；死循环块 `:627-1008` | 把三个调用点各自包 `try/except (BudgetExceededError, TruncatedError) as e`：降级为缩短 prompt / 换候选 / 转 `HUMAN_INTERRUPT` 并记 failure_reason；禁止崩溃 |
| P2 | 预算默认值偏紧且与真实 prompt 不匹配 | 实测（`arch/probes/probe_budget.py`）：默认 `prompt_limit=388`；当前 `SELF_HEALING` 全文件 prompt ≈ **570 token** → 必超；`build_fix_prompt` 切片 prompt ≈ **343 token** → 可过 | ① 把 `:545-546` 的整文件 prompt 换成 `build_fix_prompt(...)`；② 默认预算改为 `2048/512`（prompt_limit=1536）或按实测 VRAM 校准，并支持 `MAS_MAX_CONTEXT_TOKENS`/`MAS_RESERVE_OUTPUT_TOKENS` 环境变量；③ 启动时把预算打进日志 |
| P3 | `probe()` 从未被调用 | `grep probe(` 仅 `llm_provider.py:153` 定义 + 测试 | 在 `main()` 进入循环前调用 `provider.probe()`；缺 adapter 直接报错退出（fail-fast），不再静默 fallback |
| P4 | `build_fix_prompt` 从未被生产代码调用 | 生产引用只有 `llm_provider.py:195` 的 `estimate_tokens`；`build_fix_prompt` 仅测试 | 接到 `server.py:545-546`，与 P2 一起做；否则预算层只“拒发”不“缩 prompt” |

> 补充：`ContextBudget` 注释写“默认 900/512 对应 RTX4060 8G NF4 常驻的实测基线”（`llm_provider.py:148-150`），但 `mas_service.py:173` 的 `max_tokens` 默认也是 512；请作者确认 900 是“KV 显存预算”还是“随手值”。建议在 `docs/BENCHMARK.md` 里写清测量方法与硬件。

### 1.4 是否把 root `train_specialist.py` 一起提交？

不建议按现状提交/宣传：它用 `r=16, lora_dropout=0.05`（`train_specialist.py:72-81`），而**实际部署的 5 个 adapter 是 `r=32, alpha=32, dropout=0`**（`mas_deepseek_fixer_7b_adapter/adapter_config.json`）。真正产出当前权重的是 `training/legacy/refresh_all_clean_specialists.py:130-139`（r=32/alpha=32/dropout=0/seed=42）。见第 6 节。

---

## 2. MCP 降级方案（核心）

### 2.1 新定位（一句话）

> **MAS-Engine = 一个确定性的、验证器在环的代码修复内核（CLI 优先），附带 5 个可选 MCP 工具供 IDE/客户端集成，以及一个可复现的 7B 角色 LoRA 运行时。**

简历/README 不再出现 “MCP-based multi-agent orchestration / autonomous coding agent over MCP”。

### 2.2 保留 / 降级 / 删除

| 对象 | 处理 | 理由与动作 |
|---|---|---|
| 5 个 MCP tool（`server.py:75-104`） | **保留** | 实测 `initialize`+`tools/list` 正常（`arch/probes/probe_mcp_stdio.py`）；它们是 IDE 集成的真实价值 |
| MCP stdio 模式（`server.py:1127-1130`） | **保留为默认 MCP 形态** | 无状态、零配置、stdio 干净 |
| `--http` SSE（`server.py:1115-1126`） | **保留为可选/实验性** | 降级文档：不进 Quick Start；README 标注 “experimental, no auth, localhost only”；端口写对（代码 `127.0.0.1:8001`，手册错写 `0.0.0.0:8000`，`USER_MANUAL.md:176`） |
| `run_task()` MCP tool | **不做** | 见 2.3 |
| `mcp_server/tool_dispatcher.py`（226 行） | **删除** | 从未被 import；注册表 16 个工具全部不存在（`:22-184`）；`DynamicToolDispatcher` 从未实例化（`:190-226`） |
| `server.py:694-715` 幽灵 `tool_params` | **删除** | 20 个工具名中 16 个在 MCP 上不存在；还漏了 `edit_file` |
| `server.py:295-301` `all_tools` | **删除** | 定义后从未使用 |
| `server.py:627-1008` 通用 LLM 工具循环（382 行） | **删除**（或整块移到 `legacy/` 并加“不维护”注释） | 两条入口的状态分支都以 `continue/break` 结束，实际不可达；保留会让人误以为存在通用 Agent 循环 |
| `server.py:286-292` `tool_map` | **保留但收窄** | `WEB_TESTING` 里 `tool_map["execute_shell_command"]`（`:493`）仍在用；保留 1 个映射即可，不必维护 5 个 |
| README 的 MCP 编排叙事 | **重写** | 见 2.5 |
| `docs/USER_MANUAL.md` 场景 4 | **重写为“可选工具集成”** | 现有命令 `python mcp-server/server.py` 路径错（`:167`），且把 MCP 说成 Agent 入口 |
| Web UI（`--ui`） | **保留为 demo，但补文档或删按钮** | 当前 README/手册完全没提 `--ui`；且 UI 失败=成功、假 GPU 数据（`web_server.py:455-456,508-511`）——先修再展示 |

### 2.3 为什么不做 `run_task()` MCP tool（结论 + 理由）

**结论：不做。** 省 3–5 人日，投到棕地链路与 eval。

理由（按重要性）：
1. **协议错配**：MCP 的请求/响应是短交互；一个修复任务要跑 LLM 多轮 + pytest + 自愈，分钟级。要做对必须实现 `run_task`（返回 job_id）+ `get_task_status`（轮询/通知）+ `cancel_task` + 持久化 + 断线续跑，等于把 CLI 的 `main()` 重做一遍。
2. **没有需求证据**：目前唯一用户是作者本人；IDE 客户端（Cline/Cursor）自己就有 Agent 循环，接 5 个工具即可。
3. **定位一致**：既然 MCP 是历史遗留、不是核心卖点（作者决策 4），就不该再把“MCP 原生 Agent”作为路线目标。
4. **风险**：长任务在 MCP 工具里跑，stdout/stderr、超时、并发、取消都会成为新的 bug 面；当前 Web UI 的 `SystemExit` 误判（`web_server.py:455-456`）就是前车之鉴。

**未来重启条件**（写进 `docs/ROADMAP.md`，不排期）：出现真实外部用户明确要求“从 IDE 一键跑完整修复”，且 Phase C 的 eval 已稳定在 ≥X% 通过率——此时再按 5 人日立项。

### 2.4 降级后的架构图（改 REPORT.md 第 1 节）

```text
主入口：CLI（--create / --project / --standalone）
  main() → TaskStateMachine → 状态分支 → LLM Provider → ActionChunkRunner → adapter → 文件/pytest
  工具：analyze / infer / execute / get_code_slice / edit_file（内部函数，不是主入口）

可选入口 A：MCP stdio/SSE（5 个原子工具，无编排；与主入口不共享 FSM/telemetry）
可选入口 B：Web Dashboard（CLI 的远程触发壳；demo 用，非产品）
旁路：telemetry（task_events）→ miner → skill cache（Phase D 才接）
```

架构图里必须删掉的三条“假边”：`MCP → FSM`、`MCP → ActionChunkRunner`、`MCP → telemetry`。

### 2.5 README / docs / 架构图逐段改动清单（file:line 级）

| 文件:行 | 现状 | 改成 |
|---|---|---|
| `README.md:3` | “production-grade, self-evolving autonomous coding agent kernel and MCP toolchain service” | “A verifier-gated, context-budgeted code-repair kernel with a role-specialized 7B model and a measurable skill cache. MCP tools are an optional integration.” |
| `README.md:7-9` | “combines deterministic FSM with action chunk pipeline … built on MCP” | 先讲 CLI 修复闭环；MCP 只在“Optional: IDE integration”小节出现；删 “autonomous agent kernel” |
| `README.md:19-22` | “State Machine Governance & Circuit Breakers / Anti-Reward Hacking” | 要么实现（Phase B），要么删；不能保留“仅有名字”的声明 |
| `README.md:24-26` | “AST-Guided Code Slicer … Benchmarked Token Reduction” | 保留切片；benchmark 改成真实数字表（Phase C 后），否则删 “Benchmarked” |
| `README.md:28-30` | “RSI Recursive Self-Improvement Engine / online mining / 0-Token” | 改成 “Skill-cache prototype (offline, experimental)”；删 “self-evolving/online” |
| `README.md:32-34` | “Telemetry & Data Flywheel / automated SFT & DPO export” | 改成 “Event log + optional dataset export (experimental)”；删 “automated” |
| `README.md:38-52` | 结构图：`mcp-server/`、`state_machine/`、`telemetry/`、`kernel/evolution.py`、16 tests | 改成真实：`mcp_server/`、`mcp_server/state_machine.py`、`utils/telemetry.py`、`kernel/evolution/`、`tests/`（17 个用例）；新增 `docs/`、`llm/`（若并入） |
| `README.md:52,84` | “16 automated tests / 100% pass” | “60 automated tests / 100% pass”（合并未提交改动后的实数；以 `pytest -q` 输出为准） |
| `README.md:70-80` | Quick Start 先 MCP、后 CLI | 先 3 条 CLI demo（create / project / UI），MCP 放到最后 “Optional integration” |
| `README.md:83-100` | 旧测试清单 | 更新为真实测试文件与数量 |
| `docs/USER_MANUAL.md:3` | “7 阶确定性 FSM + 多语言适配器” | “状态机（当前实际活跃 4 个状态：规划/构建/测试/自愈）+ Python/PHP 适配器”；删“7 阶” |
| `docs/USER_MANUAL.md:47-48` | 以 FSM/多智能体为卖点 | 改成“修复闭环 + 验证器”；多智能体只在“历史/未来”段 |
| `docs/USER_MANUAL.md:82` | `python /mnt/d/Python/Agent/LLM/serve_adapters.py` | 指向发布后的 `llm/serving/serve.py`（环境变量配置）；或删 |
| `docs/USER_MANUAL.md:107,113,128,134,167,173` | `python mcp-server/server.py …` | 全部改 `mcp_server/server.py`（目录名是下划线） |
| `docs/USER_MANUAL.md:176` | SSE `0.0.0.0:8000` | `127.0.0.1:8001`（代码 `server.py:1125-1126`），标注 experimental |
| `docs/USER_MANUAL.md:206,210` | “10 项单元测试 / 10 passed” | 改为 `pytest -q` 的真实数量（当前 60） |
| `docs/USER_MANUAL.md:242` | “Fixer 连续 3 次触发熔断” | 要么实现 3 次熔断（Phase B），要么改成“最多 5 轮，失败转人工”（`server.py:262`） |
| `pyproject.toml:9` | description “Deterministic Multi-Agent System Engine” | “Deterministic verifier-gated code-repair kernel (CLI) + optional MCP tools” |
| `pyproject.toml:35-36` | 入口 `mas-engine = mcp_server.server:main` | 保留；在 README 写明 `mas-engine` 默认行为（stdio MCP）与 `mas-engine --project …` 的区别 |
| 新文件 `docs/MCP.md` | 不存在 | 写清：5 工具清单、stdio 配置示例、无编排、无鉴权/实验性、与 CLI 的分工 |
| `REPORT.md` 第 1 节 | MCP 与 CLI 两张皮 | 按 2.4 更新；删除“MCP → FSM”假边 |

### 2.6 MCP 降级的工作量

| 项 | 人日 |
|---|---|
| 删 `tool_dispatcher.py` + 幽灵 `tool_params`/`all_tools` + 通用循环（含回归） | 0.5–1 |
| README/手册/MCP.md 重写（按上表） | 0.5–1 |
| `--http` 文档降级 + 端口/鉴权说明 | 0.2 |
| **合计** | **1.2–2.2 人日**（相比“MCP 原生 Agent”省 3–5 人日） |

---

## 3. SQLite 存储设计（可直接照做）

### 3.1 取舍：SQLite-only，还是 SQLite + MySQL 适配器？

| 方案 | 优点 | 缺点 | 结论 |
|---|---|---|---|
| **SQLite-only（推荐）** | 零依赖、单文件、事务、可单测、CI 不再需要 MySQL；作者只用自己机器 | 多进程/多机共享需要额外方案（但当前场景不需要） | **本期采用** |
| `StateStore` + SQLite + MySQL 双实现 | 保留“企业级 MySQL”叙事 | MySQL 路径当前无测试、有坑（`state_machine.py:67-78` 丢 `port`）；双后端 = 双倍测试面；没有第二个用户 | 不做。留 `StateStore` 接口，MySQL 用 `docs/` 记录“如需再接”，不写代码 |
| 继续 MySQL | 不改代码 | 新人 onboarding 失败、CI 需要 service、作者自己都不一定常开 MySQL | 否 |

> 因此：**删除 `pymysql` 直连与 `DB_CONFIG` 主路径**；`pymysql` 从必需依赖移到 `[project.optional-dependencies].mysql` 或直接删除。保留 `DB_CONFIG` 仅用于迁移脚本读取旧数据（可选）。

### 3.2 接口设计

```python
# mcp_server/state_store.py（新文件，约 120–150 行）
from __future__ import annotations

import json
import sqlite3
import threading
from abc import ABC, abstractmethod
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional


class StateStore(ABC):
    """最小接口：任务状态 + 事件。禁止把 LLM/网络调用放进事务。"""

    @abstractmethod
    def init(self) -> None: ...

    @abstractmethod
    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def upsert_task(self, task_id: str, state: str, context: Dict[str, Any]) -> None: ...

    @abstractmethod
    def append_event(self, task_id: str, step_idx: int, event: Dict[str, Any]) -> int: ...

    @abstractmethod
    def list_events(self, task_id: str, limit: int = 1000) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def close(self) -> None: ...


MIGRATIONS: List[List[str]] = [
    [  # v1
        """CREATE TABLE IF NOT EXISTS task_states (
               task_id       TEXT PRIMARY KEY,
               current_state TEXT NOT NULL,
               context_json  TEXT NOT NULL DEFAULT '{}',
               created_at    TEXT NOT NULL,
               updated_at    TEXT NOT NULL
           )""",
        "CREATE INDEX IF NOT EXISTS idx_task_states_state ON task_states(current_state)",
        """CREATE TABLE IF NOT EXISTS task_events (
               id           INTEGER PRIMARY KEY AUTOINCREMENT,
               task_id      TEXT NOT NULL REFERENCES task_states(task_id) ON DELETE CASCADE,
               step_idx     INTEGER NOT NULL,
               event_type   TEXT NOT NULL,   -- llm_call / tool_call / test_result / state_transition
               role         TEXT,
               payload_json TEXT NOT NULL,
               created_at   TEXT NOT NULL
           )""",
        "CREATE INDEX IF NOT EXISTS idx_task_events_task ON task_events(task_id, step_idx)",
    ]
]


class SQLiteStateStore(StateStore):
    """每个操作一条短连接；WAL + busy_timeout 处理多线程写。"""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_lock = threading.Lock()
        self.init()

    def _connect(self) -> sqlite3.Connection:
        # timeout=5 等价 busy_timeout=5000；isolation_level=None 便于显式 BEGIN IMMEDIATE
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")       # 持久设置，只需成功一次
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")        # 每个连接都要设
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def init(self) -> None:
        with self._init_lock, closing(self._connect()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            for target, statements in enumerate(MIGRATIONS[version:], start=version + 1):
                conn.execute("BEGIN IMMEDIATE")
                try:
                    for sql in statements:
                        conn.execute(sql)
                    conn.execute(f"PRAGMA user_version={target}")   # 注意：不能用参数占位
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT current_state, context_json FROM task_states WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        if not row:
            return None
        try:
            context = json.loads(row["context_json"])
        except (TypeError, json.JSONDecodeError):
            context = {}
        return {"current_state": row["current_state"], "context": context}

    def upsert_task(self, task_id: str, state: str, context: Dict[str, Any]) -> None:
        now = _utc_now()
        payload = json.dumps(context, ensure_ascii=False, default=_json_default)
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """INSERT INTO task_states (task_id, current_state, context_json, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(task_id) DO UPDATE SET
                           current_state = excluded.current_state,
                           context_json  = excluded.context_json,
                           updated_at    = excluded.updated_at""",
                    (task_id, state, payload, now, now),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def append_event(self, task_id: str, step_idx: int, event: Dict[str, Any]) -> int:
        payload = json.dumps(event, ensure_ascii=False, default=_json_default)
        with closing(self._connect()) as conn:
            cur = conn.execute(
                """INSERT INTO task_events (task_id, step_idx, event_type, role, payload_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (task_id, step_idx, event.get("event_type", "unknown"),
                 event.get("role"), payload, _utc_now()),
            )
            return int(cur.lastrowid)

    def list_events(self, task_id: str, limit: int = 1000) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM task_events WHERE task_id = ? ORDER BY step_idx, id LIMIT ?",
                (task_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        # 每操作短连接，本方法保留给接口/测试；可做 wal_checkpoint
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _utc_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _json_default(obj: Any) -> Any:
    # 防止 Path/Enum/dataclass 导致 500；生产代码应尽量只存可序列化字段
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "value") and hasattr(obj, "name"):  # Enum
        return obj.value
    raise TypeError(f"不可 JSON 序列化的类型: {type(obj)!r}")


def get_state_store(db_path: Optional[str] = None) -> StateStore:
    import os
    path = db_path or os.getenv("MAS_STATE_DB", "data/state.db")
    return SQLiteStateStore(path)
```

`TaskStateMachine` 改为**薄封装**（保留现有公共 API，server.py 无需大改）：

```python
class TaskStateMachine:
    def __init__(self, db_config=None, store: StateStore | None = None):
        self.store = store or get_state_store()   # 忽略 db_config，保留参数兼容
        self._cache: dict = {}                     # 可选：保留 1s 读缓存或直接删除

    def get_task_state(self, task_id): ...        # -> store.get_task
    def update_task_state(self, task_id, state, context=None): ...  # -> store.upsert_task
    def is_db_available(self): return True
    def health_check(self): return {"backend": "sqlite", "db_path": str(...)}
```

### 3.3 SQLite 的坑（作者没用过 SQLite，必须写清）

1. **WAL 是“库级持久设置”，但每个连接要设 `foreign_keys` / `busy_timeout`**；`journal_mode=WAL` 只需成功一次。WAL 会生成 `-wal` / `-shm` 两个伴随文件，`.gitignore` 要写 `data/*.db-wal`、`data/*.db-shm`。
2. **不能把连接对象跨线程共享**。`check_same_thread=False` 只是关掉检查，不解决并发；正确做法是“每操作一条短连接”（上面的骨架）或 `threading.local` 每线程一条。Web 端是线程池，必须按此处理。
3. **写只能串行**。WAL 允许 1 写 + N 读；用 `busy_timeout=5000` + `BEGIN IMMEDIATE`，遇到 `database is locked` 做 3 次指数退避重试。**绝不要**在事务里调 LLM / 跑 pytest。
4. **`executescript` 会隐式 COMMIT**；迁移代码里要么用逐条 `execute`（骨架采用），要么接受“迁移不可回滚”，并先备份 DB 文件（`shutil.copy2`，不要复制 `-wal` 除非先 checkpoint）。
5. **JSON 序列化**：`json.dumps(..., ensure_ascii=False, default=...)`；context 里不要塞 `Path`/`Enum`/异常对象/大段二进制。读回失败要 `try/except` 回退 `{}` 并记日志，不能让一条脏数据炸掉整个任务。
6. **迁移**：`PRAGMA user_version` + 有序 migration 列表；每次启动检查；v0 空库与 v1 旧库都要有测试；升级前自动备份到 `data/backups/state-<ts>.db`。
7. **备份/恢复**：在线备份用 `sqlite3.Connection.backup()` 或 `VACUUM INTO 'backup.db'`；直接 `copy` 正在写的库可能拿到不一致状态。
8. **路径**：默认 `data/state.db`（相对仓库根），用 `MAS_STATE_DB` 覆盖；**不要**放到只读安装目录（wheel 安装后当前 cwd 可能不可写）。测试用 `tmp_path`。
9. **并发测试**：10 线程 × 100 次 upsert + append_event，断言无 `database is locked`、事件数正确；这能提前抓出 `check_same_thread`/事务问题。
10. **性能**：单条 upsert 约 0.1–1ms；任务量级（每任务几十条事件）完全够用。不要上 ORM，不要上连接池。
11. **外键顺序**：`append_event` 前必须已有 `task_states` 行（`REFERENCES` + `foreign_keys=ON` 会拒绝孤儿事件）；要么在 `append_event` 内先 `INSERT OR IGNORE INTO task_states`，要么在任务创建后统一发事件。本方案采用后者（`main()` 先 `update_task_state` 再进循环）。
12. **版本降级**：`init()` 里若 `PRAGMA user_version > len(MIGRATIONS)`（代码比数据库旧）必须明确报错并退出，不能静默继续写坏表。

### 3.4 事件表与“数据飞轮”的衔接（解决审计 5.3）

`task_events` 是审计里 `telemetry_steps=[]`（`server.py:187,612`）的替代：

- 每次 LLM 调用后：`append_event(task_id, step_idx, {"event_type":"llm_call","role":..., "prompt_tokens":provider.last_metrics["prompt_tokens"], "completion_tokens":..., "elapsed_s":..., "truncated":..., "state":...})`
- 每次工具/测试调用后：`{"event_type":"test_result","passed":..., "exit_code":..., "stdout_tail":...}`
- 状态迁移：`{"event_type":"state_transition","from":old,"to":new}`
- 成功任务在 `DELIVERY_COMPLETED` 时从 `list_events` 生成 SFT/DPO 导出（`utils/telemetry.py:164-211` 可直接消费 dict 列表）。
- RSI 的 `TrajectoryMiner` 改从 `StateStore.list_events` 读 fixer 成功/失败事件（`kernel/evolution/miner.py:52-114`），不再扫 `data/telemetry/*.json` 的 `steps`。
- **hold-out 隔离**：事件里加 `split: "mine" | "holdout"` 字段（Phase C 用），miner 默认只读 `mine`。

### 3.5 测试清单（10 条，放 `tests/test_state_store.py`）

1. 空库启动 → 表/索引存在，`user_version == 最新`。
2. `get_task` 未命中返回 `None`。
3. `upsert_task` 插入后读回，Unicode/中文 context 不含 `\uXXXX`（`ensure_ascii=False`）。
4. `upsert_task` 第二次更新同一 task，`created_at` 不变、`updated_at` 变。
5. `append_event` 返回递增 id；`list_events` 按 `step_idx,id` 排序。
6. `context` 含 `Path` → 自定义 encoder 正常；含不可序列化对象 → 抛 TypeError（有明确报错）。
7. 并发：10 线程 × 100 次 upsert/append，无锁错误、行数正确。
8. 迁移：从 `user_version=0` 的空文件启动；从 v1 文件启动不重复建表。
9. 外键：先删 task 再 `list_events` 为空（`ON DELETE CASCADE`）。
10. `MAS_STATE_DB` 环境变量生效；不可写路径 → 启动时明确报错（不是静默内存降级）。

另外把现有 3 个 `TaskStateMachine` 测试（`tests/test_state_machine.py`）改为 `tmp_path` DB，**彻底移除对 MySQL 的依赖**；CI 里不再需要 MySQL service。

### 3.6 工作量

| 项 | 人日 |
|---|---|
| `state_store.py`（接口 + SQLite + 迁移 + JSON + 并发处理） | 1.5 |
| `TaskStateMachine` 重构 + `server.py` 接线 + 现有测试改造 | 0.75 |
| `task_events` 埋点（LLM/工具/测试/状态迁移） | 1.0 |
| 测试 10 条 + 并发/迁移测试 | 0.75 |
| 文档/环境变量/.gitignore/迁移说明 | 0.25 |
| **合计** | **4.25 人日**（若只做“存储替换”不做事件埋点：**2.5–3 人日**） |

风险：作者首次用 SQLite，`check_same_thread`/WAL/事务边界最容易踩坑（3.3 已列）；并发测试必须先写，再接 Web。降级方案：先做 `SQLiteStateStore` + `TaskStateMachine`（2.5 人日），事件表留到 Phase A 后半（1.5 人日）。

---

## 4. 修订后的 0–6 个月路线（无截止日期）

> 原则：**每个阶段有可验收的数字；没有数字的周不算进度**（沿用 `plan_v1.md`）。阶段之间不并行开代码（`plan_v1.md:13`）。单人业余节奏，按“晚上+周末”估。

### Phase A · 可信度与基线（约 2–3 周）

| 交付物 | 验收（量化） |
|---|---|
| MCP 降级落地（第 2 节清单） | README/手册零“幽灵声明”；`grep -E "mcp-server/|state_machine/|telemetry/" README.md docs/` 无错误路径 |
| 删除死代码（tool_dispatcher/幽灵工具/通用循环） | `pytest -q` 全绿；`grep -r "search_tools\|scan_code_batch" --include=*.py` 为空 |
| 合并未提交改动 + 4 个接线修复（1.3） | `pytest -q` ≥60 passed；create/diagnose 两条 stub e2e 不崩溃；`probe()` 启动即探 |
| SQLite 存储（3.2–3.5） | 10 条 store 测试通过；`MAS_STATE_DB` 零配置；CI 无 MySQL |
| `task_events` 埋点 + 基线 P0（`plan_v1.md:52-63`） | `docs/baseline_p0.md` 含 M（快车道命中率）与 S（命中后成功率）；telemetry 每个任务 step 数 >0 |
| CI：GitHub Actions（ruff + pytest + badge） | push 后自动绿；README badge 真实 |
| 7B 资产清单与许可证核查（第 6 节） | `docs/LLM-ASSETS.md` 列全路径/大小/许可证/可复现状态 |

**退出条件**：任何人按 README 在 15 分钟内能跑 `pytest` + 一条 CLI demo；没有任何“README 写了但代码没有”的条目。

### Phase B · 棕地核心链路 + 验证器（约 3–4 周，`plan_v1.md` P1 + 审计 5.2/5.7/5.8）

| 交付物 | 验收 |
|---|---|
| traceback → 失败文件/行号解析；`build_fix_prompt` 接入；diff apply 替代整文件覆盖 | 20 个人工棕地任务：记录 baseline pass@1；失败分类表（定位失败/生成失败/测试失败/环境失败） |
| 测试命令：`sys.executable -m pytest` + 目标 venv 探测 + PHP 用 `vendor/bin/phpunit`/`php -l` | 在 3 个不同 Python 版本/venv 的目标项目上跑通；`pytest` 缺失时给出明确诊断而非误判 |
| Verifier 加厚：diff 白名单、`tests/` 只读、禁止 `assert True`/删断言、回归全量重跑 | 30 个作弊型 patch：**拦截率 ≥95%，误杀 ≤5%**（`plan_v1.md:75`） |
| FSM 白名单 + 3 次熔断真正接入（`can_transition_to` / `record_healing_attempt`） | 非法转移测试被拒；连续 3 次 SELF_HEALING 失败 → `HUMAN_INTERRUPT` |
| CLI 退出码 / Web 成功判定修正（`server.py:1112`、`web_server.py:455-456`） | 失败任务 `exit != 0`；UI 显示失败；stop 能真正终止 |
| 反作弊下沉到 `kernel/runner.py`（写测试文件即拒绝） | 单测 + 集成测试各 1 条；审计 5.8 关闭 |

**退出条件**：20 任务集 pass@1 比 Phase A 基线提升 ≥1 个绝对百分点（若没有，先修定位/测试环境，不进入 Phase C）。

### Phase C · 指标与 MVE（约 3–4 周，`plan_v1.md` P0/P2 + 审计 5.6）

| 交付物 | 验收 |
|---|---|
| 任务集：60 题（36 挖掘 / 24 hold-out）× 2×2（整文件 vs patch × 有无晋升验证）× 3 seeds | `benchmarks/results.json` + `BENCHMARK.md`；每题含 task_id、seed、pass、tokens、latency、attempts |
| 指标：pass@1、pass@8、tokens/task、LLM 调用数、P50/P95 延迟、单位成本通过率 | 与前沿模型基线（作者已有 API 或公开数字）对比；明确硬件（RTX 4060 8G）与模型版本 |
| 消融：切片 on/off、验证器 on/off、7B 提案器 on/off | 每项 3 seeds；结论写“有增益/无增益/样本不足”，不许模糊 |
| 7B 评测修复（第 6 节）：train/test 隔离、PHP fixture 修复、N≥50 | 新 eval 脚本一条命令跑完；结果 JSON 进仓库；旧数字标记 deprecated |

**退出条件**：能把“小模型+内核 vs 大模型单发”的 pass@1 / token / 成本三列数字放在 README 第一屏。**达不到 90% 就如实写实测值**；这比无证据的 90% 更有说服力。

### Phase D · RSI / 技能缓存研究（约 4–8 周，`plan_v1.md` P3；只有 Phase C 达标才启动）

| 交付物 | 验收 |
|---|---|
| `SkillPool(incumbent, challenger)`；挑战者来源三通道；hold-out 冻结 | 池规模、平均候选数、淘汰率可查 |
| 离线对决（夜间 cron）；淘汰即回滚并标 `evicted` | 审计字段 `is_holdout` + 双方 `source_trajectory_id` |
| 核心指标：hold-out 上 challenger 胜率连续 2 个窗口（各 100 次）>50% | 达成则写 README；未达成则发布**负结果**（“在本任务分布下演化收益不足”），停止投入 |
| 技能晋升必须先过 Verifier（`plan_v1.md:46`） | 零未验证晋升；作弊拦截率保持 ≥95% |

**停止规则**：1000 次对决仍无拐点 → 判定失败，回 Phase B 加强变异算子，不允许放宽规则制造胜利（`plan_v1.md:109`）。

### Phase E · 作品集包装（约 2–3 周，可与 D 并行）

| 交付物 | 验收 |
|---|---|
| 7B 资产发布（第 6 节）：serve 脚本 + 训练配置 + 数据 + 评测 + 模型卡 | 外部 reviewer 在干净 clone + 单张 8G GPU + HF 权重下复现 `BENCHMARK.md` 表格（数值误差 <1%） |
| 新 demo 录屏（create / 棕地修复 / 数据飞轮） | 5 分钟内展示“输入→修复→测试通过→指标”；无 secrets |
| README 重构（中英）+ 架构图 + “MCP 可选”说明 | 30 秒能看懂“是什么/证据在哪/怎么复现” |
| 面试材料：问题→机制→数字→失败案例 | 每个数字可追溯到 `benchmarks/results.json` |

### 明确不做（No-Go List，写进 README 顶部）

1. 不做 MCP 原生 Agent / `run_task()` tool（D2）。
2. 不做多智能体编排框架（见第 5 节）。
3. 不扩新语言（仅 Python/PHP，直到 Phase C 有数字）。
4. 不做从零训练大模型；只做 LoRA 微调与推理。
5. 不做 MySQL 双后端（本期）。
6. 不做 Web UI 新功能（只修 bug + demo）。
7. 不在线上做种群搜索/演化（只离线）。
8. 不把“90% 能力”写成已实现；只写实测的“精确度”数字。

---

## 5. 定位选择：单智能体修复内核 vs 多智能体编排研究

### 5.1 推荐：单智能体“确定性修复内核 + 可验证技能缓存”

**一句话定位**：

> 一个**验证器在环**、**上下文预算受控**的代码修复内核：用本地 DeepSeek-Coder-6.7B + 5 个角色 LoRA 做提案，用 pytest/PHPUnit 与 diff 白名单做裁判，用可度量的技能缓存降低重复修复成本；MCP 只是可选工具接口。

理由：
1. **代码现实**：当前只有一条单进程循环（`server.py:319-1008`），角色只是 prompt 字符串（`:373,416,529`），没有消息总线、没有任务分解、没有多 Agent 评测。把它讲成“多智能体”经不起追问。
2. **市场**：2026 年“multi-agent framework”供给过剩，招聘方对“又一个编排框架”疲劳；**“可验证的修复闭环 + 小模型成本”**更稀缺。
3. **可证明性**：单智能体链路短，Phase B/C 的数字更容易归因；多智能体引入“协调成本”，没有 eval 时无法证明收益（`plan_v1.md:9` 的不等式）。
4. **与作者已有资产吻合**：RSI/skill cache 是作者真正投入过的部分（`kernel/evolution/`），而多智能体是历史遗留的 MCP 叙事。

**简历可写的三句话**（等 Phase C 后有数字再写）：
- 设计并实现验证器在环的代码修复内核（Python/PHP），在 N 个棕地任务上 pass@1 = X%，平均修复轮次 Y。
- 用 AST 切片 + token 预算把 7B 单次修复 prompt 从 A token 降到 B token，成本 C。
- 实现基于错误签名的技能缓存，在 hold-out 上命中率 M%、命中后成功率 S%（或如实写“未观察到显著收益”）。

### 5.2 若选“多智能体编排研究”，需要补什么

| 缺口 | 最小实现 | 人日 |
|---|---|---|
| 真正的编排器（planner/executor/reviewer 进程或线程 + 消息协议） | 任务图 + 角色 inbox/outbox + 冲突合并 | 15–25 |
| 工具权限/角色隔离 | 每角色白名单（可复用现有 `tool_dispatcher` 的设计，但重写注册表） | 3–5 |
| 多 Agent 评测 | 单 Agent vs 多 Agent 对照、协调成本、失败归因 | 5–10 |
| 容错/恢复 | 子任务重试、状态持久化、幂等 | 5–10 |
| **合计** | | **约 1–2 个月**，且没有现成代码可复用 |

**结论**：现在选多智能体 = 用 1–2 个月补一个没有证据的叙事；不建议。可作为 Phase D 之后的“future work”一页纸，或在面试中作为“为什么不做”的加分回答。

---

## 6. 本地 7B 与作品集：把“DeepSeek-Coder 6.7B + 5 LoRA + 录屏”变成可复现资产

### 6.1 资产盘点（真实存在，路径与大小）

| 资产 | 路径 | 事实 |
|---|---|---|
| 服务（推荐发布） | `D:\Python\Agent\LLM\7B\serving\mas_service.py`（10,022 B / 281 行） | 4-bit NF4、5 LoRA、`/v1/models`（`:176-181`）、`/v1/chat/completions`（`:184-277`）、usage token 统计（`:261-265`）、断线强杀（`:70-111`）、architect JSON 停止准则（`:82-101`）；硬编码 `/mnt/d`（`:26-33`）、`0.0.0.0:8000`（`:281`） |
| 服务（遗留，不建议发布） | `serving\serve_adapters.py`（4,464 B） | fp16 非量化（8G 卡放不下）、`usage.total_tokens` 是 `torch.Size + int`（`:111`，会 TypeError）、重复 `/health`（`:61-68,113-122`）；仅作对照 |
| 基座 | `deepseek-ai/deepseek-coder-6.7b-instruct`（`mas_service.py:46`） | 公开 HF 模型；4-bit 量化后常驻约 4–5.3 GB（`:38-44` 注释与 benchmark 输出） |
| 5 个 LoRA | `D:\Python\Agent\LLM\7B\mas_deepseek_{architect,developer,tester,fixer,auditor}_7b_adapter`（各 `adapter_model.safetensors` ≈ 319.9 MB；`adapter_config.json`: r=32/alpha=32/dropout=0/seed=42） | 合计 ≈ 1.6 GB；`base_model_name_or_path` 正确 |
| 合并模型 | `MAS-Coder-7B-Unified\`（config + index，约 13 GB 全量） | 可选；发布成本高，暂不发布 |
| **真实训练脚本** | `training\legacy\refresh_all_clean_specialists.py`（184 行） | r=32/alpha=32/dropout=0（`:130-139`）；数据：`dataset_developer_sft.json` 164、`dataset_tester_sft.json` 164、`dataset_sft_v2.json` 54、`dataset_architect_sft.json` 20、`dataset_auditor_sft.json` 15（`:47-88,107-113`）；steps 40–120（`:108-112`） |
| 根 `train_specialist.py` | 148 行 | **r=16/dropout=0.05（`:72-81`），与部署权重不匹配**；不要作为“可复现训练脚本”发布 |
| 评估脚本 | `evaluation\benchmark_model_suite.py`（205 行）、`benchmark_developer_7b_full.py`、`benchmark_php_suite.py`、`benchmark_php_base_model.py`、`benchmark_php_pristine.py` | 见 6.2 的三个阻断问题 |
| 数据 | `D:\Python\Agent\Date\*.json`（developer 164 / tester 164 / fixer 54 / architect 20 / auditor 15 / PHP 10） | 总量 <1 MB；可随仓库发布（注意来源与许可证） |
| 模型卡 | 5 个 adapter 的 README 均为 TRL 模板，`[More Information Needed]`；`outputs\*/README.md` quick start 写 `model="None"` | 发布前必须重写 |
| 录屏 | 本地 `D:\Python\Agent` 下未找到 mp4/gif/webm | 作者称“已公开录屏”，本方案标记 **UNVERIFIED**；请提供 URL，并在修复后重录 |

### 6.2 发布前必须修的 3 个“数字不可信”问题

1. **PHP 评测集有坏 fixture**：`build_php_humaneval_offline.py` 生成的 `D:\Python\Agent\Date\dataset_php_humaneval.json` 中：
   - `PHP_04_intersperse` 的 `test_code` 含 `intersperse(, 8)`（`:24-25` 对应 seed `:65,69-70`）→ `php -l` 直接失败；
   - `PHP_09_binary_search` 含 `binary_search(, 3)`（`:49-50` 对应 seed `:137-143`）→ 同上；
   - `PHP_02_below_zero` 的测试用 `below_zero()` 调用（seed `:40-44`），但函数签名要求 `array $operations` → `ArgumentCountError`。
   **后果：10 题最多只能过 7 题 = 上限 70%。** 如果对外说过 PHP pass@1 ≥90%，必须撤回或说明用的不是这套 fixture。
2. **Python 评测污染（train/test 同源）**：`benchmark_model_suite.py:111-118` 与 `benchmark_developer_7b_full.py:88-93` 直接加载 `dataset_developer_sft.json` / `dataset_tester_sft.json`，而这两个文件正是 `refresh_all_clean_specialists.py:47-80` 的训练数据 → **pass@1 是记忆而非泛化**。必须切出 hold-out（按 task_id hash，20%，评测前冻结），或换公开集（HumanEval/MBPP 的 Python 子集）。
3. **样本量太小且无 seeds**：Python 20 题、PHP 10 题、无重复采样；`benchmark_model_suite.py:152` 取 `min(20, len)` 且按索引对齐 dev/test（`:159-164`），数据集顺序一变就错配。发布要求：**N ≥ 50，≥3 seeds，按 task_id 对齐，结果 JSON 落盘**。

### 6.3 发布清单（建议目录 `llm/` 或独立 repo `mas-coder-7b`）

```text
llm/
├── README.md                 # 一页：模型、数据、评测表、复现命令、许可证
├── REPRODUCE.md              # GPU/驱动/CUDA/Python/包版本（TRL 0.24.0、transformers 5.16.1、
│                             #   torch 2.13.0、peft 0.20.0、unsloth；以及 pip freeze）
├── serving/
│   ├── mas_service.py        # 由作者清理后发布：MAS_LLM_HOME 环境变量、host/port/auth 可配
│   └── client_example.py     # 调 /v1/models、/v1/chat/completions 的最小示例
├── training/
│   ├── refresh_all_clean_specialists.py   # 真实用于当前权重的脚本（r=32/alpha=32/dropout=0）
│   ├── train_developer_oss.py             # 可选（旧 v2 流程）
│   └── requirements-train.txt
├── data/
│   ├── dataset_developer_sft.json (164)
│   ├── dataset_tester_sft.json (164)
│   ├── dataset_sft_v2.json (54)
│   ├── dataset_architect_sft.json (20)
│   ├── dataset_auditor_sft.json (15)
│   ├── dataset_php_humaneval.json (10, 修好 fixture 后)
│   └── LICENSE-DATA.md        # 来源/许可证（Magicoder 等）
├── eval/
│   ├── benchmark_python.py    # 参数化路径、task_id 对齐、hold-out、3 seeds
│   ├── benchmark_php.py       # 修 fixture、N≥50（可扩到 50 题）、php -l + assert
│   └── results/2026-11-XX.json
└── MODEL_CARDS/               # 5 个 LoRA 的完整模型卡（基座、数据、超参、评测、局限、许可证）
```

**清理点**（发布前逐条打勾）：
- 把 `mas_service.py:26-33` 的 `/mnt/d/...` 改为 `MAS_LLM_HOME`（默认当前目录），adapter 目录名不变。
- `mas_service.py:281` 的 host/port 改环境变量；默认 `127.0.0.1:8000`，不要 `0.0.0.0` 裸奔。
- 删除/标注 `serve_adapters.py` 为 legacy（修两个 bug 或直接删）。
- 重写 5 个 adapter README（当前 `[More Information Needed]`）；`outputs/*/README.md` 的 `model="None"` 修掉。
- 训练脚本统一到 `refresh_all_clean_specialists.py`；根 `train_specialist.py` 注明“旧方案，未用于当前权重”或删除。
- 评测加 `--holdout`、`--seeds`、`--out results.json`；输出基线模型与 LoRA 两组数字。
- 数据来源/许可证写清；若数据含公司内部代码，脱敏或只发布生成脚本。

### 6.4 权重是否公开：三种方案与取舍

| 方案 | 成本 | 优点 | 风险 |
|---|---|---|---|
| **A. 公开 5 个 LoRA（HF Hub，~1.6GB）** | 0.5–1 人日上传 + 模型卡 | 可复现性最强；面试可直接给链接；仓库小 | 需确认 DeepSeek-Coder-6.7B 基座许可证是否允许再分发衍生权重；数据许可证；可能含公司数据 |
| B. 只公开 merged 13GB | 1–2 人日 | 开箱即用 | 体积大、下载慢；许可证同上；不易做增量 |
| C. 不公开权重，只公开脚本+数据+评测+基座评测 | 0.5 人日 | 零许可证风险；仍能复现“基座 vs 论文数字” | LoRA 效果无法被第三方验证，只能看作者录屏/结果 JSON |
| D. 私有 + 申请制 | 0.2 人日 | 折中 | 面试官不会申请；展示价值低 |

**推荐**：先做 C（脚本/数据/评测/模型卡），同时核查许可证；若允许则升级到 A。**不要**在未确认许可证前上传；**不要**公开含公司数据的 adapter。模型卡里明确写“base model license: 见 HF；adapter weights: 同一许可证 / 私有”。

### 6.5 “90%”的写法模板（强制）

- ✅ 正确：“在自建 PHP 修复集（N=50，3 seeds，2026-11-XX，RTX 4060 8G，mas-fixer）上，修复后测试通过率 **X%**（95% CI ±Y）。‘达到大模型 90% 能力’是设计目标，尚未验证。”
- ❌ 错误：“达到大模型 90% 能力”“90% 精确度，业界领先”“production-grade”。
- 任何对外数字必须满足：数据集/N/seeds/日期/模型版本/硬件六要素齐全，且能从 `results.json` 复算。

---

## 7. 风险与待作者确认

| # | 风险/问题 | 影响 | 建议 |
|---|---|---|---|
| R1 | 作者称“90% 是实测”，但本机评测脚本存在 fixture 坏、train/test 污染、样本 10/20 题三个问题 | 对外数字可能经不起复核 | 先提供原始结果与数据集；按 6.2 重跑；达不到就改口径 |
| R2 | 基座/数据/公司代码许可证不明 | 权重不能公开 | 法务/来源核查，默认选 C |
| R3 | 8G 显存 + 2048 上下文 + 5 LoRA 的预算需实测 | 预算层阈值拍脑袋会误杀 | 按 1.3-P2 校准，并把测量方法写进 `docs/BENCHMARK.md` |
| R4 | SQLite 首次使用（WAL/线程/迁移） | 数据损坏或 `database is locked` | 按 3.3 的 10 条坑 + 并发测试，先写测试再接 Web |
| R5 | 删除 382 行死代码可能误删仍被引用的函数 | 回归 | 先 `grep` 全仓库引用；删后跑 60 测试 + e2e stub |
| R6 | 无限期路线导致 drift（`plan_v1.md:13` 的警告） | 半年后仍在改基础设施 | 每阶段硬性验收 + 退出条件；没有数字不开下一阶段 |
| R7 | 录屏/公开链接未在本地找到 | 作品集证据缺一环 | 提供 URL；修完评测后重录 |

---

## 附录 A：合并后的“改动顺序”清单（可直接排期）

| 顺序 | 动作 | 依赖 | 人日 |
|---|---|---|---|
| 1 | 合并未提交改动（含 1.3 的 4 个修复） | — | 1–1.5 |
| 2 | 删除 MCP 死代码 + README/手册降级（第 2 节） | 1 | 1.2–2.2 |
| 3 | SQLite 存储 + 事件表（第 3 节） | 1 | 2.5–4.25 |
| 4 | 棕地定位 + diff + 测试环境 + Verifier（Phase B） | 1,3 | 8–12 |
| 5 | eval / MVE（Phase C） | 2,3,4 | 10–15 |
| 6 | RSI/skill pool（Phase D） | 4,5 | 15–25 |
| 7 | 7B 资产发布 + 作品集（Phase E） | 3,5 | 5–8 |

## 附录 B：本方案用到的证据

- 主 checkout 未提交改动：`git -C D:\Python\Agent\company-ai-toolkit status --porcelain`（3 改 + 5 新增）；`git diff` 全文；`git diff --stat`。
- 合并后测试：主 checkout HEAD 快照 + 覆盖改动 → `pytest -q -p no:cacheprovider` = **60 passed, 7.22s**；`ruff check` 新文件 = All checks passed。
- 预算实测：`arch/probes/probe_budget.py` → 默认 `prompt_limit=388`；当前 SELF_HEALING prompt ≈570 token（超）；`build_fix_prompt` 切片 ≈343 token（过）。
- 7B 资产：`mas_service.py`、`serve_adapters.py`、5 个 `adapter_config.json`（r=32/alpha=32/dropout=0）、`refresh_all_clean_specialists.py`、5 个 eval 脚本、`D:\Python\Agent\Date\*.json` 计数（164/164/54/20/15/10）。
- PHP fixture 缺陷：`dataset_php_humaneval.json` 中 `PHP_04_intersperse`、`PHP_09_binary_search` 含 `(,`；`PHP_02_below_zero` 调用缺参；上限 7/10。
- 训练/评测污染：`benchmark_model_suite.py:111-118` 与 `refresh_all_clean_specialists.py:47-80` 使用同一对数据文件。
