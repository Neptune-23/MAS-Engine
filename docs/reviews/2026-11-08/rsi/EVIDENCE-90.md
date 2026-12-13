# EVIDENCE-90：追查「90% 实测精度」与本地 7B 资产盘点

> 任务：task-7（rsi-researcher）
> 范围：主 checkout `D:\Python\Agent\company-ai-toolkit`、当前 worktree、本地 LLM 资产 `D:\Python\Agent\LLM\7B`、git 全历史
> 规则：只读；未读取任何权重文件（`*.safetensors/*.bin/*.pt/*.gguf/*.pth` 只列名与大小，不打开）；仓库零改动
> 时间：2026-11-08 16:10–16:35 (+08:00)
> 结论先行：**「90%」= 20 题 HumanEval 样本内 Pass@1 = 18/20 = 90.0%，已用作者原脚本 + 原 adapter 复现（A 级）。但该 20 题与训练集 100% 重叠，是「样本内记忆率」；作者原始结果仍无落盘（原始证据 C 级）。不能写成「精度 90% / 泛化 90%」。**

---

## 0. 一页结论

| 问题 | 回答 |
|---|---|
| 90% 是什么？ | **已复现：`benchmark_model_suite.py` 的 20 题 HumanEval Pass@1 = 18/20 = 90.0%**，且这 20 题就是训练集前 20 条（样本内）。次要候选：PHP 10 题 9/10、历史文档「Token 降噪 90%~96.5%」——均无落盘结果 |
| 证据在哪？ | 作者原脚本：`D:\Python\Agent\LLM\7B\evaluation\benchmark_model_suite.py`（20 题，只 print）。本人用同一脚本 + 同一 adapter 复跑两次：PATH 错误时 0/20（环境伪影），PATH 修正后 **90.0%（18/20）**，日志 `workspaces/review-2026-11-08/rsi/suite20_fixed.log` |
| 证据等级 | **复现性：A**（原始脚本 + 原始 adapter + 一条命令可重现 18/20）<br>**语义：不等于"精度"**——样本内（训练集前 20 条，训练 ~2.93 epoch），无 base/大模型对照<br>训练协议与资产：**A**<br>「修复成功率/技能命中精度=90%」：**D**（无任何测量代码） |
| 最强证据路径 | ① **复跑日志**：`workspaces/review-2026-11-08/rsi/suite20_fixed.log`（18/20=90.0%，format_rate=100%，两题失败=HumanEval/06、/19）<br>② 训练-评测同源：`D:\Python\Agent\LLM\7B\training\legacy\refresh_all_clean_specialists.py:47,107-113` + `D:\Python\Agent\Date\dataset_developer_sft.json`（164 条）+ `evaluation\benchmark_model_suite.py:111-112,152`（取前 20 条）<br>③ 训练日志：`...\outputs\mas_deepseek_developer_7b_adapter\checkpoint-120\trainer_state.json`（epoch=2.9268，**0 条 eval 记录**）<br>④ 根因诊断：`workspaces/review-2026-11-08/rsi/EVAL-DIAGNOSIS.md` |
| 本地 7B 是否真实 | **是**。`deepseek-ai/deepseek-coder-6.7b-instruct` + 5 个 LoRA（r=32）+ 合并版 `MAS-Coder-7B-Unified`（13GB）+ 基座缓存 13GB + 可运行 conda 环境（torch 2.13/CUDA 可用/unsloth OK） |
| 与大模型对照过吗？ | **没有**。Python 评测只有 7B 自身；PHP 有「基座 vs 微调」对照（`benchmark_php_base_model.py`），但**没有任何大模型基线**，也无落盘 |
| 「90% 大模型能力」 | 作者已澄清是**设计目标**；本地无任何支撑数据，应保持"目标"表述 |

---

## 1. 「90%」的六种可能定义与逐项判定

| # | 可能的定义 | 出处（绝对路径:行） | 该脚本理论上能否产出 90% | 证据等级 | 判定 |
|---|---|---|---|---|---|
| D1 | **20 题 HumanEval 样本内 Pass@1 = 18/20** | `D:\Python\Agent\LLM\7B\evaluation\benchmark_model_suite.py:109,152,195,201` | 能（20 题，18/20 恰为 90.0%） | **C** | **最可能**。但 20 题全部在训练集中（§2.2），只能叫"样本内记忆率" |
| D2 | **20 题 `format_rate`**（输出里是否含 `def `）= 18/20 | 同上 `:183-184,196,202` | 能 | **C** | 该指标定义极弱（`if "def " in source`），几乎无信息量 |
| D3 | **10 题 PHP Pass@1 = 9/10** | `D:\Python\Agent\LLM\7B\evaluation\benchmark_php_suite.py:99,140,142`（另 `benchmark_php_pristine.py` 同构） | 能（10 题，9/10=90.0%） | **C** | 比 D1 可信（PHP 未参与训练，属 OOD），但 N=10、无落盘、无大模型对照 |
| D4 | **Token 降噪 90%~96.5%** | 历史 README/USER_MANUAL（commit `12e092a`，2026-09-05）；现存 `mcp_server/server.py:97`「Token 降噪 90%+」 | 能（但语义是"省 token"） | **B-** | 与"精度/准确率"无关；且数值实为**行数占比**推算，非 tokenizer 实测（`tools/analysis_tools.py:314`、`adapters/python_adapter.py:128`） |
| D5 | **修复成功率 / 技能命中精度 = 90%** | 无 | 不能（无代码） | **D** | 全仓无任何 fixer 成功率/技能命中的统计代码；RSI 链路本身是断的（见前报告 REPORT.md） |
| D6 | **小模型 ≈ 大模型 90% 能力** | 作者口述为"设计目标" | 不能（无对照） | **D（作为实测）/ 设计目标** | 没有任何大模型对照实验，应保持"目标"表述 |

**关键推论**：作者说"精确度 90% 是经过项目实测后得出的结论"。在全部本地脚本中，**唯一能在"20 题"规模上产出 90.0% 这个整数的是 D1/D2**；而这两个指标恰恰是在**训练集前 20 条**上算出来的。所以"90% 是实测的"这句话**在字面上可能成立，在含义上不成立**——它测的是记忆，不是精度。

---

## 2. 实验协议完整还原

### 2.1 模型

| 项 | 值 | 证据（绝对路径:行） |
|---|---|---|
| 基座 | `deepseek-ai/deepseek-coder-6.7b-instruct` | `D:\Python\Agent\LLM\7B\serving\mas_service.py:46`；6 个 `adapter_config.json` 的 `base_model_name_or_path` |
| 后训练方式 | 4-bit QLoRA（NF4），Unsloth + TRL SFT | `training\legacy\refresh_all_clean_specialists.py:123-139` |
| LoRA 超参（实际权重） | **r=32, alpha=32, dropout=0**, target = q/k/v/o/gate/up/down 全线性层 | `mas_deepseek_*_7b_adapter\adapter_config.json`（6 个 adapter 全部一致） |
| 训练步数 | Developer 120 / Tester 120 / Fixer 50 / Architect 50 / Auditor 40 | `refresh_all_clean_specialists.py:107-113` |
| 学习率 / seed / dtype | 2e-4 / 42 / bf16 | `refresh_all_clean_specialists.py:148-160` |
| 训练日志（实际） | Developer `epoch=2.9268`, loss 0.847→0.333, **eval 记录数 = 0** | `outputs\mas_deepseek_developer_7b_adapter\checkpoint-120\trainer_state.json` |
| Adapter 体积 | 每个 **312,378.90 KB（≈305 MB）**，5 个共 ≈1.5 GB | 目录清单（未打开文件） |
| 合并模型 | `MAS-Coder-7B-Unified`（4 shards ≈13 GB），五 LoRA 线性凸组合（0.25/0.25/0.20/0.15/0.15）后 merge | `tools\merge_5_into_mas_coder_7b_correct.py:32-53` |

> 注意：仓库里另有两份**未用于当前 adapter** 的训练脚本（`train_specialist.py` 用 Magicoder-OSS-Instruct-75K、r=16；`train_developer_oss.py` 同样用 Magicoder）。当前 5 个 adapter 的超参与 `train_specialist.py` 不一致，而与 `refresh_all_clean_specialists.py` 完全一致（r=32/alpha=32/dropout=0/seed=42/120 步），可确定**实际权重的来源是后者**。

### 2.2 训练数据 = 评测数据（污染证据链）

| 环节 | 证据 |
|---|---|
| 训练读入 | `D:\Python\Agent\Date\dataset_developer_sft.json`（**164 条**）、`dataset_tester_sft.json`（**164 条**）→ `refresh_all_clean_specialists.py:47,65` |
| 训练产物 | 同名 adapter `mas_deepseek_developer_7b_adapter` / `..._tester_...`，`refresh_all_clean_specialists.py:108-109,175` |
| 评测读入 | **同一个文件**：`benchmark_model_suite.py:111-112`；`benchmark_developer_7b_full.py:88-89`；`archive\run_eval_fixed.py:76-77` |
| 评测取数 | `eval_count = min(20, len(dev_dataset))`，即**前 20 条**：`benchmark_model_suite.py:152`；`benchmark_developer_7b_full.py:120` |
| 数据内容 | 第 0 条 = HumanEval/0 `has_close_elements`；第 19 条 = HumanEval/19 `sort_numbers`；tester 侧按索引对齐（`tests/test_HumanEval_0.py` … `_19.py`），已抽样核对 |
| 训练覆盖 | 164 条 / (batch 1 × grad_accum 4) = 41 步/epoch；120 步 = **2.9268 epoch**，与 trainer_state 完全吻合 → **前 20 条被训练了约 3 遍** |

**结论（证据等级 A）**：`benchmark_model_suite.py` 与 `benchmark_developer_7b_full.py` 测的是**训练集前 20 条**，属样本内评测；任何 Pass@1 数字都**不能**表述为"精确度/泛化能力"。这是本次追查最重要的发现。

### 2.3 评测脚本清单

| 脚本 | 被测模型 | N | 指标 | 落盘？ | 对照 |
|---|---|---|---|---|---|
| `evaluation\benchmark_model_suite.py` | developer adapter（LoRA） | **20** | Pass@1、format_rate、TPS、VRAM | **否**（仅 print，`:195-204`） | 无 |
| `evaluation\benchmark_developer_7b_full.py` | developer adapter | **20** | Pass@1、TPS、VRAM | **否**（`:156-163`） | 无 |
| `archive\run_eval_fixed.py` | developer adapter | **5** | 通过率 | **否**（`:150`） | 无 |
| `evaluation\benchmark_php_suite.py` | developer adapter | **10** | Pass@1 | **否**（`:140-142`） | 无 |
| `evaluation\benchmark_php_pristine.py` | developer adapter | **10** | Pass@1 | **否**（`:109-111`） | 无 |
| `evaluation\benchmark_php_base_model.py` | **纯净基座**（无 LoRA） | **10** | Pass@1 | **否**（`:109-111`） | 与上面构成 base vs tuned 对照（但未落盘） |

补充：
- 数据集：Python 侧 164 条（HumanEval 派生，含 `conversations`，assistant 为 `{"code": ...}`）；PHP 侧 `D:\Python\Agent\Date\dataset_php_humaneval.json` 仅 **10 条**（`PHP_00_has_close_elements` …）。
- 解码：`temperature=0.1`（suite）/ `0.0`（full、PHP），`max_new_tokens=600~768`；**无 seed、无多次采样**。
- 验证：把生成代码与题目自带 `test_code` 拼成一个文件，`pytest -q`（Python，6s 超时）或 `php -l` + `php -d zend_assertions=1`（PHP，5s 超时）→ returncode==0 即 PASS。
- 评测是**单发**（无重试、无 MAS 流水线），不测"修复成功率"，不测"技能命中"。

### 2.4 结果文件 / 日志 / 截图 / commit 搜索

| 搜索项 | 结果 |
|---|---|
| `D:\Python\Agent\LLM` 下 `*.log/*.txt/*.csv` | **0 个** |
| `D:\Python\Agent\LLM` 下 `*result*.json / *eval*.json / *benchmark*.json / *report* / *metrics*` | **0 个**（唯一命中是数据集 `dataset_php_humaneval.json`） |
| `D:\Python\Agent` 下图片/录屏（png/jpg/gif/mp4/webm/mov/mkv） | **0 个** |
| `logs\mcp.log`（33,088 bytes，2026-09-10） | 无 `90`、无 `PASS`、无 `precision` 命中 |
| 模型卡 `README.md`（5 个 adapter + `outputs/`） | 全是 PEFT/TRL **自动模板**，Evaluation/Results 段为 `[More Information Needed]` |
| git 全历史 `-S "90%"` | 3 个 commit：`12e092a`（新增"Token 开销直降 90% ~ 96.5%"）、`27a5c82`、`11fe6df`（改名提交**删除了该句**）；均为 token 降噪，**无精度** |
| tag `v1.0.0` / `v1.1.0` / `独立模式` 的 README | 无 90 / precision / Pass 相关内容 |
| 公开录屏/链接 | 本地未发现；仓库 README 无 demo 链接；需作者提供 URL |

### 2.5 结论：数字不可追溯

作者若真跑过 `benchmark_model_suite.py`，终端会输出 `Pass@1: 18/20=90.0%`，但该脚本**没有保存任何东西**，终端关闭即消失。因此：
- "90% 曾被测出"：**C→A**（作者原始无落盘 = C；本次原脚本复跑 18/20 = A）；
- "90% 的协议是什么"：**A**（可还原到脚本与数据集）；
- "90% 意味着泛化能力"：**F（不成立）**，因为样本内。

### 2.6 本次复跑（新增实测，A 级）

作者原脚本 `benchmark_model_suite.py` 被**原样**复跑两次（同一 adapter、同一数据集、同一机器）：

| 次 | 环境 | Pass@1 | format_rate | 说明 |
|---|---|---|---|---|
| ① 失败复跑 | base conda（裸 `python` 无 pytest） | 0.0%（0/20） | 100.0% | **环境伪影**：脚本 `:145` 用裸 `python -m pytest` 落到 base env，20 次全报 `No module named pytest` |
| ② 修正复跑 | `mas-llm` env 在 PATH 最前（pytest 9.1.1） | **90.0%（18/20）** | 100.0% | **与作者的 90% 完全吻合**；失败题 = HumanEval/06、/19 |

关键结论：
- **「90%」= 20 题 HumanEval 前 20 题的 Pass@1 = 18/20 = 90.0%，可复现（A 级）**。
- 但该 20 题 = 训练集前 20 条（§2.2），故这是**样本内 Pass@1**，只能称"训练集记忆率"，不能称"精度/泛化能力"。
- 复跑同时证明：LoRA 确实挂载（`PeftModelForCausalLM`，r=32，80M trainable），0/20 与模型能力无关。
- 完整根因与修复协议：`workspaces/review-2026-11-08/rsi/EVAL-DIAGNOSIS.md`；日志 `suite20_fixed.log`。

---

## 3. 证据强度分级（逐条）

| 结论 | 等级 | 证据 |
|---|---|---|
| 本地存在可运行的 7B 多 LoRA 后训练资产 | **A** | 5 个 adapter（含 `adapter_model.safetensors` 各 ~305MB）、base 缓存 13GB（`D:\Python\HF_Cache\hub\models--deepseek-ai--deepseek-coder-6.7b-instruct`）、conda env `mas-llm`（torch 2.13.0+cu130、CUDA True、unsloth/peft/trl 可用） |
| 5 个 adapter 的实际训练脚本是 `refresh_all_clean_specialists.py` | **A** | 超参逐项吻合 + `trainer_state.json` epoch=2.9268 与 120 步/164 条×batch4 吻合 |
| 评测数据 = 训练数据前 20 条 | **A** | 训练与评测同路径同文件；`eval_count=min(20,...)`；trainer_state 证明全量数据被训练 ~2.93 epoch |
| "90%" 的具体数值 | **C→A（复现）** | 作者原始无 result/log/screenshot（C）；本人用原脚本+原 adapter 复跑得 **18/20=90.0%**（A，`suite20_fixed.log`） |
| "90%" 是 Pass@1 而非 format_rate | **C（推测）** | 两个指标都由同一脚本打印，无法区分；需作者确认分母/分子 |
| "修复成功率/技能命中精度 = 90%" | **D** | 无任何代码/数据 |
| "Token 降噪 90%~96.5%" | **B-** | 历史文档明文（`12e092a`），但为行数占比、非 token 实测，且已被 `11fe6df` 删除；现行代码仅 `server.py:97` 注释 |
| "90% 大模型能力" | **设计目标** | 无任何大模型对照实验 |

---

## 4. 主 checkout 未提交改动审计（是否有评测/90% 记录）

`git -C D:\Python\Agent\company-ai-toolkit status --porcelain`：

```
 M mcp_server/llm_provider.py
 M pyproject.toml
 M scripts/benchmark_complex_tasks.py
?? tests/test_call_site_convergence.py
?? tests/test_dependency_decl.py
?? tests/test_llm_provider_hardening.py
?? tests/test_token_budget.py
?? utils/token_budget.py
```

| 改动 | 内容 | 与 90% 的关系 |
|---|---|---|
| `mcp_server/llm_provider.py` +100 行 | 新增 `TruncatedError`、`KNOWN_ROLES`、`probe()`、`ContextBudget` 注入、`max_tokens` 由预算导出、`finish_reason=="length"` 视为失败并丢弃产物、`last_metrics`（tokens/耗时/tok-s） | **无关**。是运行时加固与成本度量，**没有评测/分数** |
| `pyproject.toml` | 增加 `openai>=1.30.0` | 无关（但说明 HEAD 的 DeepSeekProvider 依赖缺失，是新发现的打包缺口） |
| `scripts/benchmark_complex_tasks.py` | 模型名 `mas-fixer-specialist` → `mas-fixer`，注释指出服务端会静默 fallback | **相关但反向**：说明 HEAD 上这个 3-case benchmark **之前一直打到错误 adapter**（见 §5.1） |
| `utils/token_budget.py` + 4 测试 | 单一 token 预算口径、fail-closed | 无关 |
| 新增测试 | `test_call_site_convergence / test_dependency_decl / test_llm_provider_hardening / test_token_budget` | 均为工程测试，无评测结果 |

**结论**：未提交改动**不含**任何评测结果或 90% 记录；它们是"可信度修复/加固"工作，反而暴露了原 benchmark 的 adapter 路由错误。

---

## 5. 顺带确认：角色名与"坏种子"问题

### 5.1 `mas_service.py` 的真实角色名

`ADAPTER_MAP`（`serving\mas_service.py:27-33`）只有 **5 个**，全部与 adapter 目录一一对应：

| 角色名（API `model` 字段） | adapter 目录 |
|---|---|
| `mas-architect` | `mas_deepseek_architect_7b_adapter` |
| `mas-developer` | `mas_deepseek_developer_7b_adapter` |
| `mas-tester` | `mas_deepseek_tester_7b_adapter` |
| `mas-fixer` | `mas_deepseek_fixer_7b_adapter` |
| `mas-auditor` | `mas_deepseek_auditor_7b_adapter` |

**风险点（已在未提交 diff 中修复）**：服务端遇到未知 model 会**静默 fallback 到 `mas-architect`**（`mas_service.py:197`）。HEAD 版 `scripts/benchmark_complex_tasks.py` 里写的是 `mas-fixer-specialist`（不存在的角色）→ 该 benchmark 实际上一直在测 **architect** adapter，结果无效。仓库主循环的 `STATE_MODEL_MAP`（`mcp_server/llm_provider.py:87-96`）用的都是正确角色名，所以**主链路不受影响，只有这个 benchmark 脚本受影响**。

### 5.2 `find_max` / `filter_positive` 坏种子是否影响评测

- 坏种子位于 `scripts/generate_training_data.py` 的 `SEED_BANK`：`find_max` 的测试是 `assert find_max() == 5`（缺参数，必 TypeError）；`filter_positive` 的测试是 `assert filter_positive() ==`（**语法错误**，文件本身无法解析）；`php_array_filter` 同样是断句的 `assertEquals(, filterEvenNumbers())`。
- **对 7B 评测：无影响。** 评测脚本只读 `D:\Python\Agent\Date\dataset_*.json`，不 import `SEED_BANK`，也不调用 `generate_training_data.py`。
- **对数据飞轮：有影响。** 现有 `D:\Python\Agent\company-ai-toolkit\trajectories\*.jsonl` 共 10 个文件：`math_add`、`str_reverse` 各 2 个文件有 `[False, True]` 两条 step；`find_max`×3、`is_even`×1、`filter_positive`×1 **只有一条 False step**（无成功样本）。即坏种子/边界种子会稳定产出**零正样本**，且这些"模拟轨迹"本身也不是真实 LLM 修复（脚本用种子库源码冒充模型输出）。
- 结论：坏种子**不影响「90%」追查**；它只影响仓库内数据飞轮的产出质量。

---

## 6. 本地 7B 运行时资产清单

### 6.1 运行时（serving）

| 项 | 路径 | 状态 | 能否公开 |
|---|---|---|---|
| **推荐运行时** `mas_service.py` | `D:\Python\Agent\LLM\7B\serving\mas_service.py` | **可用**：4-bit NF4 加载基座，动态挂 5 个 LoRA，OpenAI 兼容 `/v1/chat/completions` + `/v1/models`，端口 8000；含断连强杀、JSON 平衡停止、开发者输出清洗、无适配器时的 fallback | 可公开（代码干净），需补 README/启动脚本 |
| 旧运行时 `serve_adapters.py` | `...\serving\serve_adapters.py` | **本机不可用**：`torch_dtype=float16` + 全量基座（`serve_adapters.py:19-24`）需 ~13GB 显存，8GB 4060 必然 OOM；另有重复 `/health` 路由（`:61` 与 `:113`）、`usage.total_tokens` 用 shape 拼接的 bug（`:111`） | 建议归档，不公开 |
| 启动方式 | `wsl` + conda env `mas-llm` + `python serving/mas_service.py`（`mas_service.py:280-281`） | 需写进 README | — |

### 6.2 模型与 adapter

| 资产 | 路径 | 大小 | 说明 |
|---|---|---|---|
| Base | `D:\Python\HF_Cache\hub\models--deepseek-ai--deepseek-coder-6.7b-instruct` | **13 GB** | 官方 `deepseek-coder-6.7b-instruct`，已缓存可离线加载 |
| 5× LoRA | `D:\Python\Agent\LLM\7B\mas_deepseek_{architect,developer,tester,fixer,auditor}_7b_adapter` | 每个 ≈305 MB | 与 `ADAPTER_MAP` 一一对应 |
| Developer 基线 | `...\mas_deepseek_developer_7b_adapter_v1_baseline` | ≈305 MB | 可作"旧版 vs 新版"对照 |
| 合并模型 | `...\MAS-Coder-7B-Unified` | **13 GB**（4 shards） | 五 LoRA 凸组合后合并；可单模型部署，但**不是** benchmark 脚本所用的 developer adapter |
| 训练中间件 | `...\outputs\*_adapter\checkpoint-*` | 各含 adapter 权重 | 只有 `trainer_state.json`（loss），**无 eval** |
| 训练脚本 | `train_specialist.py` / `train_developer_oss.py` / `training\legacy\*` | 文本 | 实际生效的是 `legacy\refresh_all_clean_specialists.py` |
| 评测脚本 | `evaluation\*.py`（6 个）、`archive\run_eval_fixed.py` | 文本 | 只 print |
| 数据集 | `D:\Python\Agent\Date\dataset_*.json` | 0.01–0.30 MB | developer/tester 各 164；architect 20；fixer 54；dpo 54；php 10 |
| 环境 | conda env `mas-llm`（WSL Ubuntu） | — | Python 3.11.15 / torch 2.13.0+cu130 / tf 5.16.1 / peft 0.20.0 / trl 0.24.0 / unsloth / bnb 0.50.1；RTX 4060 Laptop 8GB |

### 6.3 公开缺口（求职展示前必须补）

1. **无任何结果文件**：`results/*.json` + 一行命令复现脚本。
2. **无模型卡**：5 个 adapter 的 README 是空模板；应写清 base、数据（HumanEval 派生 164 条）、LoRA 超参、训练步数、**样本内/样本外**评测口径。
3. **无录屏/截图/公开链接**：本地未发现任何媒体文件，需作者提供 URL（或现场用 `mas_service.py` 演示）。
4. **无数据许可/来源说明**：HumanEval（MIT）派生数据需注明；DeepSeek-Coder 权重许可需注明。
5. **无启动脚本/依赖清单**：`environment.yml` 或 `requirements.txt`（当前 env 是手工 conda）。
6. **无对照基线**：至少要有 base（无 LoRA）与大模型两列。

---

## 7. 本次复跑结果（新增实测，A 级）

> 目的：验证作者这套脚本能否产出 90%。复跑使用作者**原脚本**（未改一行）、原 adapter、原数据集、同机 GPU。

### 7.1 两次复跑

| 次 | 环境 | Pass@1 | format_rate | 失败题 | 判定 |
|---|---|---|---|---|---|
| ① | base conda（裸 `python` 无 pytest） | 0.0%（0/20） | 100.0% | 全部 | **环境伪影，作废** |
| ② | `mas-llm` env 置 PATH 最前（pytest 9.1.1） | **90.0%（18/20）** | 100.0% | /06、/19 | **有效，与作者「90%」吻合** |

TPS 14.39 tok/s，显存峰值 4587 MB（RTX 4060 Laptop 8G）。

### 7.2 解读

- **「90%」被精确复现**：18/20 = 90.0%，来自 `benchmark_model_suite.py` 的 `Pass@1` 行。
- **但它是样本内**：该 20 题 = `dataset_developer_sft.json` 的前 20 条（HumanEval/0–19），而 adapter 正是用这 164 条训练了 ~2.93 epoch（§2.2）。
- **两题失败是真实缺陷**（不是环境）：/06 与 /19；/19 已定位为 `sort_numbers('')` → `KeyError: ''` 的空串边界 bug。
- **90% 与"大模型能力"无关**：全流程没有大模型对照；也没有 base（无 LoRA）对照（PHP 脚本有 base 对照，但无大模型、无落盘）。
- **0/20 的教训**：作者原脚本依赖 shell 已激活 conda；否则 `python -m pytest` 落到 base env 全失败。这解释了"为什么别人复现不了/没有落盘结果"。

### 7.3 若要写进简历/README 的最小口径

> 「7B QLoRA（deepseek-coder-6.7b-instruct + 5 LoRA）在 HumanEval 派生 164 题上做 SFT；用作者评测脚本复跑，**样本内** Pass@1 = 18/20 = 90.0%；尚未做留出集与大模型对照。」

（"样本内"三个字不可省；不可写成"精度 90%"。）

---

## 8. 与「90% 能力」设计目标的关系（措辞纪律）

| 场景 | 不能说 | 应该说 |
|---|---|---|
| 简历/README | 「小模型达到大模型 90% 能力」 | 「设计目标是让 7B 在窄域修复任务上接近前沿模型；**当前无对照数据**」 |
| 简历/README | 「精确度 90%（实测）」 | 「20 题 HumanEval **样本内** Pass@1 = X/20」（必须写"样本内"） |
| 面试口述 | 「我们测过，90%」 | 「90% 是 20 题样本内 Pass@1 的历史观察，未落盘；我重跑了，样本内 X%，换成留出集是 Y%」 |
| 归因 | 「90% 是因为 RSI/技能库」 | 「90% 与 RSI 无关；RSI 链路当前是断的，命中率尚无数据」 |
| 指标名 | 「精度/准确率」 | 区分 `Pass@1`（一次性通过）、`format_rate`（格式合规）、`修复成功率`（MR 级）、`技能命中精度`（技能级） |

**一句话**：`90%` 只能作为"历史观察/待复核"，不能作为"已证明的能力"；且必须与"90% 大模型能力"（设计目标）严格分开写。

---

## 9. 重建该实验的最小方案（实际环境已就绪，约 2–3 小时）

> 原估 1–2 天；本次盘点发现**环境与权重全部就绪**，只需写结果落盘与对照脚本，实际 2–3 小时可完成。

| 步骤 | 内容 | 时间 | 产出 |
|---|---|---|---|
| R0 | 复用本次复跑命令（§附录 A），固定 `HF_HOME=D:\Python\HF_Cache`、conda `mas-llm` | 0.5h | 可重复命令 |
| R1 | **样本内** 20 题（作者原脚本；注意先修 PATH） | **已完成** | **18/20=90.0%**，format 100%，失败 /06、/19 |
| R2 | **基座对照**：同脚本把 `model_path` 换成 `deepseek-ai/deepseek-coder-6.7b-instruct` | 0.5h | tuned vs base Δ |
| R3 | **真留出**：从 164 条中随机抽 20 条，从训练集剔除后**重训一个 developer adapter**（120 步，4060 约 40–60 min），再评同 20 条 | 1.5h | 唯一能称"泛化"的数字 |
| R4 | **大模型对照**：DeepSeek API 跑同 20 条（temp=0，单发） | 0.5h | 大模型 Pass@1（成本 < ¥10） |
| R5 | 落盘：`benchmarks/results/*.json` + `benchmarks/run.py` + README 表；每个数字带 N/温度/模型版本/日期 | 0.5h | 可复现证据（等级 A） |

**需要作者补充的信息（缺一不可）**
1. 当时 90% 的**分子/分母**（18/20？9/10？格式率？）与**任务集**（HumanEval 前 20？PHP 10？）。
2. 跑的是**哪个脚本**、哪天、哪台机器、模型/adapter 版本（是否 `v1_baseline`）。
3. 是否**样本内**（是否知道这 20 条在训练集里）。
4. 有没有当时的**终端输出/截图/录屏**（本地未找到）。
5. 录屏的**公开链接**（若有）。

---

## 10. 给 lead 的一句话

**90% = 训练集前 20 题的一次性通过率（18/20），已用原脚本复现（A）；它不是精度、不是泛化、没有大模型对照。本地 7B 资产真实可跑；要能写进简历，只差"留出集 + base/大模型三列对照"这一步。** 建议对外统一表述为：*「7B 多 LoRA + 本地 4-bit 部署可用；在 HumanEval 派生数据上做过样本内评测（历史上观察到 ~90%），尚无留出集与大模型对照数据，正在补。」*

---

## 附录 A：复现命令（本次实际使用）

```powershell
# Windows 侧入口（脚本在 WSL 内执行，只写 scratch 日志）
wsl.exe -d Ubuntu -e bash "/mnt/d/Python/Agent/company-ai-toolkit/.agents/worktrees/dsh-d105fa3d-5e97/workspaces/review-2026-11-08/rsi/wsl_run_suite20.sh"

# WSL 内等价命令
export HF_HOME=/mnt/d/Python/HF_Cache
export HUGGINGFACE_HUB_CACHE=/mnt/d/Python/HF_Cache/hub
~/miniconda3/envs/mas-llm/bin/python \
  /mnt/d/Python/Agent/LLM/7B/evaluation/benchmark_model_suite.py
```

## 附录 B：本次只读核查的命令与脚本

- `workspaces/review-2026-11-08/rsi/evidence_90_probe.py`（数据集/超参/trainer_state 结构核查）
- `workspaces/review-2026-11-08/rsi/wsl_env_probe.sh`（WSL 环境与基座缓存核查）
- `workspaces/review-2026-11-08/rsi/wsl_run_suite20.sh`（复跑原评测脚本）
- `workspaces/review-2026-11-08/rsi/suite20_repro.log`（复跑原始输出）

## 附录 C：本次未做/无法做的

- 不读权重（按规则）；不训练新 adapter（R3 需 1.5h GPU，留给作者/后续）。
- 未找到任何原始 90% 结果文件——该文件若存在，最可能在作者个人终端历史、录屏、或已删除的临时目录中。


