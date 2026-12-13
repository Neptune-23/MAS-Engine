# -*- coding: utf-8 -*-
"""
RSI 机制只读探针（不修改仓库；所有输出写入临时目录与本 scratch）。
复现三件事：
  A. server.py 主循环传给 TelemetryCollector 的 steps 恒为 []，因此 TrajectoryMiner 永远挖不到模式。
  B. extract_error_signature 把数字泛化成 N，导致不同 bug 落到同一签名（跨 bug 碰撞）。
  C. SkillSynthesizer 合成的是“整文件替换”常量，忽略 source_content，同签名不同文件会被原样覆盖。
"""
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from kernel.evolution.miner import TrajectoryMiner  # noqa: E402
from kernel.evolution.registry import EvolvedSkillRegistry  # noqa: E402
from kernel.evolution.synthesizer import SkillSynthesizer  # noqa: E402
from utils.telemetry import TelemetryCollector  # noqa: E402

print("=" * 72)
print("A. 端到端：按 server.py 方式归档(steps=[]) 后，挖掘结果")
print("=" * 72)
with tempfile.TemporaryDirectory() as td:
    tel = Path(td) / "telemetry"
    coll = TelemetryCollector(data_dir=str(tel))
    # server.py:606-614 传入的 steps=telemetry_steps，而 telemetry_steps 在 187 行初始化后从未被 append
    coll.record_task_session(
        task_id="standalone_demo",
        project_name="demo",
        language="python",
        task_description="assert 120.0 == 80.0",
        is_create_mode=False,
        steps=[],  # <-- 关键：真实运行路径恒为空
        final_verdict="SUCCESS",
    )
    sessions = list(tel.glob("*.json"))
    miner = TrajectoryMiner(telemetry_dir=tel)
    pats = miner.mine_successful_patterns(min_frequency=1)
    print(f"磁盘会话数 = {len(sessions)}; 挖出的模式数 = {len(pats)}")
    print("结论：主循环的成功轨迹进不了挖掘器 => ‘在线轨迹挖掘’在当前接线方式下恒为空操作。")

print()
print("=" * 72)
print("B. 错误签名碰撞")
print("=" * 72)
errs = [
    "AssertionError: assert 120.0 == 80.0",
    "AssertionError: assert 3.5 == 7.0",
    "AssertionError: assert 999 == 1",
]
sigs = {e: TrajectoryMiner.extract_error_signature(e) for e in errs}
for e, s in sigs.items():
    print(f"{s}  <-  {e}")
print(f"三条互不相关的断言错误是否同签名: {len(set(sigs.values())) == 1}")
print("说明：miner.py:43/47 把数字替换为 N，仅保留错误类型与算子结构。")

print()
print("=" * 72)
print("C. 合成技能 = 整文件常量替换（忽略输入源码）")
print("=" * 72)
with tempfile.TemporaryDirectory() as td:
    tel = Path(td) / "telemetry"
    skills = Path(td) / "skills"
    tel.mkdir(parents=True)
    skills.mkdir(parents=True)
    # 手工构造一条“成功会话”，模拟 telemetry 被正确填充后的样子
    session = {
        "trace_id": "trace_probe_001",
        "final_verdict": "SUCCESS",
        "task_meta": {"language": "python", "task_description": "assert 120.0 == 80.0"},
        "steps": [
            {
                "step_idx": 1,
                "role": "fixer",
                "passed": True,
                "error_input": "AssertionError: assert 120.0 == 80.0",
                "source_slice": "def calculate(price, discount):\n    return price * (1.0 + discount)\n",
                "response": "def calculate(price, discount):\n    return price * (1.0 - discount)\n",
            }
        ],
    }
    import json

    (tel / "session_1.json").write_text(json.dumps(session), encoding="utf-8")
    miner = TrajectoryMiner(telemetry_dir=tel)
    pats = miner.mine_successful_patterns(min_frequency=1)
    syn = SkillSynthesizer(output_skills_dir=skills)
    fp = syn.synthesize_skill(pats[0])
    print(f"挖出模式 {len(pats)} 条; 合成技能文件: {fp.name if fp else None}")

    reg = EvolvedSkillRegistry(skills_dir=skills)
    other_source = "def add(a, b):\n    return a + b\n"
    hit, fixed, sid = reg.try_fast_path_fix(
        language="python",
        error_message="AssertionError: assert 3.5 == 7.0",  # 不同 bug，同签名
        source_content=other_source,
    )
    print(f"另一文件(不同 bug, 同签名) 是否命中: hit={hit}, skill_id={sid}")
    print(f"输入源码: {other_source!r}")
    print(f"返回源码: {fixed!r}")
    print(f"返回内容是否等于被写入文件的整文件替换: {fixed == pats[0].fixed_code.strip()}")
    print("说明：synthesizer.py:40-47 直接返回常量 fixed，未使用 source_content / error_context。")

print()
print("=" * 72)
print("D. 大规模污染推演：签名空间与技能数量")
print("=" * 72)
print("技能文件名为 auto_skill_{lang}_{sig}.py（synthesizer.py:17-18），同签名后写覆盖前写；")
print("无上限、无淘汰、无版本、无 provenance 字段（registry.py:31-37 只读 pattern_id/lang/signature）。")
