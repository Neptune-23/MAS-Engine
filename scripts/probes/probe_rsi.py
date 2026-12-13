"""端到端实测：自进化闭环在磁盘上真的能跑通吗。

不做单元级断言，全走真实文件：
    造 2 份成功遥测 -> miner 挖模式 -> synthesizer 合成补丁技能
    -> registry 装载并在真实文件上替换 -> 检查除目标行外其余字节不变
    -> 记 3 次连败 -> 验证文件被移入 _evicted 且不再加载

用法：
    .\\.venv-run\\Scripts\\python.exe scripts\\probes\\probe_rsi.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from kernel.evolution import (  # noqa: E402
    EvolvedSkillRegistry,
    SkillSynthesizer,
    TrajectoryMiner,
    is_holdout,
)

ERR = "AssertionError: assert 120.0 == 80.0"

SOURCE_SLICE = """def calculate(price, discount):
    base = price * 1.0
    return base * (1.0 + discount)


def currency():
    return 'CNY'
"""

FIXED_FILE = """def calculate(price, discount):
    base = price * 1.0
    return base * (1.0 - discount)


def currency():
    return 'CNY'
"""

# 真实目标文件：跟切片比，只是外面多了一层，函数体一致
TARGET = """# -*- coding: utf-8 -*-
import math


def calculate(price, discount):
    base = price * 1.0
    return base * (1.0 + discount)


def currency():
    return 'CNY'


def area(r):
    return math.pi * r * r
"""


def build_telemetry(root: Path) -> Path:
    telemetry = root / "telemetry"
    telemetry.mkdir(parents=True)
    for i in range(2):
        session = {
            "trace_id": f"trace_{i}",
            "final_verdict": "SUCCESS",
            "task_meta": {"language": "python"},
            "steps": [
                {
                    "role": "fixer",
                    "passed": True,
                    "error_input": ERR,
                    "source_slice": SOURCE_SLICE,
                    "response": FIXED_FILE,
                }
            ],
        }
        (telemetry / f"s{i}.json").write_text(json.dumps(session), encoding="utf-8")
    return telemetry


def main() -> int:
    sig = TrajectoryMiner.extract_error_signature(ERR)
    print(f"[1] 签名 {sig}  hold-out={is_holdout(sig)}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        telemetry = build_telemetry(root)

        miner = TrajectoryMiner(telemetry_dir=telemetry)
        patterns = miner.mine_successful_patterns(min_frequency=2, skip_holdout=False)
        print(f"[2] 挖到模式 {len(patterns)} 个")
        if not patterns:
            print("    ✗ 挖掘失败，链路中断")
            return 1

        skills = root / "skills"
        synth = SkillSynthesizer(output_skills_dir=skills)
        path = synth.synthesize_skill(patterns[0])
        print(f"[3] 合成技能: {path.name if path else 'None'}")
        if path is None:
            print(f"    ✗ 合成被拒: {synth.last_reject_reason}")
            return 1
        text = path.read_text(encoding="utf-8")
        print(f"    kind=patch, 含 EDITS={'EDITS = [' in text}, 无整文件常量={'fixed =' not in text}")

        registry = EvolvedSkillRegistry(skills_dir=skills)
        print(f"[4] 挂载技能数 {len(registry._loaded_skills)}")

        hit, fixed, skill_id = registry.try_fast_path_fix("python", ERR, TARGET)
        print(f"[5] 快车道命中={hit} skill={skill_id}")
        if not hit:
            print("    ✗ 未命中")
            return 1

        before_lines = TARGET.splitlines()
        after_lines = fixed.splitlines()
        diff = [
            (i, b, a)
            for i, (b, a) in enumerate(zip(before_lines, after_lines, strict=False))
            if b != a
        ]
        print(f"[6] 变更行数={len(diff)}  行数守恒={len(before_lines) == len(after_lines)}")
        for i, b, a in diff:
            print(f"    L{i + 1}: {b.strip()}  ->  {a.strip()}")
        if len(diff) != 1 or len(before_lines) != len(after_lines):
            print("    ✗ 不是局部补丁，判定失败")
            return 1

        # 连败淘汰
        for n in range(1, 4):
            record = registry.record_loss(sig, skill_id, note=f"probe 第 {n} 次连败")
            print(f"[7.{n}] streak={record.streak} evicted={record.evicted}")
        moved = list((skills / "_evicted").glob("*.py"))
        still_loaded = sig in registry._loaded_skills
        print(f"[8] 淘汰后文件数={len(moved)} 仍加载={still_loaded} 原文件存在={path.exists()}")

        duels = registry.ledger.records()
        holdout_flags = [d.get("is_holdout") for d in duels]
        print(f"[9] 对决账本 {len(duels)} 条  签名={sig}  holdout 标记={holdout_flags}")

        ok = len(moved) >= 1 and not still_loaded and not path.exists() and len(duels) == 3
        print("\n结果:", "全链路通过" if ok else "链路存在断点")
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
