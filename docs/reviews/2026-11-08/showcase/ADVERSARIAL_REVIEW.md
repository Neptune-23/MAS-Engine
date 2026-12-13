# 对抗性复核：MAS-Engine 最终体检报告（交付前最后一道门禁）

> **复核人**：reviewer（求职展示与仓库健康审查）
> **复核时间**：2026-11-08（Asia/Shanghai）
> **被审对象**：`workspaces/review-2026-11-08/MAS-Engine-Review-2026-11-08.md`（550 行，41,759 B，Lead 综合稿）
> **对照材料**：`arch/REPORT.md`、`arch/e2e_*_stderr.log`、`arch/probes/*.py`、`rsi/REPORT.md`、`rsi/ROADMAP.md`、`verify/EVIDENCE.md`、`showcase/REPORT.md`、仓库源码、GitHub API 与外部来源。
> **方式**：只读复核；不修改待审报告与仓库文件，唯一写入本文件。核对手段 = 全仓 grep + 关键文件行级阅读 + `git log`/`git show` + `pytest --collect-only` 产物（引用 EVIDENCE）+ 1 个 scratch zip 探针 + 外部 URL 实际抓取。
> **边界**：本复核**未重跑** pytest/`--ui`/`--http`/e2e 探针，运行侧结论引用 tester 的 `EVIDENCE.md` 与 arch/ 日志；外部数字已直接访问来源核对。

---

## 0. 结论

**判定：ACCEPT WITH CORRECTIONS（无阻断性错误，不需要 RETURN）。**

- 报告的**主干事实链成立**：三入口/5 个无状态 MCP 工具、`telemetry_steps` 恒空、棕地落 `main.py`、绿地仅语法门禁、FSM/熔断/反作弊生产 0 调用、17 个测试、空数据集、RSI 死链与整文件常量、外部 SWE-Star/前沿数字——逐条复核均与源码/日志/外部来源吻合。
- 外部数字**转述准确且已加限定**：SWE-Star 三档与 Pass@1/Pass@16 完全对得上原博客；前沿 95/88.6/85.2 对得上榜单；文中明确写了「厂商口径」「受 harness 影响很大，不能直接横向比较」。
- 但报告有 **9 项应在交付前修正**的硬伤（1 项安全类误报、2 项事实错误、3 项内部矛盾/计数错误、3 项证据归因/索引错误），均可局部改词/改数字，**不需要重写整篇**。
- Markdown 围栏、表格、本地路径均有效；未验证项（Docker/IDE/真实 LLM/mypy）已显式列入 §10.2。

---

## 1. a–m 关键断言事实核对

| # | 待核断言 | 判定 | 复核证据 | 备注 |
| --- | --- | --- | --- | --- |
| a | README.md:40 围栏未闭合；全文 0 链接；结构树含 3 个不存在目录 | **CONFIRMED** | `README.md` 100 行、`^``` ` 仅 1 处（L40）；`https?://|\]\(` 命中 0；`![` 命中 0；结构树列 `mcp-server/`(L42)、`state_machine/`(L48)、`telemetry/`(L51) 均不存在；`kernel/evolution.py`(L47) 实为包 | 报告 §5 #7 还提到 `kernel/evolution.py`，与事实一致 |
| b | 测试实际 17 个（README 16、手册 10） | **CONFIRMED** | `verify/pytest_collect.log`：`17 tests collected`；`verify/pytest.log`：`17 passed…6.76s`；`README.md:52` 写 16；`docs/USER_MANUAL.md:206` 写 10 | 报告 §2/§5 表述一致 |
| c | `telemetry_steps` 初始化后全仓无 append | **CONFIRMED** | 全仓 `.py` grep 仅两处：`mcp_server/server.py:187`（`telemetry_steps = []`）、`:612`（`steps=telemetry_steps`）；无 `.append`/`+=`；`rsi/REPORT.md:129` 探针实测「磁盘 1 会话、挖出 0 pattern」 | 报告的 P0 判断成立 |
| d | anti-reward-hacking 只在测试文件、生产 0 调用 | **CONFIRMED** | `is_test_assertion_tampering` 全仓仅 `tests/test_anti_reward_hacking.py:9`；生产模块 0 命中；pytest 对该文件仅收集 1 个「自证」测试（`verify/pytest_collect.log:17`） | README「Anti-Reward Hacking Detection」无产品实现成立 |
| e | 棕地 e2e：app.py 未改、新建 main.py、失败仍 exit 0 | **CONFIRMED（但归因需限定）** | `arch/e2e_diagnose_stderr.log`：L29/53 修复写入 `main.py`、L86「失败/中断」；`arch/REPORT.md:173-178`：`EXIT_CODE=0`、`APP_PY_UNCHANGED=True`、`MAIN_PY_CREATED=True`；目标 `app.py` 仍为 `def add(a,b): return a-b`，`main.py` 为 `def hello()` | **同一日志的失败直接原因是 `'pytest' is not recognized`（L17/41/65）**，不是目标测试断言失败；`main.py` 内容证明「定位到错误文件」，但「失败」的触发原因被混淆 → 见 §3 M6 |
| f | `can_transition_to` / `record_healing_attempt` 生产 0 调用 | **CONFIRMED** | 全仓 grep：`can_transition_to` 仅定义（`state_machine.py:253`）+ 测试；`record_healing_attempt` 仅定义（`:224`）+ 测试；`arch/REPORT.md:369` 静态探针同样输出 `prod=[]` | 报告 §4.4 成立；另：`fix_apply_loop_count` 熔断依赖 `FIX_APPLY`，而生产从不进入该状态（arch REPORT L167），建议补一句 |
| g | `SkillSynthesizer` 生成整文件常量、忽略 `source_content`；签名碰撞实测 | **CONFIRMED** | `kernel/evolution/synthesizer.py:40-47`：`fixed = """<fixer 原文>"""`，仅比较 `fixed != source_content`；`rsi/REPORT.md:58` 记录 `assert 120.0==80.0` 与 `assert 3.5==7.0` 同签名 `46771eeea4e4`，`assert 999==1` → `db172900f54b`；`rsi/REPORT.md:129-131` 探针 A/B/C 输出 | 碰撞结论成立；报告 §8.1「错误的零件规格」表述准确 |
| h | 两个 dataset 为 2 字节 `[]`；`data/telemetry` 与 `kernel/skills` 仅 `.gitkeep` | **CONFIRMED** | `git ls-files` 含两个 `dataset_*_team.json`；文件 2 B，内容 `[]`；`data/telemetry/` 与 `kernel/skills/` 在仓库内各只有 `.gitkeep`（探针生成的 telemetry 文件只在 `arch/probe/` 快照） | 报告 §4.2/§2 行 14 一致 |
| i | MCP 侧 5 个无状态工具、无 Agent 编排；`--ui` 5173 / `--http` 8001 实测 PASS | **CONFIRMED（引用 EVIDENCE §12）** | `mcp_server/server.py:75/81/87/93/101` 共 5 个 `@mcp.tool`，均为无状态包装，不触达 FSM/telemetry；`verify/EVIDENCE.md §12.2`：`--ui` 5173、HTTP 200、4.17s、title 正确；`§12.3`：`--http` 8001、`GET /sse` 200、initialize round-trip PASS | 本复核未独立重跑，属团队证据；§2 行 11「完整 MCP 握手」略强于 §12.3 的「initialize round-trip」，建议改「SSE + initialize 握手」 |
| j | GitHub 2 stars / 0 forks / topics 空 / 最后 push 2026-09-19 / 25 commits / 61 tracked files | **CONFIRMED** | GitHub API 2026-11-08 重取：`stargazers_count=2`、`forks_count=0`、`topics=[]`、`pushed_at=2026-09-19T07:46:47Z`；`git rev-list --count --all` = 25；`git ls-files` = 61 | 报告只在 §9.4 引用 2 stars，其余数字未写入正文，不构成错误 |
| k | 「openai 不在依赖中」导致云端后端 ImportError | **CONFIRMED（但符号名写错）** | `pyproject.toml` 依赖列表无 `openai`；`mcp_server/llm_provider.py:25/56` 在 `DeepSeekProvider`/`OpenAIProvider.__init__` 内懒加载 `from openai import OpenAI`；工厂为 `get_llm_provider()`（`:163-183`）；全仓无 `get_openai` 符号 | 报告 §4.7 的「`get_openai` 后端」不存在该函数名 → 见 §3 M10 |
| l | §6 外部数字（SWE-Star 7B 36.4 / 14B 52.8 / 32B 57.1；前沿 95/88.6/85.2）转述准确、有限定 | **CONFIRMED（准确 + 已加限定）** | [SWE-Star 博客](https://logicstar.ai/blog/swe-star)（2026-02-02）：7B 36.4%/Pass@1 32.8%，14B 52.8%/49.8%，32B 57.1%/52.4%，Pass@16 75.5%，250k 轨迹、Qwen2.5-Coder 基座——逐项吻合；[Respan 榜单](https://www.respan.ai/models/benchmarks/swe-bench-verified)：Claude Fable 5 95%、Opus 4.8 88.6%、Sonnet 5 85.2%，页面标注 Reported by each model's lab——吻合 | 报告已写「（厂商口径）」+「受 harness 影响很大，不能直接横向比较」；建议补一句「SWE-Star 57.1% 为 ≤3 次尝试协议，Pass@1 列才与单发可比」；另 §6.2 表头「40–60%」与表内 32B「60–65%」略打架（见 §3 m） |
| m | §0/§4/§6 之间是否矛盾或过度推断 | **PARTIALLY CONFIRMED（有 1 处关键外推 + 若干内部不一致）** | 见下表 m-1…m-12 | 主干不矛盾；问题集中在「全部接线」「最后 5 提交」「MVE 规格」「工具计数」「zip-slip」等 |

### 1.1 m 项明细（内部矛盾 / 过度推断）

| 编号 | 位置 | 问题 | 证据 |
| --- | --- | --- | --- |
| m-1 | L61 | 「最后 5 个提交…**全是 `fix`**」不实 | `git log -5`：`592f2d5/b46bd59/66d00cb/53b5082` 为 fix，第 5 个 `11fe6df` 是 `docs:` |
| m-2 | L106 vs L137/L330-331 | 入口 B 写「有 FSM、chunk、telemetry、RSI 的**全部接线**（虽然有断点）」，与 §4.2（steps 恒空）、§8.1（RSI 死链）自相矛盾 | `server.py:187/612` 无 append；`server.py:620-625` reload 后 break |
| m-3 | L24 vs L220 | §0 说「仓库内没有**任何**评测数据/脚本/基线」，§6.1 说「唯一『测试』是 `scripts/benchmark_complex_tasks.py`（3 个 case）」——「没有脚本」被自己的正文推翻 | 脚本文件确实存在（10,728 B） |
| m-4 | L132 | 由一次 stub LLM + `pytest` 不在 PATH 的探针，推到「`--project` 模式对真实项目**基本不可用**」——超出证据 | 见 M6；真实项目的可用性未验证（§10.2 仅承认 stub LLM，未承认 pytest 缺失） |
| m-5 | L156 | 「注册的 **16 个工具**全部不存在」：`tool_dispatcher.py` 实际注册 **19** 个唯一名称，其中 **16 个**无实现、**3 个**存在（`analyze_project_structure`/`infer_build_steps`/`get_code_slice`） | 全文件 grep + 函数存在性比对 |
| m-6 | L166/L170 | 「zip 解压无成员校验 → **zip-slip 风险**」不成立：Python 3.14.7 `extractall()` 已净化 `..` 与绝对路径；真正的未防护点是**上传文件名** `sandbox_dir / file.filename`（`web_server.py:425-427`） | scratch 探针：`../escaped_via_zip.txt` → `extract\escaped_via_zip.txt`；`/abs_escaped.txt` → `extract\abs_escaped.txt`，均未逃出目标目录 |
| m-7 | L184 | 「`get_openai` 后端」——仓库无此符号 | grep 全仓 0 命中；实际为 `OpenAIProvider`/`DeepSeekProvider` + `get_llm_provider()` |
| m-8 | L36/L243-246 vs L290/L345/L356 | MVE 规格三套：任务数 20–30 vs 60；对照组 A/B/C 3 组 vs C0–C3（2×2）4 组；工期 1–2 周 vs 10 天 vs 1–2 个月 | 同一报告内互相引用 §8.3，读者无法确定执行口径 |
| m-9 | L488 | 「**720 runs/条件**（60 题 × 3 seeds × 4 条件）」——720 是**总量**，每条件 180 runs | 60×3×4=720；60×3=180 |
| m-10 | L208 | README 历史归因不精确：架构图由 `12e092a` 删除，徽章+手册链接由 `11fe6df` 删除；v1.1.0 只有 3 枚徽章 + 1 张架构图 | `git show v1.1.0:README.md`（badges=3, imgs=1）；`12e092a`（badges=5, imgs=0）；`6c5b581`（badges=5, imgs=0）；`11fe6df`（badges=0, imgs=0，diff 删除 5 枚徽章与手册链接） |
| m-11 | L500/L503 | 附录 A 行数：`arch/REPORT.md` 实为 **445 行**（非 355）；`EVIDENCE.md` 已因 §12 增至 **604 行**（456+§12 的写法易误读） | `(Get-Content).Count` |
| m-12 | L263/L276 | 工作量合计与标题不符：P0 标「2–3 人日」，分项合计 2.5–3.75；P1 标「8–12 人日」，分项合计 11–18 | 逐项相加 |

---

## 2. 报告质量检查（Markdown / 链接 / 路径）

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 代码围栏成对 | **PASS**：6 个围栏标记 = 3 对（L98-111、L125-131、L407-426） | `Select-String '^\s*```'` |
| 表格断裂 | **PASS**：脚本逐表校验（表头管道数 vs 各行管道数），0 条坏行 | 见附录命令 |
| 本地路径存在 | **PASS**：附录 A 的 9 个本地路径全部存在；`arch/probe/`、`arch/security_probe/`、`verify/*.log` 均存在 | `Test-Path` 批量检查 |
| 外部链接可达 | **PASS（已抓取）**：SWE-Star、Respan、Zenodo Scaffold Effect、Memdoor team-solve 均 HTTP 200；arXiv 链接为标准编号 | `web_fetch` |
| 缺失链接 | **FAIL（小）**：§6.3 的 Forge 结论（8B 99.3% vs Sonnet 100%，18 场景×50 次）**没有 URL**，附录 C 也未列；该研究真实存在（ACM CAIS '26，可检索），应补链接或删断言 | 外部检索：Forge（antoinezambelli/forge，ACM DOI 10.1145/3786335.3813193，18 scenarios × 50 runs） |
| 标题层级/锚点 | PASS（# / ## / ### 层级正常；无内部锚点引用） | 目检 |
| 「约 500 行」 | 实际 550 行，属任务描述，不是报告错误 | `(Get-Content).Count` |

---

## 3. 必须修正项（按严重度，均为局部改动，不重写全文）

### M1（高，安全类误报）删除/改写「zip-slip 风险」（L166、L170）
- **原文**：`| zip 解压无成员校验 | web_server.py:430-433 | zip-slip 风险 |`；修法列「zip 成员拒绝 `..`/绝对路径」。
- **实证**：在 Python 3.14.7 上构造含 `../escaped_via_zip.txt` 与 `/abs_escaped.txt` 的 zip，`extractall(target)` 后两个文件分别落在 `extract\escaped_via_zip.txt`、`extract\abs_escaped.txt`，**未逃出 target**。Python 标准库 `ZipFile.extractall` 会剥离绝对路径/盘符并删除 `..` 组件（[Python docs](https://docs.python.org/3/library/zipfile.html)）。
- **真正的问题点**（报告未写）：`web_server.py:425-427` 把客户端可控的 `file.filename` 直接拼进 `sandbox_dir / file.filename` 再 `open(...,"wb")`，`../` 文件名有逃逸沙箱风险（需 PoC，但代码路径真实）。
- **建议改法**：删「zip-slip」，该行改为「上传文件名未净化（`web_server.py:425-427`）」并给 PoC 或标 UNVERIFIED；若仍写 zip，则写「无大小/成员数上限 → zip 炸弹/资源耗尽」，不要写「成员拒绝 ../」这种无效修复。

### M2（高，事实错误）「最后 5 个提交…全是 fix」（L61）
- **实证**：`git log -5` = 4 个 `fix:` + 1 个 `docs:`（`11fe6df`）。
- **建议改法**：改为「最近 4 个提交是 fix，第 5 个是 docs；集中在同一天」；「救火状态」保留为判断即可。

### M3（高，内部矛盾）入口 B「全部接线」（L106）
- **实证**：FSM/chunk 调用点存在，但 `telemetry_steps` 无 append（`server.py:187/612`）、RSI 挖掘/加载链路断（`server.py:620-625`、`rsi/REPORT.md` §1）。
- **建议改法**：改为「有 FSM/chunk 的真实调用点，telemetry 与 RSI 链路存在断点」；避免与 §4.2/§8.1 冲突。

### M4（高，规格不一致）MVE 三套口径（L36、L243-246、L290、L345、L356-357、L488）
- **实证**：任务数 20–30 vs 60；对照 3 组（A/B/C）vs 2×2（C0–C3）；工期 1–2 周 vs 10 天 vs 1–2 个月；「720 runs/条件」与 180/条件。
- **建议改法**：统一为一个 MVE 规格（建议：60 题、2×2 四条件、3 seeds、10 人日；20–30 题作为「最小预实验」明确标注），并把 720 改为「总计 720 runs（每条件 180）」；§6.4 与 §8.3 至少互相引用并声明版本关系。

### M5（中，计数错误）`tool_dispatcher`「注册的 16 个工具全部不存在」（L156）
- **实证**：唯一名称 19 个；3 个有实现（`analyze_project_structure`、`infer_build_steps`、`get_code_slice`），16 个无实现。
- **建议改法**：改为「注册 19 个工具名，其中 16 个在 MCP/工具层无实现」；或与 §4.7 的「20 个中 16 个不存在」拆开说明各自集合。

### M6（中，证据归因/外推）§4.1 的 e2e 证据边界（L121-133）
- **实证**：`arch/e2e_diagnose_stderr.log` 的失败原因是 `'pytest' is not recognized`（L17/41/65）；目标文件错误由 `main.py` 被新建并写入 `def hello()` 证明（文件 29 B），而不是由「测试失败」直接证明；探针用 stub LLM。
- **建议改法**：在 §4.1 证据下加一行：「探针环境 `pytest` 不在 PATH，本次失败的直接原因是测试执行器不可用；`main.py` 被写入证明的是目标文件选择缺陷。二者需分开归因，真实项目影响待修好执行器后复测」；将「对真实项目基本不可用」改为「在本次探针条件下不可用」。

### M7（中，历史归因）README「11fe6df 删了徽章/架构图/手册链接」（L208）
- **实证**：v1.1.0 README 有 3 徽章 + 1 架构图（user-attachments）；`12e092a` 后 0 图（架构图在此删除）；`6c5b581`（11fe6df^）有 5 徽章、0 图；`11fe6df` diff 删除 5 徽章 + 手册链接。
- **建议改法**：「`12e092a` 重构时删掉架构图；`11fe6df` 改名时删掉 5 枚徽章与 USER_MANUAL 链接」。

### M8（中，索引错误）附录 A 行数（L500、L503）
- **实证**：`arch/REPORT.md` = **445 行**（非 355）；`EVIDENCE.md` = **604 行**（456 行基线 + §12 追加 148 行）。
- **建议改法**：分别改为 445 行；EVIDENCE 写「604 行（含 §12 追加验证）」。

### M9（低-中，数字）「720 runs/条件」（L488）
- **建议改法**：同上并入 M4；单独改也可以：720 总量 / 180 每条件。

### M10（低，符号不存在）「`get_openai` 后端」（L184)
- **建议改法**：改为「OpenAI/DeepSeek 云端后端（`llm_provider.py:22-61`，工厂 `get_llm_provider`）缺 `openai` 依赖 → 开箱 ImportError」。

### M11（低，表述精度）「仓库内检索不到『90%』」（L216）
- **实证**：`mcp_server/server.py:97` 有「Token 降噪 90%+」；`tests/test_code_slicer.py:55` 有 85% 阈值——字面「90%」存在，只是与「小模型能力」无关。
- **建议改法**：改为「检索不到关于『小模型能力≈大模型 90%』的定义/数据/脚本」。

### M12（低，内部不一致）「40–60%」vs 表内「60–65%」（L24/L233 vs L230）
- **建议改法**：统一为「约 40–65%」，或把 §0 改成「约 40–60%（32B 最高约 60–65%）」。

### M13（低）「生产只走 4–5 个状态」（L202）vs arch「实际只走 4 个」（`arch/REPORT.md:167`）
- **建议改法**：写「实际路径只覆盖 4 个（create 4 个；diagnose 3 个）」，或引 arch 原文。

### M14（低）§9.3「页面有 7 阶 FSM」（L432）与全报告「8+1 状态机」冲突
- **建议改法**：改为「页面的 7 步任务时间线」（UI 展示），并注明真实 FSM 为 8+1 状态。

### M15（低）§6.1「唯一『测试』」（L220）
- **建议改法**：改为「唯一的基准脚本」（仓库仍有 17 个单元测试）。

### M16（低）§7.1/§7.2 人日合计与标题不符（L263/L276）
- **建议改法**：按分项重算或写「2.5–4 人日」「11–18 人日」。

### M17（低）§1.2「全部实验在快照/临时目录」「唯一副作用」两处过满（L53/L55）
- **实证**：tester 的 `pip install -e ".[dev]"`/pytest 在仓库根执行（EVIDENCE §1/§3），产生的 `mas_engine.egg-info`、`.pytest_cache`、`logs/mcp.log` 等已清理（EVIDENCE §9）；MySQL 测试行仍在。
- **建议改法**：「架构/RSI 探针在快照或临时目录；verify 的安装/测试在仓库根执行后已清理临时产物；唯一残留副作用是 MySQL 测试行」。

### M18（低）Forge 结论缺引用（L237）
- **实证**：外部可检索到 Forge（8B 99.3% vs Sonnet 100%，18 scenarios × 50 runs，ACM CAIS '26），但报告与附录 C 均无 URL。
- **建议改法**：补链接（论文 DOI 或项目仓库），或删掉该句只保留 Scaffold/Memdoor 两条有链接证据。

### M19（低）Memdoor/Scaffold 的使用边界（L237-238）
- **实证**：Memdoor 源页自述「10 题 × 5 次，作者 harness 9.6，9.8/9.6 在噪声内，污染未排除」；Zenodo 摘要为「harness 导致 tokens/solved 最多 40× 差异，pass-rate 仅 2–10pp」。
- **建议改法**：作为「存在性/成本维度」证据保留即可，避免让读者以为「多小模型协作已被证明普遍超过前沿」。

### M20（低）「完整 MCP 握手」（L81 / §2 行 11）
- **实证**：EVIDENCE §12.3 实际是「SSE endpoint + initialize round-trip」；未做 tools/list over SSE。
- **建议改法**：写「SSE + initialize 握手通过」。

---

## 4. 特别审查：未验证写成已验证 / 主观判断当事实

| 检查 | 结论 |
| --- | --- |
| 未验证项是否都标注 | **基本合规**：Docker、真实 IDE 客户端、真实 7B/DeepSeek 端到端、mypy 均列入 §10.2；`--ui`/`--http` 已由 EVIDENCE §12 转 PASS 且证据充分。**唯一例外是 zip-slip 风险（见 M1）**——它把未做 PoC 的风险写成既有漏洞性质。 |
| 是否有「未验证却写成已验证」 | 未发现把 7B/DeepSeek 端到端写成已验证；§2「真实端到端自愈 UNVERIFIED」明确；`--ui`/`--http` 结论有 EVIDENCE §12 支撑。 |
| 是否把队友 [J] 当事实 | 未发现直接搬运；`showcase` 的「感知 4/10」等主观评分未进入正文。§0「对外可信度 ❌」属于综合评估行，建议保留但可加「（评估）」；§4.1「对真实项目基本不可用」是唯一明显超出证据的推断（M6）。 |
| 外部数字 | 转述准确、已加「厂商口径」「harness」限定；建议补 SWE-Star ≤3 次尝试协议的口径说明（M-l 备注）与 Forge 链接（M18）。 |
| 结论与建议的关系 | 三条 P0 + 反作弊 + RSI 断链 + 展示层问题均被证据支撑；建议（P0/P1/P2 顺序）与证据一致，没有把「控制流能跑」写成「端到端可用」。 |

---

## 5. 复核确认无误、无需改动的部分（避免误伤）

1. 三入口判断、MCP 5 个无状态工具、CLI 唯一 Agent 循环、Web UI 远程触发壳——与代码/探针一致。
2. §4.2 telemetry 空转、§4.3 绿地仅语法门禁、§4.4 FSM/熔断/反作弊 0 调用、§4.6 Web UI 假成功与健康接口默认值——均有 `file:line` 与实测支撑。
3. §4.5 沙箱前缀绕过（`proj` vs `proj_evil` 前缀碰撞）、`edit_file` 装饰器只查 `project_path`、`shell=True` 600s、UI/SSE 无鉴权——与代码/探针一致（仅 zip 行需按 M1 改）。
4. §5 十条穿帮清单、§6 外部基线、§8 RSI 现状（三个零件/断传送带/整文件常量/无验证器/240 行）——与 rsi/arch 报告及源码一致。
5. §9 展示方案、§10 决策点与风险清单——与证据边界相符；EVIDENCE 的 `--ui`/`--http` PASS 已正确吸收。
6. Markdown 围栏、表格、本地路径、主要外链——均有效（Forge 缺链已单列）。

---

## 附录 A：复核命令与关键输出

| # | 命令/动作 | 关键结果 |
| --- | --- | --- |
| R1 | 全仓 grep `telemetry_steps` | 仅 `server.py:187`、`:612`，无 append |
| R2 | 全仓 grep `can_transition_to`/`record_healing_attempt` | 仅定义 + tests，生产 0 调用 |
| R3 | 全仓 grep `is_test_assertion_tampering` | 仅 `tests/test_anti_reward_hacking.py:9` |
| R4 | `git log -5` | 4 fix + 1 docs（`11fe6df`） |
| R5 | `git show v1.1.0/12e092a/6c5b581/11fe6df:README.md`（badge/img 计数） | v1.1.0 3/1；12e092a 5/0；6c5b581 5/0；11fe6df 0/0 |
| R6 | `git rev-list --count --all` / `git ls-files` | 25 / 61 |
| R7 | GitHub API `/repos/Neptune-23/MAS-Engine` | stars=2, forks=0, topics=[], pushed_at=2026-09-19 |
| R8 | `verify/pytest_collect.log`、`pytest.log` | 17 collected / 17 passed |
| R9 | `arch/REPORT.md:173-178`、`arch/e2e_diagnose_stderr.log:17/41/65` | `EXIT_CODE=0`、app.py 未改、main.py 新建；失败原因为 `'pytest' is not recognized` |
| R10 | 行数：arch/rsi/ROADMAP/EVIDENCE/showcase | 445/330/390/604/458 |
| R11 | Markdown 围栏/表格校验脚本 | 6 个围栏（3 对）；0 条坏表行 |
| R12 | zip 净化探针（Python 3.14.7，scratch） | `../escaped_via_zip.txt` → `extract\escaped_via_zip.txt`；`/abs_escaped.txt` → `extract\abs_escaped.txt`（未逃逸） |
| R13 | `web_fetch` logicstar/respan/zenodo/memdoor/GitHub API | 全部 200；数字逐项吻合；Scaffold/Memdoor 结论有出处 |
| R14 | `git status --short` | 空（本次复核零仓库改动；临时 zip 探针仅写 showcase 后已删） |

## 附录 B：复核未覆盖/需 Lead 自行确认

1. `--ui`/`--http`/pytest/e2e 未由我重跑，均引用 `verify/EVIDENCE.md` 与 arch 日志（已在正文标注）。
2. 真实 7B/DeepSeek 端到端、Docker、IDE 客户端、mypy 仍未验证（报告已列）。
3. 「90%」是否是作者已有的外部数据（简历/本地日志）不在仓库内，本复核无法判断——报告 §10.1 D1 已把它交给 Lead/作者决策。
4. M1 的上传文件名校验建议需一次带 `../` 文件名的 multipart PoC 才能从「代码风险」升级为「已验证漏洞」；本轮只做静态判断 + stdlib zip 净化实证。
