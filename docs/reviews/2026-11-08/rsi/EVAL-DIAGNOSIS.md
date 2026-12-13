# EVAL-DIAGNOSIS：为什么「90%」评测复跑得到 0/20，以及正确协议

> 任务：task-7 补充（lead 指定 15 分钟时间盒）
> 对象：`D:\Python\Agent\LLM\7B\evaluation\benchmark_model_suite.py`（作者原始 20 题评测脚本）
> 规则：仓库零改动（复跑产生的 `unsloth_compiled_cache/` 已删除，`git status` 干净）；未读取权重
> 结论：**0/20 不是模型问题，也不是 LoRA 没挂上，而是评测脚本内部用裸 `python` 调 pytest，落到了没有 pytest 的 base conda 环境。修正 PATH 后 Pass@1 = 90.0%（18/20，18/20 通过）。**

---

## 1. 三分钟结论

| 假设 | 验证 | 结论 |
|---|---|---|
| LoRA 没挂上（lead 重点怀疑） | `type(model)=PeftModelForCausalLM`；`peft_config=['default']`；`r=32, alpha=32, target=7 层`；`trainable=80.0M / total=3582.5M` | **假设否**。adapter 已正确挂载 |
| 评测协议/测试拼接坏了 | 用数据集里的**参考解**过同一协议：HumanEval_0/12/19 **3/3 通过** | **协议本身没错** |
| pytest 不可用 | `which python`（无 env）→ `/home/neptune/miniconda3/bin/python`（3.14.6，**无 pytest**）；`python -m pytest` → `No module named pytest` | **真凶**：脚本 `:145` 用裸 `"python"` 起子进程，若 shell 没激活 `mas-llm`，每次测试都失败 → 全 FAIL |
| 模型本身对这几题是 0 分 | 用 env python 单独跑 idx=0：生成正确的 `has_close_elements`，pytest **rc=0 通过**；idx=19：真实边界 bug（`sort_numbers('')` → `KeyError: ''`） | **否**。模型有对有错，0/20 是环境伪影 |

**一句话**：第一次复跑（`suite20_repro.log`，0/20）是我 runner 的 PATH 缺陷；它不是作者原环境，也不能作为"模型 0 分"的证据。修正后重跑结果见 §3。

---

## 2. 证据链

### 2.1 adapter 是否生效（直接反证 lead 的怀疑）

诊断脚本：`workspaces/review-2026-11-08/rsi/evidence_90_zero_diagnose.py`（只读，输出见 `zero_diagnose.log`）

```
type(model) = PeftModelForCausalLM
is PeftModel = True
peft_config keys = ['default']
r = 32 alpha = 32 targets = {'up_proj','q_proj','k_proj','down_proj','o_proj','v_proj','gate_proj'}
active adapter = default
params total=3582.5M trainable=80.0M
```

→ `FastLanguageModel.from_pretrained(adapter目录)` **确实**加载为 PEFT 模型，80.0M 可训练参数与 r=32 的 LoRA 规模一致（不是 base 的 0）。

### 2.2 单题复核（同协议）

| 题 | 模型生成 | pytest | 判定 |
|---|---|---|---|
| HumanEval/0 `has_close_elements` | 正确（双循环 + `abs(a-b) < threshold`，含 docstring） | **rc=0 PASS** | 模型会做 |
| HumanEval/19 `sort_numbers` | 正确主逻辑，但 `numbers.split(' ')` 对空串产生 `['']` → `num_map['']` | rc=1，`KeyError: ''` | **真实边界缺陷**，不是环境问题 |

→ 有对有错，符合"一个被 SFT 过但仍会犯边界错误"的模型表现，不是系统性 0。

### 2.3 0/20 的直接原因

`benchmark_model_suite.py:145`：

```python
res = subprocess.run(["python", "-m", "pytest", "-q", test_file_path], cwd=tmpdir, env=env, timeout=6)
```

- 我第一版 runner 用 `~/miniconda3/envs/mas-llm/bin/python` 直接执行脚本，**没有把 env/bin 放进 PATH**；
- 脚本内部起子进程用的裸 `"python"` 于是解析到 `/home/neptune/miniconda3/bin/python`（base，3.14.6，**无 pytest**）；
- 每次 `pytest` 都返回非零（`No module named pytest`），`verify_code_sandbox` 一律 `return False` → 20/20 FAIL；
- `format_rate` 只看生成文本里有没有 `"def "`，与 pytest 无关，所以是真实的 100%。

**根因等级：A（命令可复现：`/home/neptune/miniconda3/bin/python -m pytest --version` → `No module named pytest`；`which python` → base）。**

---

## 3. 修正后的重跑（同一脚本，只改 PATH）

命令（`wsl_run_suite20_fixed.sh`）：

```bash
export PATH="$HOME/miniconda3/envs/mas-llm/bin:$PATH"
python -m pytest --version          # 必须能打出 pytest 版本
python /mnt/d/Python/Agent/LLM/7B/evaluation/benchmark_model_suite.py
```

结果（`suite20_fixed.log`）：

| 指标 | 第一次（PATH 错误，作废） | 第二次（PATH 正确） |
|---|---|---|
| Pass@1 | 0.0%（0/20） | **90.0%（18/20）** |
| format_rate | 100.0% | 100.0% |
| TPS | 14.80 | 14.39 |
| VRAM | 4587 MB | 4587.43 MB |
| 环境 | base python 3.14.6（**无 pytest**） | mas-llm env python 3.11.15 + pytest 9.1.1 |

> 解读：**90% 被原样复现**：`benchmark_model_suite.py` 在当前 artifacts 上就是 18/20=90.0%，两题失败为 HumanEval/06、/19（/19 已定位为 `sort_numbers(\"\")` 的 `KeyError` 边界 bug）。但 20 题全部来自训练集，故这是**样本内 Pass@1**，不是泛化精度。

---

## 4. 对「90%」的影响

1. **当前 artifacts 的复跑结果 = 90.0%（18/20）**：**「90%」可复现**，但它是**样本内** Pass@1（前 20 题在训练集里，训练 ~2.93 epoch），不是泛化精度；两题失败为 HumanEval/06、/19。
2. 无论哪种，**90% 都不能表述为"精度/泛化能力"**：
   - 样本内 → 只能叫"训练集记忆率"；
   - 且评测脚本仍是**单发、无 seed、无重试、无大模型对照**。
3. **0/20 的事件本身有叙事价值**：它说明作者原评测脚本**不可开箱复跑**（依赖 shell 已激活 conda），这正好解释了"为什么没有落盘结果/别人复现不了"。这一点应写进 README 的 Known Issues。

---

## 5. 修复后的评测协议（建议作者直接采用）

### 5.1 必须修的 5 个点

| # | 问题 | 修法 |
|---|---|---|
| 1 | 脚本内裸 `python` | 改 `sys.executable`（`benchmark_model_suite.py:145`、`benchmark_developer_7b_full.py:113`、`run_eval_fixed.py:140`） |
| 2 | 只 print、不落盘 | 末尾 `json.dump({"pass@1":..., "format_rate":..., "items":[...]})` 到 `evaluation/results/<timestamp>.json`；每题的 PASS/FAIL + 错误摘要都进 items |
| 3 | 样本内评测 | 增加 `--split holdout`：训练时保留 20 条不进训练；或至少换 HumanEval 后 20 条并在 README 标注"仍为样本内" |
| 4 | 6s pytest 超时 | 改 30s（首题冷启动可能 >6s，会误判） |
| 5 | 无基线与大模型对照 | 同协议跑 base（无 LoRA）与 DeepSeek API；三列并排（base / 7B-LoRA / 大模型） |

### 5.2 一条命令复现的目标形态

```bash
python evaluation/benchmark_model_suite.py \
  --model mas_deepseek_developer_7b_adapter \
  --split holdout --n 20 --temperature 0 --out results/dev_holdout_20.json
# 输出：{"pass@1": 0.xx, "n": 20, "split": "holdout", "model_sha": "...", "date": "..."}
```

### 5.3 评测协议模板（写进 README）

> **协议**：HumanEval（或 HumanEval 派生）20 题，`temperature=0`，单发，`max_new_tokens=768`；生成代码与官方测试拼接后 `pytest -q`（30s 超时）；任务级 Pass@1 = 全绿任务/总任务；同时报告 base / 7B-LoRA / 大模型三列；训练/评测数据必须给出是否同源。

---

## 6. 清理与合规

- 首次复跑在 worktree 根生成的 `unsloth_compiled_cache/`（47 个文件，unsloth 缓存）**已删除**；`git status --porcelain` 为空。
- 本诊断未修改仓库任何文件；临时文件均在系统 tmp / scratch。
- 未读取任何 `*.safetensors/*.bin/*.pt/*.gguf/*.pth`。

## 7. 复现命令

```powershell
# 修正版 20 题（PATH 正确）
wsl.exe -d Ubuntu -e bash "/mnt/d/Python/Agent/company-ai-toolkit/.agents/worktrees/dsh-d105fa3d-5e97/workspaces/review-2026-11-08/rsi/wsl_run_suite20_fixed.sh"
# 单题/adapter 诊断
wsl.exe -d Ubuntu -e bash ".../rsi/wsl_run_zero_diagnose.sh"
```

相关日志：
- 作废：`workspaces/review-2026-11-08/rsi/suite20_repro.log`（0/20，PATH 错误）
- 修正：`workspaces/review-2026-11-08/rsi/suite20_fixed.log`
- 诊断：`workspaces/review-2026-11-08/rsi/zero_diagnose.log`


