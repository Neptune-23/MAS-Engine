# MAS-Engine 求职展示与仓库健康审查报告

> **审查人**：reviewer（体检小组·求职展示与仓库健康）
> **审查时间**：2026-11-08（Asia/Shanghai）
> **仓库**：`D:\Python\Agent\company-ai-toolkit\.agents\worktrees\dsh-d105fa3d-5e97`（HEAD `592f2d5`，分支 `dsh-d105fa3d-5e97`，与 `origin/main` 同 commit）
> **远端**：https://github.com/Neptune-23/MAS-Engine （GitHub API 快照时间 2026-11-08）
> **方法**：README/docs/配置逐行阅读；`git log --oneline --all`、`git log --stat -10`；全仓 secrets 关键词扫描（含全部历史 `git log -p`）；GitHub REST API（repo / releases）；与 tester 的 `verify/EVIDENCE.md`（2026-11-08 15:24-15:32）交叉；本人不执行 pytest/不启动服务（只读约束），运行侧引用 tester 日志。
> **只读声明**：仓库零改动（`git status --short` 全程为空）。本报告位于 `.gitignore` 已覆盖的 `workspaces/` 下。
> **证据标记**：**[F]** = 事实，附 `file:line` 或命令/URL 输出；**[J]** = 主观判断/建议，供组长裁决。
> **样本局限**：仅 1 个 reviewer 的招聘方视角；GitHub 指标为单时点快照；GitHub 页面渲染效果由 Markdown 源码按 CommonMark 推断（未截图）。

---

## 0. 一页结论（TL;DR）

**当前拿出去展示的感知评分：4/10。** 项目有真实内核、有 UI、有单测，但 README 把"可验证能力"藏起来了，同时暴露了"看起来很美但站不住"的硬伤。

**先给项目平反（依据 tester 定稿的 EVIDENCE）**：pytest **17 collected / 17 passed**（6.76s，exit 0；无 DB 复跑同样 17/17）、`ruff check` **All checks passed**、30/30 模块可导入、MCP stdio 握手成功且暴露 **5 个工具**、RSI 快车道实测 **0.048ms** 命中。项目是能装、能跑、能测的；问题主要出在展示层与未兑现的宣传口径。

**最伤可信度的 3 个问题（按伤害排序）**

1. **README 把"反奖励作弊（Anti-Reward Hacking）"列为六项核心能力之一，但产品代码里不存在该实现**。全仓唯一实现是 `tests/test_anti_reward_hacking.py:9-28` 里测试文件自己定义的函数，测试自己测自己 [F]。面试官只要问一句"这个 detector 在哪个模块？"就会翻车。
2. **README 后半屏在 GitHub 上是坏的**：`README.md:40` 开了代码围栏却全程没有闭合，按 CommonMark 规则 L40 之后（Quick Start、测试说明）全部被渲染成一个灰色代码块；且"Quick Start"（L55）与"Test Suite Overview"（L83）没有 `##`，导航里不存在 [F]。招聘方第一次照着做就卡住。
3. **命名/版本/数字系统性漂移**：README 叫 `Company AI Toolkit (MAS-Engine)`（L1）、`FastMCP("Company Dev Toolkit")`（`mcp_server/server.py:59`）、包名 `mas-engine`、远端 `MAS-Engine`、标签 `v1.0.0/v1.1.0/独立模式`、`pyproject.toml:8` 却是 `0.2.0`；测试数有 16/10/17 三个版本、工具数发布页写 16 实际 5、状态机写 7 阶实际 8+1、token 降噪 85%/90%/96.5% 三套数字、HTTP 端口 8000/8001 两套 [F]。工程面试官对"数字对不上"极度敏感。

**投入产出比最高的 3 个修复（详见第 6 节）**

1. **重写 README 首屏 + 修 Markdown + 用真实结构树和真实数字**（≈0.5 人日）：这是招聘方 30 秒内唯一会看的东西。
2. **删掉未实现的反作弊声明（或立即接入实现）+ 统一所有数字**（≈0.25 人日删 / 1.5 人日实现）：消除"虚假宣传"型风险。
3. **补 CI + 用现成的 `--ui` 工作台录 60 秒 GIF + 真实 tokenizer 降噪表**（≈1.5-2 人日）：把"我觉得很强"变成"点开就能验证"。

**一句话反差**：仓库里其实有 `--ui` 本地可视化自愈工作台（FastAPI + 上传 Zip + 自愈 diff + 数据导出，`mcp_server/web_server.py:558`），但 README 一个字都没提；旧版 README（v1.1.0 tag）曾有徽章、架构图、使用手册链接和 pytest 输出片段，改名提交 `11fe6df` 把它们删了 [F]。**现在的 README 比历史版本更弱。**

---

## 1. 30 秒招聘方视角：首屏是否讲清"是什么 / 为什么强 / 怎么验证"

### 1.1 首屏元素清单

GitHub 首屏 ≈ 仓库名 + About 描述 + README 前 1.5 屏（约 20-25 行）。

| 招聘方想知道的 | 首屏有没有 | 证据 | 判断 |
| --- | --- | --- | --- |
| 这是什么 | 半有 | `README.md:1` 标题 `# Company AI Toolkit (MAS-Engine)`；`README.md:3` 一句话定位 | 名字自相矛盾；定位是形容词堆砌 |
| 解决什么问题 | 无 | 全文没有"痛点/场景/对比"段；`grep 'http\|docs/\|LICENSE\|\]('` 在 README 命中 0 链接 | 招聘方不知道它和 Cursor/Claude Code/Aider 的差别 |
| 为什么强 | 有 6 条 | `README.md:11-34` 六个 feature 小节 | 全是形容词+机制名，无一个数字/截图/复现命令 |
| 怎么验证 | **无** | 首屏无 badge、无 demo 链接、无截图/GIF、无 quickstart 输出；Quick Start 本身被 L40 未闭合围栏吞掉 | **0.5/5 分**，这是最大短板 |
| 谁做的、怎么联系 | 无 | README 无作者/联系方式/License 段 | 求职仓库反而看不到"人" |
| 工程成熟度信号 | 无 | 无 CI badge、无 stars/forks 背书（当前 2 stars / 0 forks）、无 release 资产 | 只有"production-grade"自我宣称 |

### 1.2 逐段点评

| 行号 | 内容 | 招聘方实际反应 [J] | 问题（事实） | 改法 |
| --- | --- | --- | --- | --- |
| L1 | `# Company AI Toolkit (MAS-Engine)` | "到底叫什么？" | 标题含已废弃名 `Company AI Toolkit`，与 GitHub 仓库名 `MAS-Engine` 冲突 [F] | 只留 `# MAS-Engine`；副标题一句人话 |
| L3 | `A production-grade, self-evolving autonomous coding agent kernel and MCP toolchain service engineered for enterprise development workflows.` | "这套词我见过一百遍" | `production-grade`/`enterprise` 无任何证据支撑；无版本/部署/CI/监控 [J] | 改成"做什么 + 给谁 + 一个可量化结果"，例如：`A deterministic coding-agent kernel that repairs failing projects via FSM + AST slicing, with 0-token replay for known errors.` |
| L7-9 | Architecture & Key Features 引导段 | 读到这里会继续看 | 只有一句"MCP + FSM + action chunk"；无架构图 | 放 mermaid/ASCII 架构图（旧 README 有，被删了，见 §3.6） |
| L11-13 | Adapters（Python/PHP、AST、运行时探测） | "两个语言也算 multi-language？" | Python 用 `ast`（`adapters/python_adapter.py:1`），PHP 只 `import re`（`adapters/php_adapter.py:2`），**PHP 的 AST 声明不成立** [F] | 改为"Python AST + PHP 正则/语法门禁"，或补 PHP AST |
| L15-17 | ActionChunk & Runner | 可理解 | 代码/测试存在（`kernel/chunk.py`、`kernel/runner.py`、`tests/test_kernel_chunk.py`）[F] | 保留，加 1 个 10 行代码示例 |
| L19-22 | FSM + 熔断 + **Anti-Reward Hacking** | "这个有点东西"→ 一旦追问就崩 | 反作弊无产品实现，仅测试内自造函数 [F]；状态数 9 个（`mcp_server/state_machine.py:32-40`）与"7 阶"不符 | 删掉反作弊 bullet，或补实现并给出模块路径 |
| L24-26 | AST Code Slicer + **Benchmarked Token Reduction** | "benchmark 在哪？" | slicer 真实（`tools/analysis_tools.py`）；"token 降噪"实为**行数占比**（`tools/analysis_tools.py:314`），不是 tokenizer 计数；数字 85%/90%/96.5% 三套 [F] | 用 tiktoken 实测出 1 张表，数字只留一套 |
| L28-30 | RSI 0-Token 自愈 + 在线技能合成 | 这是项目最独特的卖点 | 代码存在（`kernel/evolution/*`），单测覆盖 [F]；但"sub-second"无测量、无示例技能随仓库提供（`kernel/skills/` 只有 `.gitkeep`） | 补一个 `auto_skill_*.py` 示例 + 一次 hit 日志 |
| L32-34 | Telemetry + SFT/DPO 飞轮 | "能产数据集，不错" | 代码存在；仓库内 `dataset_sft_team.json`/`dataset_dpo_team.json` 均只有 2 字节 `[]`（GitHub 上可见）[F]；设备指纹采集 MAC/IP/hostname（`utils/telemetry.py:63-82`）对"企业级"叙事是负资产 [J] | 删除 2B 数据集；把指纹改为可选/脱敏说明 |
| L38-52 | Project Structure | "结构挺清晰"→ 对照仓库发现是假的 | 列出 `mcp-server/`、`state_machine/`、`telemetry/` 三个**不存在的目录**；漏了 `config/ data/ docs/ references/ scripts/ utils/` 等 6 个真实目录 [F] | 由 `tree -L 2` 生成真实结构并说明每个目录职责 |
| L52 | `Comprehensive test suite (16 automated tests)` | 数字记一下 | pytest 实测 **17 collected / 17 passed**（`verify/pytest.log`，6.76s）；`docs/USER_MANUAL.md:206` 又写"10 项" [F] | 改成"17 tests / 9 个测试文件"并用真实输出替换 |
| L55-80 | Quick Start | **整段被渲染成代码块，招聘方直接跳过** | `README.md:40` 的 ```` ``` ```` 未闭合（全文件仅 1 个围栏标记）；L59/L72 用裸文本 `Bash` 而非 ```` ```bash ````；L55 无 `##` [F] | 闭合围栏、补 heading、每步给"预期输出" |
| L83-100 | Test Suite Overview | 同上被吞 | `L83` 无 `##`；列了 8 个测试文件，实际 9 个（漏 `test_smoke.py`）[F] | 改为 `pytest` 实际输出贴图/代码块 + CI 链接 |

### 1.3 招聘方"5 分钟实验"模拟 [J]

1. `git clone` → 打开 README，**首屏没有截图/GIF/badge**，只看到营销形容词 → 期望值下降。
2. 往下滚，从 L40 开始变成一大块等宽灰字（未闭合围栏），Quick Start 不可读 → 一半人会在这里关页面。
3. 真照着做：`pip install -r requirements.txt`（内容是 `-e .[dev]`，`requirements.txt:1`）可装上，但 EVIDENCE 实测 **221.7s / 77 个包**，且 `fastmcp` 解析到 **4.1.6**（约束 `>=2.0.0,<5.0.0`）；`ruff check` 全绿、`pytest -v` **17 passed**（`verify/EVIDENCE.md` §1.3、`verify/ruff.log`、`verify/pytest.log`）[F]。这一步其实能过，但 README 没写预期输出与耗时，招聘方不知道算不算成功，也没提示要等 3-4 分钟。
4. `python mcp_server/server.py` 启动的是 stdio MCP 服务（`mcp_server/server.py:1129-1130`），招聘方在普通终端里看不到任何输出、也不会自己写 Cursor/Cline 配置 → 会认为"跑不起来"。
5. 仓库里其实有 `--ui`（`mcp_server/server.py:146` → `launch_web_ui()`，`mcp_server/web_server.py:558`，默认 `http://127.0.0.1:5173`），但 README/USER_MANUAL 都没写 [F]。**最佳 demo 入口被藏起来了。**

**结论 [J]**：首屏"是什么"3/10、"为什么强"4/10、"怎么验证"1/10。不是能力问题，是**展示层把证据全弄丢了**。

---

## 2. README 声明可信度审计

### 2.1 逐条判定

| # | README 声明（行号） | 判定 | 证据 | 处置建议 |
| --- | --- | --- | --- | --- |
| 1 | `production-grade ... enterprise development workflows`（L3） | **营销词过度** | 无 CI、无部署文档、无版本策略、无监控；Docker 默认命令是 `pytest`（`Dockerfile:33`、`docker-compose.yml:22`）；唯一发布是 2 个 stale tag | 删除或改为"research/prototype、可本地运行" |
| 2 | `Multi-Language AST Support ... Python and PHP`（L12） | **部分可验证** | Python adapter 用 `ast`（`adapters/python_adapter.py:1,26`）；PHP adapter 仅 `import re`（`adapters/php_adapter.py:2,93`） | 改为"Python(AST) / PHP(正则+语法门禁)" |
| 3 | `Syntax Validation & Sanitization`（L13） | **可验证** | `adapters/python_adapter.py:13`、`adapters/php_adapter.py:93`；`tests/test_adapters.py` | 保留，补一句"语法门禁拦截后不落盘" |
| 4 | `ActionChunk / ActionPrimitive`（L16） | **可验证** | `kernel/chunk.py`、`kernel/runner.py`、`tests/test_kernel_chunk.py` [F] | 保留，加最小代码示例 |
| 5 | `Continuous Execution with Barriers`（L17） | **可验证**（实现层） | `ChunkStatus.BARRIER_TRIGGERED`（`kernel/chunk.py:15`）、动态门禁（`kernel/runner.py:26-30`）、测试 `tests/test_kernel_chunk.py:44` [F] | 保留，加一段 barrier 触发示例 |
| 6 | `Explicit Transition Whitelist`（L20） | **可验证** | `ALLOWED_TRANSITIONS`（`mcp_server/state_machine.py:255-290`）、`can_transition_to`（L253） | 保留，注明 8+1 状态而非"7 阶" |
| 7 | `TTL Cache & Healing Circuit Breaker`（L21） | **可验证** | `mcp_server/state_machine.py` + `tests/test_state_machine.py:51`（3 次熔断 → `HUMAN_INTERRUPT`） | 保留 |
| 8 | **`Anti-Reward Hacking Detection`**（L22） | **无法验证 / 等同不实** | 全仓代码检索 `is_test_assertion_tampering`/`reward hacking`，唯一实现位于测试文件自身（`tests/test_anti_reward_hacking.py:9-28`）；`mcp_server/`、`tools/`、`kernel/`、`utils/` 无任何对应生产代码 [F]；EVIDENCE 也确认该文件只收集 1 个"自证"测试（`verify/EVIDENCE.md:253`） | **优先级最高**：删除该条，或把 detector 移入 `utils/security.py` 并接入 Fixer 写盘前校验 + 新增独立测试 |
| 9 | `AST-Guided Code Slicer / Precision Context`（L24-25） | **可验证** | `tools/analysis_tools.py:254-327`；`tests/test_code_slicer.py:13`；tester 独立探针复现 99.6%（`verify/token_probe.log`）[F] | 保留 |
| 10 | `Benchmarked Token Reduction ... Drastically`（L26） | **营销词过度 + 指标偷换** | `token_saving_percent` = `1 - 切片行数/总行数`（`tools/analysis_tools.py:314`，`adapters/python_adapter.py:128`），并非 token 计数；测试断言 `>=85%` 跑在 99% 填充代码的合成文件上（`tests/test_code_slicer.py:54-75`）[F] | 用 `tiktoken` 对真实文件测，输出"全文件 tokens / 切片 tokens / 降幅"，删掉 85/90/96.5 混用 |
| 11 | `RSI ... 0-Token Fast-Path`（L29） | **可验证（已核）** | `EvolvedSkillRegistry.try_fast_path_fix`（`kernel/evolution/registry.py:44-64`）；`tests/test_evolution.py:55-91`；tester 实测命中 **0.048ms**、无 LLM/网络（`verify/rsi.log:3-5`）[F] | 保留；把"sub-second"换成实测 0.048ms，并声明"仅命中已挖掘签名时生效" |
| 12 | `Online Trajectory Mining & Skill Synthesis`（L30） | **可验证（单元级）** | `kernel/evolution/miner.py`、`synthesizer.py`；server 在自愈后热加载（`mcp_server/server.py:622`）[F] | 保留；注意合成代码会被 `importlib` 执行（见 §3.9 风险） |
| 13 | `Telemetry ... device fingerprints`（L33） | **事实存在 + 叙事风险** | `utils/telemetry.py:63-82` 采集 hostname/MAC/local_ip/machine_uuid，哈希成 device_id | 企业叙事里改为"匿名会话 ID"，或明确 opt-in 与脱敏 |
| 14 | `Automated SFT & DPO Dataset Export`（L34） | **代码可验证，产物为空** | 导出函数存在（`utils/trajectory_logger.py`）；仓库内 `dataset_sft_team.json`、`dataset_dpo_team.json` 均为 **2 字节 `[]`**（`git ls-files` 确认已跟踪）[F] | 删除这两个文件；给出一次真实导出的样例（脱敏 3 条） |
| 15 | `Project Structure`（L40-52） | **不实** | 见 §1.2：3 个目录不存在、6 个真实目录缺失 | 用真实 tree 替换 |
| 16 | `16 automated tests`（L52） | **数字错误（已核）** | pytest 实测 17 collected / 17 passed（`verify/pytest_collect.log:23`、`verify/pytest.log:26`）；`docs/USER_MANUAL.md:206/210` 写"10 项"；README 测试清单只列 8 个文件 [F] | 改成"17 tests / 9 个测试文件" |
| 17 | `Python 3.11+ (tested on Python 3.13)`（L57） | **部分可验证** | EVIDENCE 在 Python **3.14.7** 上安装成功且 17/17 通过；但 3.13/3.11 本身未在 CI 验证；口径仍有 `pyproject.toml:11` `>=3.10`、`Dockerfile:1` 3.11、`docs/USER_MANUAL.md:32` 3.10+ 三套 [F] | 统一口径 + CI 矩阵覆盖，写"tested on 3.10–3.12" |
| 18 | `maintains 100% pass rates`（L84） | **可验证（已核 17/17）** | `verify/pytest.log:26`：`17 passed, 2 warnings in 6.76s`，exit 0；warnings 来自 `web_server.py:37` 的 `on_event` 弃用；反作弊测试仍是"自证"，通过不代表该能力存在；无 CI 固化 | 保留"17/17 passed"但补 CI 绿勾；去掉形容词；修 `on_event` 弃用 |

### 2.2 与 tester `verify/EVIDENCE.md` 的交叉

`EVIDENCE.md` 已于 2026-11-08 15:32 定稿（456 行，task-3），本报告已按它回填 [F]：

| 本报告判断 | EVIDENCE 结论 | 交叉结果 |
| --- | --- | --- |
| README 说 16 tests、手册说 10 | EVIDENCE §0 #6 / §3.2：实际 **17 collected / 17 passed**，9 个测试文件 | 两个文档数字都错（EVIDENCE 判 FAIL） |
| "100% pass rates" | EVIDENCE §0 #7：17/17，且 DB 不可用（3307）复跑仍 17/17 | 成立；但仍无 CI 固化，且反作弊测试是自证 |
| 反作弊声明无产品实现 | EVIDENCE 未单列该项；其 §3.2 证实 `test_anti_reward_hacking.py` 只有 1 个自证测试 | 本报告静态结论保持：宣传与实现不符 |
| token 降噪是行数比非 tokenizer | EVIDENCE §0 #8 / §6.4：99.6%，行数口径，`benchmark_complex_tasks.py` 是自愈通过率脚本、不是 token 基准 | 确认"指标偷换"；README 把两者混为一谈 |
| benchmark 开箱不可跑 | EVIDENCE §6.2：`127.0.0.1:8000` 无服务，exit 1（3.6s），需本地 OpenAI 兼容推理服务 | 确认 |
| RSI 0-token 可验证 | EVIDENCE §6.3：加载 10.97ms、命中 **0.048ms**、无 LLM/网络 | 确认，建议写进 README |
| 2 字节空数据集 | EVIDENCE §6.5：HEAD 中亦为 `[]`；`data/telemetry/` 只有 `.gitkeep` | 确认 |
| `pip install -r requirements.txt` 可装 | EVIDENCE §1.3：`pip install -e ".[dev]"` exit 0，但 **221.7s / 77 个包**，`fastmcp` 实际解析 **4.1.6** | 能装但慢；README 未写耗时/版本漂移风险 |
| Python 3.11+ 声明 | EVIDENCE §6：在 3.14.7 上装/测全过；3.10/3.11/3.13 未验证 | 声明偏保守而非错误 |
| Docker / `--http` / 端到端 Agent | EVIDENCE §10：Docker 未安装（UNVERIFIED）、`--http` 未验证、真实自愈链路需本地 LLM 未验证 | 这三项仍是"无法证明"项 |
| 结构图路径/模块不对 | EVIDENCE §6：`mcp-server/`、`state_machine/`、`telemetry/`、`kernel/evolution.py` 均与代码不符（判 FAIL） | 确认 |

- EVIDENCE 额外提供、对本报告有用的环境事实：安装耗时 221.7s、FastMCP 4.1.6 启动会外呼 pypi.org 做版本检查（离线可能变慢）、serverInfo 显示 `Company Dev Toolkit` 且版本是 FastMCP 的 4.1.6 而非 `mas-engine 0.2.0`、stderr 的 "stdout redirected to stderr" 提示与实际行为不符 [F]（`verify/EVIDENCE.md` §1.3/§5）。
- 至此本报告 §2.1 的 #16/#18 已从"待交叉"转为"已核"；#8 仍以本报告静态结论为准。

---

## 3. 仓库卫生清单

### 3.1 命名漂移（最刺眼）

| 位置 | 当前值 | 应统一为 | 证据 |
| --- | --- | --- | --- |
| README 标题 | `Company AI Toolkit (MAS-Engine)` | `MAS-Engine` | `README.md:1` [F] |
| README 结构树根 | `company-ai-toolkit/` | `MAS-Engine/` | `README.md:41` [F] |
| MCP 服务名 | `FastMCP("Company Dev Toolkit")` | `MAS-Engine` | `mcp_server/server.py:59` [F] |
| Python 包名 | `mas-engine` | 保留 | `pyproject.toml:7`、`pyproject.toml:36` [F] |
| 本地/工作树目录名 | `company-ai-toolkit`（`.agents/worktrees/dsh-…`） | 与项目名一致 | 当前工作目录路径 [F]；招聘方看不到，但说明迁移未完成 |
| 文档 clone URL | `https://github.com/Neptune-23/mas-engine.git`（小写） | 与远端一致 | `docs/USER_MANUAL.md:28-29` [F] |
| Git tag | `v1.0.0`、`v1.1.0`、`独立模式` | 语义化版本，中文 tag 改英文 | `git tag -l` [F] |
| 远端 About | `...progressive tool discovery...` | 与实际 5 个工具一致的描述 | GitHub API `description` [F]；`progressive` 代码已在 `27a5c82` 删除 |

**影响 [J]**：同一个项目 4 个名字（MAS-Engine / Company AI Toolkit / Company Dev Toolkit / company-ai-toolkit），面试官第一反应是"改名没改干净 = 工程习惯差"，并且会怀疑 README 是 AI 生成后未校对。

### 3.2 LICENSE 与 pyproject 元数据一致性

| 项 | 现状 | 问题 | 证据 |
| --- | --- | --- | --- |
| License 声明 | MIT（`LICENSE` 全文） | GitHub 识别为 MIT，OK | GitHub API `license.spdx_id=MIT` [F] |
| pyproject license | `license = { text = "MIT" }` | 新 setuptools 已转向 PEP 639 的 SPDX 字符串写法，table 形式不推荐；未声明 `license-files`，LICENSE 文件未与包元数据关联 | `pyproject.toml:12` [F] |
| 版本 | `0.2.0` | 与 tag `v1.0.0/v1.1.0`、提交 `d213b8b` 的 "v0.3.0" 三处冲突；tester `install.log` 构建出的 wheel 是 `mas_engine-0.2.0` | `pyproject.toml:8`、`git tag`、`git log` [F] |
| 作者 | `Li Tianhao <yinl50175@gmail.com>` | 与 git 提交邮箱 `2312884104@qq.com`、LICENSE 的 `Neptune23` 三套身份 | `pyproject.toml:13-15`、`git log --format='%an <%ae>'` [F] |
| Python 版本 | `requires-python = ">=3.10"` | README 3.11+、Docker 3.11、手册 3.10+ | `pyproject.toml:11`、`README.md:57`、`Dockerfile:1`、`docs/USER_MANUAL.md:32` [F] |
| 缺失字段 | 无 `project.urls`、`classifiers`、`keywords`、`license-files` | 招聘方看 PyPI/元数据时缺信息；不能一键跳到 GitHub | `pyproject.toml` 全文 [F] |
| 打包数据 | `references/`、`docs/` 未进 package-data | `pip install` 后运行可能读不到 `references/diagnostic_rules.json`（`config/settings.py:43` 指向 `assets/templates`，该目录不存在） | `pyproject.toml:38-40`、`config/settings.py:42-43` [F] |

### 3.3 `.gitignore` 健康度

| 行 | 内容 | 判断 | 证据 |
| --- | --- | --- | --- |
| L43 | `dataset_*_team.json` | **无效规则**：这两个文件已被跟踪（`git ls-files` 命中），ignore 对已跟踪文件无效 | `.gitignore:43`、`git ls-files` [F] |
| L20 | `mcp-server/venv/` | 旧命名残留（真实目录是 `mcp_server/`）；`venv/` 已在 L19 覆盖 | `.gitignore:20` [F] |
| L7 | `!.env.example` | 白名单指向一个**不存在**的文件；README/手册都要求用户建 `.env`，却没有模板 | `.gitignore:7`、`Test-Path .env.example` = False [F] |
| L42/45 | `!data/telemetry/.gitkeep`、`!trajectories/.gitkeep` | `data/telemetry/.gitkeep` 存在；`trajectories/.gitkeep` 从未提交（目录都不存在） | `git ls-files`、`Test-Path` [F] |
| — | `dataset_sft.json` / `dataset_dpo.json` | 未 ignore：照 `docs/USER_MANUAL.md:185` 跑数据飞轮会在仓库根生成未跟踪文件，弄脏工作区 | `git ls-files`、手册命令 [F] |
| L33 | `workspaces/*` + `!.gitkeep` | 正常，本次审查 scratch 因此不污染 git status | `.gitignore:33-34` [F] |

### 3.4 空文件 / 2 字节数据集

| 文件 | 大小 | 内容 | 说明 |
| --- | --- | --- | --- |
| `dataset_sft_team.json` | 2 B | `[]` | **已跟踪**，GitHub 上点开可见空数组 | 
| `dataset_dpo_team.json` | 2 B | `[]` | 同上 |
| `data/telemetry/.gitkeep`、`kernel/skills/.gitkeep`、`workspaces/.gitkeep` | 0 B | 空 | 合理 |
| `kernel/__init__.py`、`mcp_server/__init__.py`、`tests/__init__.py` | 0 B | 空 | 合理 |

**判断 [J]**：2 字节数据集是"承诺了数据飞轮但仓库里啥都没有"的物证，招聘方点开一次就会记住。**立即删除**（保留生成脚本与脱敏样例即可）。

### 3.5 工程门禁 / CI / 展示资产

| 项 | 状态 | 证据 |
| --- | --- | --- |
| `.github/`（CI、issue 模板、PR 模板） | **不存在** | `Test-Path .github` = False [F] |
| CI badge | **不存在**（README 全文 0 链接、0 徽章） | `Select-String -Path README.md -Pattern 'http\|docs/\|LICENSE\|\]\('` 0 命中 [F] |
| pre-commit / Makefile / nox / tox | 不存在 | `Test-Path` 全 False [F] |
| 测试 | 9 个文件；pytest 实测 17 collected / 17 passed | `verify/pytest_collect.log`、`verify/pytest.log` [F] |
| demo 截图 / GIF / 录屏 | **仓库内 0 个**（`*.png/jpg/gif/webp/svg/mp4` 扫描为空） | 目录扫描 [F] |
| 历史展示资产 | v1.1.0 README 曾有 MIT/Python/MCP 三枚 badge、`16个MCP工具矩阵` 特性表、GitHub user-attachments 的 mermaid 架构图；`11fe6df` 改名时全部删除 | `git show v1.1.0:README.md` [F] |
| 可用 demo 入口 | `--ui` 可视化工作台（FastAPI，上传 Zip → 自愈 → diff/导出），未出现在 README/手册 | `mcp_server/server.py:146`、`mcp_server/web_server.py:558` [F] |
| Docker 展示 | Dockerfile 默认 `CMD ["pytest", "-v"]`、无 `EXPOSE`、无非 root 用户；compose 里跑测试而非服务；README 不提 Docker；tester 本机无 docker，构建结果 UNVERIFIED | `Dockerfile:33`、`docker-compose.yml:22`、EVIDENCE §10 [F] |

### 3.6 commit message 质量与历史噪音

- 总提交 **25 个**，时间跨度 2026-08-11 → 2026-09-19（约 39 天），作者始终 1 人 [F]。
- 语言混用：英文 12 条 / 中文 5 条 / 混合（如 `feat: 增加状态无进展检测和自动重新构建功能`）[F]。
- 低信息量提交：`Update README.md` ×3（`3524dda`、`f78a025`、`391b269`）、`修改了部分文本`（`180fcf0`）[F]。
- 自合并噪音：`Merge branch 'main' of https://github.com/Neptune-23/MAS-Engine` ×2（`02f852e`、`06fb967`）——单人仓库把自己的远端合并回来 [F]。
- 敏感表述进标题：`3ffb28c feat(state_machine): add FIX_APPLY state and update default DB password`，diff 里把默认密码从 `""` 改成 `"0000"` [F]。
- 同日 4 个 fix 提交（2026-09-19：`53b5082` → `66d00cb` → `b46bd59` → `592f2d5`），提交信息从"resolve startup blockers"到"restore stdio stdout pipe"连续 3 次修复同一类问题 [F]；这既说明收尾仓促，也说明作者对"能跑"的执念——可包装成"稳定性迭代"，但当前历史看起来像救火。
- 标签停在 `v1.1.0`（2026-08-19 之后 0 个 release），代码却继续提交到 09-19；`pyproject` 0.2.0 从未 bump [F]。
- 正面：核心提交粒度尚可（`0901f82` action chunk、`6c5b581` RSI 演化、`27a5c82` 瘦身），有 `feat:`/`fix:`/`docs:` 前缀 [F]；被删的 `tools/meta_tools.py` 等 2000+ 行也说明做过减法 [J]。

### 3.7 仓库体积 / 大文件

| 指标 | 值 | 评价 |
| --- | --- | --- |
| 跟踪文件数 | 61 | 轻量 [F] |
| 跟踪总字节 | 251,457 B（≈246 KB） | 无二进制膨胀 [F] |
| Python 文件 / 代码行 | 42 个 / 4,667 行（静态行数） | 对"内核"叙事偏小，但对求职项目足够 [J] |
| 最大文件 | `mcp_server/server.py` 57,819 B | 单文件 1,100+ 行，是该项目最大单体；招聘方会点开看，可能形成"巨函数/难维护"印象 [J] |
| GitHub repo size | 267 KB | 健康 [F] |
| 大文件/二进制 | 无 | 健康 [F] |

### 3.8 secrets 泄露扫描

扫描范围：全部跟踪文件 + **全部历史提交 diff**（`git log --all -p`）。

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 真实 API key（`sk-` 长串、`AKIA…`、`ghp_…`） | **未发现** | 历史扫描仅命中文档占位符 `sk-xxxxxxxxxxxxxxxxxxxxxxxx` [F] |
| `.env` / `*.local.env` 是否曾提交 | **从未提交** | `git log --all --name-only -- '.env'` 空 [F] |
| 硬编码密码 | 有（默认值，非真实凭证）：`config/settings.py:23` `DB_PASSWORD` 默认 `"0000"`；`docs/USER_MANUAL.md:59` 示例 `0000`；`docker-compose.yml:12/29` `secret`；`docker-compose.yml:34` healthcheck 里 `-psecret` | [F] |
| 历史变更 | `3ffb28c` 把默认密码从 `""` 改为 `"0000"` 并写进 commit title | [F] |
| 风险判断 | **无泄露事故**，但有"默认口令 + 明文示例"的坏习惯；若以后接真实 DB 容易踩坑 [J] | — |
| 建议 | 加 `.env.example`（占位符）；`DB_PASSWORD` 无默认值或强制报错；文档去掉 `0000`；补 `SECURITY.md`（低优先级） | [J] |

### 3.9 其他安全隐患（与展示相关，简要）

| 项 | 事实 | 影响 |
| --- | --- | --- |
| RSI 技能热加载 | `EvolvedSkillRegistry.reload_skills()` 用 `importlib` **执行** `kernel/skills/auto_skill_*.py`（`kernel/evolution/registry.py:23-40`） | 挖掘产生的代码在启动时被执行；安全边界需在 README 声明 [J] |
| 路径保护装饰器 | `utils/security.py:30-45` 的禁用列表仍是旧路径 `mcp-server`、`skills`，未覆盖 `kernel/skills`、`data`、`config`；且 `from server import BASE_DIR`（L32）依赖运行路径 | "沙箱隔离"宣传的水分；建议重构后再写进 README [F]+[J] |
| 设备指纹 | MAC/IP/hostname/machine UUID 进入遥测（`utils/telemetry.py:63-82`） | 企业叙事下建议脱敏/opt-in [J] |
| MCP 启动外呼 | FastMCP 4.1.6 启动时会 `GET https://pypi.org/pypi/fastmcp/json` 做版本检查；stderr 的 "stdout redirected to stderr" 提示与实际行为不符（EVIDENCE §5） | 离线/内网环境可能增加启动延迟；提示文案误导 [F]+[J] |

### 3.10 GitHub 侧数据（2026-11-08 快照）

| 指标 | 值 | 说明 |
| --- | --- | --- |
| stars / forks / watchers | **2 / 0 / 2** | 无外部背书；README 不应自称 production-grade [F] |
| open issues / PR / discussions | 0 / 0 / 0 | 没有社区信号 [F] |
| topics | `[]` | 错失搜索曝光（如 `mcp`, `coding-agent`, `llm`, `python`）[F] |
| homepage | `""` | 无 demo 站点 [F] |
| created / pushed | 2026-08-11 / **2026-09-19** | 距今约 7 周无推送，与"数月未维护"大体一致 [F] |
| description | `MAS-Engine — MCP-based Multi-Agent System orchestration engine with 7-stage state machine, progressive tool discovery, and self-healing automation.` | `progressive tool discovery` 依赖的元工具模块（`tools/meta_tools.py` 等）已在瘦身提交 `27a5c82` 中删除，当前只有 5 个 `@mcp.tool`（`mcp_server/server.py:75/81/87/93/101`）[F] |
| releases | `v1.1.0`（2026-08-16，body：Rust/Node.js 自动构建）、`v1.0.0`（2026-08-11，body：16 个 MCP 工具、Token 降本 85%、6 角色、MCP 1.11.0、MySQL 5.7+） | 发布说明与当前 code 已脱节（5 工具；adapters 仅 Python/PHP）[F] |

---

## 4. docs/ 结构与质量

### 4.1 现状

- `docs/` 只有 1 个文件：`docs/USER_MANUAL.md`（246 行）[F]。没有 `ARCHITECTURE.md`、`API.md`、`EXAMPLES.md`、`CHANGELOG.md`、`ROADMAP.md`、`SECURITY.md`、`CONTRIBUTING.md` [F]。
- 手册本身是**仓库里质量最高的展示文档**：有目录、安装、两种模型后端、6 个场景（`--create`/`--project`/`AGENTS.md`/MCP 客户端/SFT 数据/自测）、参数速查表、FAQ [F]。作为中文教程，结构完整，编辑质量明显高于 README [J]。

### 4.2 与代码的一致性（逐项）

| 手册内容 | 行号 | 代码事实 | 判断 |
| --- | --- | --- | --- |
| clone `.../mas-engine.git`、`cd mas-engine` | L28-29 | 远端 `MAS-Engine`（大小写不同；GitHub 会 301 但会掉星/收藏） | 不一致，建议改成正确 URL [F] |
| `python mcp-server/server.py`（6 处：`--create`、`--project`、stdio、`--http`） | L107/113/128/134/167/173 | 实际目录是 `mcp_server/`（下划线）；`mcp-server/` **不存在** | **照抄必失败**，这是手册最严重的错误 [F] |
| `--http` 监听 `http://0.0.0.0:8000` | L176 | 代码是 `127.0.0.1:8001`（`mcp_server/server.py:1125-1126`）；且 FastMCP 实际解析到 4.1.6，`sse_app` API 是否兼容未验证（EVIDENCE §10） | 地址与端口都不对，HTTP 模式属"未验证" [F] |
| "全量 10 项单元测试" / "`10 passed` 即 100% 健康" | L206/210 | pytest 实测 **17/17 passed**（`verify/pytest.log`）；README 写 16 | 三个数字不一致 [F] |
| 本地 7B 服务路径 `/mnt/d/Python/Agent/LLM/serve_adapters.py`、5 个 LoRA 适配器 | L77-85 | 该路径/服务不在本仓库，无法复现 | "无法验证"；招聘方会认为文档泄露了作者本机路径 [F] |
| `.env` 模板 `DB_PASSWORD=0000` | L59 | `config/settings.py:23` 同样默认 0000 | 不安全默认值 [F] |
| `AGENTS.md` 项目规范挂载 | L142-156 | 代码支持（`mcp_server/server.py:268-280`） | 一致，是亮点 [F] |
| `--create` / `--project` / `--lang` / `--task` / `--standalone` | L214-223 | argparse 均存在（`mcp_server/server.py:134-149`） | 一致 [F] |
| `test_report.json` 排查 | L243 | 代码会写（`mcp_server/server.py:508/787-799`） | 一致 [F] |
| "7 阶确定性有限状态机" | L3 | 9 个状态常量（`mcp_server/state_machine.py:32-40`），其中 8 个工作态 + `HUMAN_INTERRUPT` | 需改为"8+1"或解释口径 [F] |
| 未提及 `--ui` / Web 工作台 / Docker / `--standalone` 需要 `--task` | — | 均存在于代码（`mcp_server/server.py:146`、`web_server.py:558`、`server.py:180`） | 遗漏最佳 demo [F] |

### 4.3 展示适配性判断 [J]

- **优点**：中文、面向"新手完全上手"，场景脚本化（6 个场景），有 FAQ，适合作为 README 的"深水区"链接。
- **致命伤**：主命令路径错、端口错、测试数错、本机路径泄露、没有 `--ui`、README 不链接它（README 全文 0 链接）。招聘方不会自己去找 `docs/`。
- **建议**：把手册拆成"快速开始（5 分钟，可复制）"+"进阶（MCP 客户端/数据飞轮）"两节；所有命令用 `mcp_server/`；补 `--ui` 场景并放截图；README 首屏放"👉 5 分钟跑通 / 使用手册"两个链接。

---

## 5. 展示策略

### 5.1 README 重构大纲（中英双版要点）

**中文版（主版本，面向国内招聘）——建议 8 节、≤120 行、首屏 20 行内出现 3 个可验证入口：**

```text
# MAS-Engine
> 一句话：用 FSM + AST 切片 + 自愈 + RSI 技能固化，构建可验证、可复现的代码工程智能体内核。
> [CI 徽章] [pytest 17 passed] [Python 3.10–3.12] [MIT] [v0.2.0]

[60 秒 Demo GIF + 一行命令]            ← 首屏必须有
![dashboard](docs/assets/demo.gif)
`python mcp_server/server.py --ui` → 打开 http://127.0.0.1:5173 → 上传 Zip → 自动修复并给出 diff

## 它解决什么问题（4 个痛点，每条 1 行）
- 大文件上下文迷失 → AST 精准切片（tokens -8x%，见下表）
- 死循环烧 token → FSM 熔断 + 最大尝试次数
- 测试被改写成恒真 → 反作弊 detector（注：若未实现就不要写）
- 重复错误每次重推 → RSI 0-token 快车道

## 核心机制（4 个模块 + 代码链接）
FSM / ActionChunk / AST Slicer / RSI Registry —— 每个 3 行说明 + `path:line`

## 可复现指标（表格，必须列出模型/硬件/任务集）
| 任务集 | 通过率 | 平均尝试轮次 | 平均修复耗时 | tokens(全文件→切片) |
...

## 架构图（mermaid，或 ASCII）+ 目录结构（由真实 tree 生成）

## 快速开始（5 条命令，每步给预期输出）
克隆 → venv → pip install -e ".[dev]" → cp .env.example .env → pytest -q → --ui
（另附 MCP 客户端配置 JSON，Cursor/Cline 可直接粘贴）

## 已知限制 / 路线图
- 适配器仅 Python / PHP；RSI 仅在命中已挖掘签名时生效；未做大规模基准

## License / 作者 / 联系
MIT · 姓名 · GitHub · 邮箱 ·（可选）简历链接
```

**英文版（同一骨架，压缩到 80 行内）：**
- 首屏：`MAS-Engine is a deterministic coding-agent kernel ...` + `Why it is different (3 bullets)` + `Verify in 60s`。
- 去掉所有 `production-grade / enterprise / drastically / sub-second` 形容词，每个卖点后跟一个可点击验证入口（CI、测试文件、benchmark 脚本）。
- 中文手册链接放 `README.zh-CN.md` / `docs/USER_MANUAL_zh.md`，英文版只保留 1 个链接指向它。

### 5.2 三个可展示 demo / 指标（按"已有资产 → 采集成本 → 杀伤力"排序）

| # | Demo | 现状 | 要补什么 | 展示指标 | 成本 |
| --- | --- | --- | --- | --- | --- |
| A | **`--ui` 可视化自愈工作台**（上传 Zip → 状态机轨迹 → diff → 测试通过 → 导出 SFT/DPO） | 代码已存在（`mcp_server/web_server.py:558`，端口 5173，FastAPI + HTML 工作台），但无文档、无录屏、可能未在干净环境验证 [F] | 录 60-90s GIF；README 首屏嵌入；准备 1 个可上传的示例 Zip（例如故意含 bug 的小项目） | 修复前后 diff、pytest 通过、状态流转 9 步、总耗时、导出样本数 | 0.5-1 人日 |
| B | **RSI 0-Token 快车道** | 代码 + 单测已有（`kernel/evolution/registry.py`、`tests/test_evolution.py`），但 `kernel/skills/` 无示例技能 [F] | 跑一次"失败→挖掘→合成技能→再次命中"的脚本，输出 3 行证据；随仓库放 1 个脱敏示例技能 | 命中率、LLM 调用次数=0、命中耗时 ms、技能文件数 | 0.5-1 人日 |
| C | **AST 切片 token 降噪（真实 tokenizer）** | 只有行数比指标（`tools/analysis_tools.py:314`）[F] | 用 `tiktoken` 对 5-10 个真实文件算"全文 vs 切片"tokens，生成表格 + 可复现脚本 | 平均 tokens 降幅、切片准确率（enclosing_symbol 命中） | 0.5 人日 |

**备选 D**：`scripts/benchmark_complex_tasks.py` 的三层任务（区间合并 / 跨函数联动 / LRU 方法级修复）已有脚本骨架，但 tester 实测在 `127.0.0.1:8000` 无模型服务时直接 `ConnectionRefused` 退出（`verify/benchmark.log:38/79`，exit 1）[F]；且当前 `find_max`/`filter_positive` 两个种子测试本身写错（见 §6 附注）。修好后可作为"自愈通过率"主指标——**但必须先修脚本再展示**。

### 5.3 面试讲述主线（问题 → 方案 → 证据 → 量化）

**90 秒电梯陈述 [J]：**

1. **问题**（15s）：LLM 写代码在真实工程里有三个失效——大文件上下文迷失、失败后死循环烧钱、为过测试偷改断言；现有 agent 都在"多试几次"，没有确定性。
2. **方案**（30s）：我把控制面做成 8+1 状态 FSM（白名单迁移 + 熔断 + 人工中断），执行面做成 ActionChunk/ActionPrimitive，上下文用 AST 切片（函数级 + import 依赖），修复后用物理 pytest/phpunit 回归，失败模式固化成 RSI 宏技能（下次 0-token 命中）。
3. **证据**（25s）：17 个单测 **17/17 通过**、ruff 全绿、MCP stdio 5 工具握手成功、RSI 命中 0.048ms（均有本地日志）；`--ui` 可现场演示；CI 绿；benchmark 三层任务通过率/尝试轮次/耗时表；tokenizer 实测降噪表。
4. **量化**（15s）：给出 3 个数字：自愈通过率、平均尝试轮次、上下文 tokens 降幅（+ 单次修复延迟）。
5. **边界**（5s）：仅 Python/PHP；RSI 依赖历史签名；反作弊未实现（当前）或仅正则级；只在 Python 3.14.7 验证过，Docker / `--http` / 真实端到端自愈仍是 UNVERIFIED（EVIDENCE §10）。

**高频追问与准备口径：**
- "为什么不用 ReAct/LangGraph？" → FSM 保证确定性迁移与可审计轨迹；ReAct 无法保证不跳到非法状态。
- "AST 切片凭什么安全？" → 用 `ast.parse` 定位行的最内层函数/类，语法错误降级为窗口切片；切片后再过一遍语法门禁。
- "小模型 90% 大模型能力"有数据吗？ → **当前仓库没有任何该结论的 benchmark [F]**，必须准备 eval 设计（任务集/评分/对照模型）或改口径为假设，否则这是最大的面试雷点。
- "RSI 合成的代码直接执行，安全吗？" → 承认是原型级（`importlib` 执行），计划加白名单/沙箱/人工确认。
- "为什么只有 2 stars？" → 模板话术：项目未推广 + 近期在重构；重点转向可验证指标与代码质量。

**⚠️ 关于核心卖点**：任务背景说核心卖点是"最小体量模型达到大体量模型约 90% 的代码工程能力"，但**全仓检索不到该结论、也没有对应评估脚本/数据**（`git log -S '90%'` 命中的是 token 降噪文案）[F]。求职展示里最忌讳"最响的卖点没有证据"：要么补一个小规模对照实验（例如同一任务集上 7B LoRA 与 DeepSeek 的通过率/尝试轮次），要么把它降级为"设计目标"。

### 5.4 README 首屏改造示例（可直接替换 L1-35）

```markdown
# MAS-Engine

[![CI](https://github.com/Neptune-23/MAS-Engine/actions/workflows/ci.yml/badge.svg)](...)
[![Python](https://img.shields.io/badge/python-3.10--3.12-blue)](...)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**A deterministic coding-agent kernel**：8-state FSM + AST 切片 + 物理测试闭环 + RSI 技能固化。
在 3 个真实缺陷任务上自动修复，`pytest` 全绿，上下文 tokens 平均降低 **__%**（可复现，见 `benchmarks/`）。

![demo](docs/assets/demo.gif)

| 验证入口 | 命令 |
| --- | --- |
| 跑测试 | `pytest -q` → 17 passed |
| 起可视化工作台 | `python mcp_server/server.py --ui` → http://127.0.0.1:5173 |
| 跑 benchmark | `python scripts/benchmark_complex_tasks.py`（需 `.env` 配好模型） |
| 读设计 | [架构说明](docs/ARCHITECTURE.md) · [使用手册](docs/USER_MANUAL.md) |
```

（以上数字需以实测回填；**不要**预先写 100%/90% 等未验证数字。）

---

## 6. Top 10 优先修复项（按"招聘方感知价值 / 工作量"排序）

| 排名 | 修复项 | 为什么招聘方在意 | 具体动作 | 工作量 | 感知价值 | 性价比 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **重写 README 首屏 + 修 Markdown + 真实结构树/数字** | 30 秒内唯一会看的东西；当前后半屏是坏渲染 + 假结构树 | 闭合 L40 围栏；L55/L83 补 `##`；结构树用真实 `tree`；测试数/端口/版本统一；加 3 个验证入口链接 | 0.5 人日 | ★★★★★ | 极高 |
| 2 | **删除/实现"Anti-Reward Hacking"声明** | 六项核心能力之一却无产品实现，面试一问就穿帮 | 方案 A（推荐）：删 README L22 + 测试说明；方案 B：把 `is_test_assertion_tampering` 移入 `utils/security.py`，在 Fixer 写测试文件前调用，并保留独立测试 | A: 0.25 人日 / B: 1.5 人日 | ★★★★★ | 极高（A） |
| 3 | **统一命名与版本** | 4 个名字 + 3 个版本号，直接暴露"改名没改干净" | README 标题/结构树根 → MAS-Engine；`FastMCP` 名 → MAS-Engine；`pyproject` 版本与 tag/release 对齐；清理 `Company *` 残留 | 0.5 人日 | ★★★★★ | 极高 |
| 4 | **修 `docs/USER_MANUAL.md` 可复制性 + 补 `--ui` 场景** | 手册是唯一详细教程，但 6 条主命令路径错、端口错、测试数错 | `mcp-server/`→`mcp_server/`；端口 8000→8001；测试数改实测；删除本机 `/mnt/d/...` 路径；新增 `--ui` 场景 + README↔手册互链 | 0.5 人日 | ★★★★☆ | 高 |
| 5 | **加 CI + badge** | 把"100% pass"从口号变成绿勾；招聘方必看 CI 页 | `.github/workflows/ci.yml`：ruff + pytest（3.10/3.11/3.12 矩阵）；README 首屏 badge；可选 coverage | 0.5 人日 | ★★★★★ | 高 |
| 6 | **录 `--ui` 60 秒 GIF + README 首屏 Demo** | 现成工作台零宣传；招聘方对"能看见"的东西信任度最高 | 起 `--ui`，上传含 bug 示例 Zip，录"上传→自愈→diff→测试绿→导出"；放 `docs/assets/demo.gif` | 1 人日 | ★★★★★ | 高 |
| 7 | **真实 tokenizer 降噪 benchmark 表** | 替换 85/90/96.5% 三套口头数字；"benchmarked"要名副其实 | `tiktoken` 对真实文件测全量 vs 切片 tokens；脚本 + 表格进 README；删旧数字 | 0.5-1 人日 | ★★★★☆ | 高 |
| 8 | **清理仓库垃圾** | 2 字节 `[]` 数据集是"演示数据为零"的物证；脏 gitignore 显得不专业 | 删 `dataset_*_team.json`；补 `.env.example`；删/修 `.gitignore` 死规则（L20/L43）；ignore 数据飞轮产物；删 `TEMPLATES_DIR` 死配置或补 `assets/templates` | 0.25 人日 | ★★★☆☆ | 很高 |
| 9 | **pyproject 元数据现代化** | PyPI/元数据是工程规范性的一部分 | `license = "MIT"` + `license-files`；加 `project.urls`/`classifiers`/`keywords`；版本策略（0.2.0→0.3.0 或 1.0.0 重新对齐）；补 `CHANGELOG.md` | 0.25-0.5 人日 | ★★★☆☆ | 高 |
| 10 | **架构图 + `docs/ARCHITECTURE.md`（中英互链）** | 面试官要"系统设计能力"的可视化证据；旧 README 有图被删 | mermaid：MCP/FSM/Chunk/Slicer/RSI/Telemetry 六层 + 状态迁移图；中英 README 互链 | 0.5-1 人日 | ★★★★☆ | 中高 |

**同批但可延后**：Dockerfile/compose 清理（默认跑服务而非 pytest、非 root、EXPOSE）、GitHub topics + About 更新、release notes 重写或删旧 release、`SECURITY.md`/`CONTRIBUTING.md`、修复 `scripts/generate_training_data.py` 的坏种子测试、`scripts/benchmark_complex_tasks.py` 去掉本地 8000 端口硬依赖。

**附注（第 6 项相关的事实）**：`scripts/generate_training_data.py` 的种子测试字符串本身有错——`L35` `find_max() == 5` 缺参数、`L47` `assert filter_positive() ==` 缺右值、`L62` PHP `assertEquals(, ...)` 缺参数；`L12` 仍指向 `mcp-server`。脚本能运行但对应样本会静默跳过/失败，展示"数据飞轮"前需修 [F]。

---

## 附录 A：关键证据命令与输出

| # | 命令 | 关键结果 |
| --- | --- | --- |
| A1 | `git status --short` | 空（仓库零改动）[F] |
| A2 | `git rev-parse HEAD origin/main` | 均为 `592f2d5…` [F] |
| A3 | `git rev-list --count --all` | 25 [F] |
| A4 | `git ls-files \| wc -l` + 字节求和 | 61 个文件 / 251,457 B [F] |
| A5 | `git ls-files '*.py'` + 行数 | 42 个 py / 4,667 行 [F] |
| A6 | `git tag -l` / `git ls-remote --tags` | `v1.0.0`、`v1.1.0`、`独立模式` [F] |
| A7 | `Select-String README.md -Pattern '^```'` | 仅 `L40` 一个围栏标记（未闭合）[F] |
| A8 | `Select-String README.md -Pattern '^#{1,6}\s'` | L55/L83 等无 heading 标记 [F] |
| A9 | `Select-String README.md -Pattern 'http\|docs/\|LICENSE\|\]('` | 0 命中（全文无链接）[F] |
| A10 | `pytest --collect-only`（tester `verify/pytest_collect.log`） | 17 collected / 17 passed [F] |
| A11 | `Select-String README.md -Pattern '^\s*Bash$'` | L59/L72/L79 裸文本 `Bash` [F] |
| A12 | 全仓检索 `is_test_assertion_tampering` | 仅 `tests/test_anti_reward_hacking.py:9` [F] |
| A13 | `Select-String server.py -Pattern '@mcp\.tool'` | 5 个（L75/81/87/93/101）[F] |
| A14 | `git log --all -p \| Select-String 'sk-[A-Za-z0-9]{20,}\|AKIA\|ghp_'` | 仅文档占位符 [F] |
| A15 | `git log --all --name-only -- '.env'` | 空（.env 从未提交）[F] |
| A16 | GitHub API `/repos/Neptune-23/MAS-Engine` | stars=2, forks=0, watchers=2, topics=[], pushed_at=2026-09-19, size=267 [F] |
| A17 | GitHub API `/releases` | v1.0.0（16 工具/85% token）、v1.1.0（Rust/Node 构建）[F] |
| A18 | `git show v1.1.0:README.md \| Select-String '^#{1,4}\s'` | 旧 README 有 简介/核心特性/快速开始/工具矩阵/架构图/路线图/贡献/许可证/作者 [F] |
| A19 | `git show 11fe6df -- README.md \| Select-String 'Company AI Toolkit\|90%'` | 改名提交引入 `Company AI Toolkit` 并删掉"Token 直降 90%~96.5%"与手册链接 [F] |
| A20 | tester `verify/pytest.log:26` | `17 passed, 2 warnings in 6.76s`，exit 0 [F] |
| A21 | tester `verify/token_probe.log:4` | `99.6% (line-based, not real tokenizer)` [F] |
| A22 | tester `verify/benchmark.log:79` | `ConnectionRefused`（8000 无模型服务），exit 1 [F] |
| A23 | tester `verify/rsi.log:3` | `hit=True … elapsed=0.048 ms`，无 LLM/网络 [F] |

## 附录 B：与 tester 证据的最终交叉状态

`verify/EVIDENCE.md` 已定稿（456 行）；本报告 §2.2 已逐项交叉。仍未验证、不要写成"已验证"的项：

| 项 | 状态 | 需要什么才能转 PASS |
| --- | --- | --- |
| `--ui` 可视化工作台启动 | **UNVERIFIED**（EVIDENCE 仅确认 `--ui` 出现在 help） | 启 `launch_web_ui()`，给端口 5173 的 HTTP 200 与截图 |
| Docker / docker-compose | **UNVERIFIED**（本机无 docker） | 另一台有 Docker 的机器 `docker build . && docker compose up` |
| `--http`（SSE，127.0.0.1:8001） | **UNVERIFIED**（FastMCP 4.1.6 下 `sse_app` API 风险） | 启动后 curl/SSE client 握手成功 |
| 端到端 Agent 自愈（`--project` / `--create`） | **UNVERIFIED**（需 127.0.0.1:8000 本地 LLM 或云端 Key） | 提供模型服务后跑 1 个真实缺陷项目并留日志 |
| 真实 tokenizer 降噪数值 | **FAIL/缺失**（目前只有行数口径 99.6%） | 用 tiktoken 对真实文件测，出表 |
| README "Anti-Reward Hacking" | **本报告静态判定无产品实现** | 补实现 + 独立测试；否则删声明 |

## 附录 C：剩余风险与局限

1. **本人未执行 pytest/未起服务**：遵守只读约束；运行侧结论全部引用 tester 的 `verify/EVIDENCE.md` 与 `verify/*.log`（2026-11-08 15:24-15:32），不由本报告独立复现。
2. **招聘方视角主观**：评分与"最伤可信度"排序是 reviewer 判断 [J]，不是客观事实；Lead 可结合 architect/tester 结论调整。
3. **GitHub 渲染未截图**：未闭合围栏的渲染结论由 CommonMark 规则推断（单一围栏标记是硬事实）。
4. **GitHub 指标单时点**：stars/forks/pushed_at 为 2026-11-08 快照，后续会变。
5. **"90% 能力"卖点**：仓库内无对应 eval；若作者有外部数据（简历/论文/本地日志），本报告无法覆盖，需 Lead 向作者确认。
6. **安全结论有限**：只做了静态 secrets/路径/依赖扫描，未做依赖漏洞扫描（`pip-audit`）与动态沙箱测试。

## 附录 D：只读与可复现声明

- 本次审查**未修改、创建、删除**仓库内任何文件；唯一写入是本报告（`workspaces/review-2026-11-08/showcase/REPORT.md`），该路径被 `.gitignore:33` 的 `workspaces/*` 覆盖，`git status --short` 仍为空 [F]。
- 所有命令均可在仓库根直接重跑（见附录 A）；GitHub 数据可用 `https://api.github.com/repos/Neptune-23/MAS-Engine` 复核。
- 报告中的时间均为 2026-11-08（Asia/Shanghai）；"距今 7 周未推送"以 2026-09-19 → 2026-11-08 计算。
