# RSI 自进化：从「能跑」到「可信」

> 对应 `plan_v1.md` 的 P1–P3。本文只记录**已经落盘并可验证**的部分，
> 没做的单独列在最后一节，不混在成绩里。

## 一、改造前的三个致命缺陷

旧实现三件套（`miner` / `synthesizer` / `registry`）形状完整，但结论不可信：

| 缺陷 | 具体表现 | 后果 |
| --- | --- | --- |
| 合成器产出整文件常量 | `fixed = """<整份历史响应>"""`，忽略目标源码 | 命中即把当前文件替换成「另一个文件的旧内容」，同签名不同文件必毁 |
| 没有种群与淘汰 | `sig -> callable` 单槽，命中不记胜负 | 技能只增不减，错的下不了台，越用越糟 |
| 没有 hold-out | 所有成功轨迹都进训练 | 用考卷当教材，胜率是自我催眠 |

第三条在 `plan_v1` 里是硬规矩：**"没有 hold-out，就没有演化，只有自我催眠"**。

## 二、现在长什么样

```
kernel/evolution/
├── patch.py        从（旧切片, 修复结果）抽最小替换对，拒绝不可靠的修复
├── miner.py        找候选；跳过 hold-out 签名与已淘汰轨迹
├── synthesizer.py  编译成 EDITS 技能文件（局部补丁，不是整文件常量）
├── pool.py         种群状态、对决账本、hold-out 判定
└── registry.py     决定谁上台、记胜负、执行淘汰
```

### patch.py：只接受「能唯一定位」的替换

四条判定，任一不满足就拒绝合成：

1. 行级相似度 ≥ 0.35（低于这个值判定为「重写了整份文件」）；
2. 只允许 `replace`，出现纯 `insert` / `delete` 一律拒绝（没有锚点，会插错位置）；
3. 替换块不触及源码切片末尾（切片按 500 字符截断，末行可能被切断）；
4. 替换块 ≤ 8 个（改动过于分散说明不是同一个 bug）。

实测拒绝理由会原样打印（`skill_rejected` 事件），"学不到"和"坏了没人发现"必须能分开。

### 技能文件变成可重放的补丁

```python
SKILL_META = {..., "kind": "patch", "source_trajectory_id": "trace_001", ...}
EDITS = [("    return base * (1.0 + discount)", "    return base * (1.0 - discount)")]

def execute_macro_fix(source_content, error_context):
    for old, new in EDITS:
        if source_content.count(old) != 1:   # 锚点不唯一就整体放弃
            return False, source_content
        source_content = source_content.replace(old, new, 1)
    return True, source_content
```

`count(old) != 1` 这一条是关键：同一段代码在文件里出现两次时，替换哪一处都是猜。

### pool.py：种群、账本、淘汰

- `SkillState`：每个技能一条 `wins / losses / streak / evicted_at`；
- `DuelLedger`：`data/rsi/duels.jsonl`，append-only，每条带 `is_holdout` 与双方 `skill_id`；
- `is_holdout(sig)`：签名十六进制值对 5 取模，余 0 即 20% 永不进 miner；
- 连败 3 次（`EVICT_AFTER`）→ 标记 `evicted_at` → 技能文件移入 `_evicted/` → 不再加载。

### 版本与快照（本轮新增）

- `SkillRecord` 增 `version` 与 `content_sha`。版本按**签名**单调递增：内容变了才 +1，
  且新号一定大于该签名已用过的最高号（`max_version + 1`）。淘汰记录留在账本里，
  所以被淘汰的 v1 不会被后来的技能复用——账本上的 v3 永远指同一份内容。
  因为按签名计数，换内容时会跳号（v1 → v3 而 v2 属于同签名的另一个候选），这是
  有意的：宁可跳号，也不许一号两用。
- `archive_skill()`：内容寻址快照，路径 `<skills>/_state/snapshots/<sig>/<sha12>/skill.py`
  加一份 `manifest.json`（skill_id / version / 来源路径 / 时间 / 原因）。同内容重复归档
  直接复用，结构上就不存在「覆盖已有快照」。
- **快照门**：两个会改动线上状态的位置都必须先存档，失败即中止——
  `SkillSynthesizer.synthesize_skill()` 覆盖同名文件之前（失败则 `last_reject_reason`
  记「旧技能快照写入失败，放弃覆盖」并返回 `None`）；
  `EvolvedSkillRegistry.reload_skills()` 把 incumbent 换给另一个 skill_id 之前
  （失败则留在旧 incumbent，并往 `promotion_blocked` 记一条，session 打
  `skill_promotion_blocked` 事件）。
- `incumbents` 映射随 `skills_state.json` 一起落盘（`signature -> skill_id + version`）。
  不落盘的话每次重启都从空开始，就没有「之前是谁」可比，快照门永远不触发。

### registry.py：线上只用 incumbent

同一签名允许多个候选，但**快车道只走 incumbent**（胜率 → 胜场 → skill_id 稳定排序）。
挑战者要上位必须先在账本里赢过它，与 `plan_v1` 的"离线对决、线上只用 incumbent"一致。

`reload_skills()` 是唯一产生状态切换的地方（`record_duel` 只记账不换人，避免任务中途
换技能），所以晋升门只放在这里就够：换人 → 先给下台者存档 → 存档失败就不换。

## 三、胜负口径

`runtime/session.py` 新增 `_settle_duels()`，在 `_finish` 里先于 `_evolve_skills()` 执行：

- 只有「命中过快车道」的步骤参与记账；
- **赢**的唯一条件是：该步是收尾最后一步，且整任务最终 `TASK_FINISHED: SUCCESS`；
- 其余（中途命中、命中后仍失败、被人工中断）一律记负；
- 判定不复用 `_record_telemetry` 回填的 `passed` 字段——归档异常时不至于把胜负判反。

telemetry step 现在会写 `skill_id` 与 `signature`，赛后能归因到具体技能；旧实现只写 `via`，不知道是谁上的场。

## 四、实测

### 单元/契约测试

`tests/test_rsi_evolution.py` 20 个用例：

| 用例 | 验证点 |
| --- | --- |
| `test_extract_single_edit_from_interior_change` | 只改了中间一行时抽出 1 个替换块 |
| `test_reject_whole_file_rewrite` | 相似度低 → 拒绝，理由是「整文件重写」 |
| `test_reject_pure_insert` | 纯插入 → 拒绝 |
| `test_reject_boundary_change` | 改在切片末行 → 拒绝（截断不可信） |
| `test_synthesized_skill_replaces_exactly_once` | 命中替换后与期望完全一致；锚点出现两次时整体放弃 |
| `test_synthesizer_refuses_rewrite` | 相似度低的模式不会产出技能文件 |
| `test_skill_state_evicts_after_consecutive_losses` | 连败到阈值写入 `evicted_at` 且持久化 |
| `test_win_resets_streak` | 一胜清零连败计数 |
| `test_incumbent_prefers_higher_win_rate` | 两个候选时胜率高的上台 |
| `test_eviction_moves_file_out_of_load_path` | 淘汰后文件移入 `_evicted/`、移出加载表 |
| `test_duel_ledger_marks_holdout` | 账本落盘带 `is_holdout` 与时间戳 |
| `test_miner_skips_holdout_samples` | hold-out 签名不入训练集 |
| `test_miner_skips_evicted_trajectory` | 已淘汰技能的来源轨迹跳过（淘汰即回滚） |
| `test_version_increases_only_on_content_change` | 内容没变不涨版本，换了内容才涨，且落盘 |
| `test_version_never_reused_after_eviction` | 淘汰的 v1 不被后来的新技能复用 |
| `test_incumbent_survives_restart` | incumbent 与版本随状态文件持久化 |
| `test_synthesizer_snapshots_before_overwrite` | 覆盖前旧字节进快照，快照内容 == 覆盖前内容 |
| `test_synthesizer_aborts_when_snapshot_fails` | 快照写不了就不覆盖，原文件字节不变 |
| `test_promotion_snapshots_outgoing_incumbent` | 换人前给下台者存档；重复加载不重复存 |
| `test_promotion_aborted_when_snapshot_fails` | 快照失败则挑战者不上台，incumbent 不变 |

全量基线：**206 passed**（原 199 + 本轮 7），`ruff check kernel runtime tests scripts` 全绿。

### 磁盘级端到端（`scripts/probes/probe_rsi.py`）

```
[1] 签名 46771eeea4e4  hold-out=False
[2] 挖到模式 1 个
[3] 合成技能: auto_skill_python_46771eeea4e4.py   kind=patch, 无整文件常量
[4] 挂载技能数 1
[5] 快车道命中=True
[6] 变更行数=1  行数守恒=True
    L7: return base * (1.0 + discount)  ->  return base * (1.0 - discount)
[7] streak=1 → 2 → 3, evicted=True
[8] 淘汰后文件数=1 仍加载=False 原文件存在=False
[9] 对决账本 3 条  holdout 标记=[False, False, False]

[10] 晋升、快照与版本
    [10.1] 首任 incumbent=pat_old version=1
    [10.2] 换人后 incumbent=pat_zulu  快照 1 份  内容等于覆盖前原字节=True  被拒=0
    [10.3] 内容变更后 pat_old 版本 1 -> 3（只增，可跳号）
    [10.4] incumbent 版本记录=2
    [10.5] 签名内版本 [2, 3]  无重复=True
结果: 全链路通过
```

这组数字的意义：**只改了 1 行、文件行数不变、其余字节不动**——这正是旧实现做不到的。

## 五、真实数据现状（必须说明）

`data/telemetry` 现有 56 个会话、55 个 SUCCESS，但**只有 2 条 step，且都是失败任务里的**：

- 55 个 SUCCESS 全部 `project_name='proj'`、`steps=0` —— 是"steps 恒空"那段时间留下的旧测试残留；
- 唯一有 step 的是 `standalone_1797151724`（FAILED，2 步，`applied=True / passed=False`）。

结论：**闭环已经通了，但原料是 0**。要等真实任务跑出「成功 + 有 fixer 步骤」的轨迹，
才会有第一批技能。这不是缺陷，是时序问题；把 `min_frequency` 降到 1 也挖不出东西。

## 六、还没做的（对照 plan_v1）

| plan_v1 条目 | 状态 | 说明 |
| --- | --- | --- |
| `SkillPool(incumbent, challenger)` | ✅ | 已实现，账本驱动 |
| hold-out 隔离（签名 mod 5） | ✅ | 已实现，miner 跳过 |
| 对决记账 + 连败淘汰 + 回滚 | ✅ | 已实现，带回滚轨迹 |
| 挑战者来源：同签名第二条轨迹 | ✅ | 靠 miner 聚类，天然多候选 |
| 挑战者来源：AST 变异 | ❌ | 未做 |
| 挑战者来源：7B 批量提案 | ❌ | 未做 |
| 夜间 cron 离线跑批对决 | ❌ | 现在是线上即时记账，不是独立跑批 |
| 1000 次对决的胜率里程碑 | ❌ | 没有数据，无从统计 |

要做 AST 变异和离线跑批，前置条件是先有真实技能产出；现在池子是空的，先把对决真的跑起来比扩通道更值得。

## 七、命令

```powershell
# 端到端探针（不依赖模型，纯磁盘验证）
.\.venv-run\Scripts\python.exe scripts\probes\probe_rsi.py

# 契约测试
.\.venv-run\Scripts\python.exe -m pytest tests\test_rsi_evolution.py -q

# 看池子与账本
Get-Content data\rsi\duels.jsonl -Tail 10
Get-Content kernel\skills\_state\skills_state.json
```
