"""自进化闭环的契约测试。

四件事必须成立，否则这套机制就是自我催眠：
1. 只合成「能在原文里唯一定位」的局部补丁，整文件重写一律拒绝；
2. 同一签名允许多个候选，但线上只走 incumbent；
3. 命中后按最终结论记胜负，连败到阈值要真的下架；
4. hold-out 样本只评估不训练。
"""

import json
import sys
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))

from kernel.evolution.miner import InducedPattern, TrajectoryMiner
from kernel.evolution.patch import extract_edits
from kernel.evolution.pool import EVICT_AFTER, DuelLedger, SkillState, is_holdout
from kernel.evolution.registry import EvolvedSkillRegistry
from kernel.evolution.synthesizer import SkillSynthesizer

SOURCE = """def apply_discount(price, discount):
    return price * (1.0 + discount)


def total(items):
    return sum(items)
"""

FIXED = """def apply_discount(price, discount):
    return price * (1.0 - discount)


def total(items):
    return sum(items)
"""


def _pattern(**overrides) -> InducedPattern:
    base = dict(
        pattern_id="pat_python_abcdef123456",
        language="python",
        error_signature="abcdef123456",
        error_sample="AssertionError: assert 120.0 == 80.0",
        source_slice=SOURCE,
        fixed_code=FIXED,
        occurrence_count=3,
        sample_trace_id="trace_001",
    )
    base.update(overrides)
    return InducedPattern(**base)


# ------------------------------------------------------------ 补丁抽取

def test_extract_single_edit_from_interior_change():
    result = extract_edits(SOURCE, FIXED)
    assert result.ok
    assert len(result.edits) == 1
    old, new = result.edits[0].as_tuple()
    assert "+ discount" in old
    assert "- discount" in new


def test_reject_whole_file_rewrite():
    """相似度过低 = 模型重写了一份文件，不是修了几行。"""
    result = extract_edits(
        "def a():\n    return 1\n",
        "import os\n\nclass Z:\n    def run(self):\n        return os.sep\n",
    )
    assert not result.ok
    assert "整文件重写" in result.reason


def test_reject_pure_insert():
    """纯插入没有锚点，命中了会插到错误位置。"""
    inserted = "def apply_discount(price, discount):\n    assert price >= 0\n    return price * (1.0 + discount)\n\n\ndef total(items):\n    return sum(items)\n"
    result = extract_edits(SOURCE, inserted)
    assert not result.ok
    assert "insert" in result.reason


def test_reject_boundary_change():
    """切片按 500 字符截断，末行不可信，改在末行就不能合成。"""
    changed_tail = SOURCE.replace("return sum(items)", "return sum(items) + 1")
    result = extract_edits(SOURCE, changed_tail)
    assert not result.ok
    assert "截断边界" in result.reason


# ------------------------------------------------------------ 合成与执行

def test_synthesized_skill_replaces_exactly_once(tmp_path):
    synth = SkillSynthesizer(output_skills_dir=tmp_path / "skills")
    path = synth.synthesize_skill(_pattern())
    assert path is not None

    sys.path.insert(0, str(path.parent))
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("sk1", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        ok, fixed = mod.execute_macro_fix(SOURCE, {"error": "x"})
        assert ok and fixed == FIXED

        # 锚点出现两次时不替换，避免打在错误位置
        doubled = SOURCE + "\n" + "def apply_discount(price, discount):\n    return price * (1.0 + discount)\n"
        ok2, same = mod.execute_macro_fix(doubled, {"error": "x"})
        assert ok2 is False and same == doubled
    finally:
        sys.path.remove(str(path.parent))


def test_synthesizer_refuses_rewrite(tmp_path):
    synth = SkillSynthesizer(output_skills_dir=tmp_path / "skills")
    assert synth.synthesize_skill(_pattern(fixed_code="import os\nprint(os.sep)\n")) is None
    assert synth.last_reject_reason


# ------------------------------------------------------------ 种群与淘汰

def test_skill_state_evicts_after_consecutive_losses(tmp_path):
    state = SkillState(tmp_path / "state.json")
    state.upsert("pat_a", "sig1", "/tmp/a.py")
    for _ in range(EVICT_AFTER):
        rec = state.apply_loss("pat_a")
    assert rec.evicted
    assert rec.streak >= EVICT_AFTER
    state.save()

    reloaded = SkillState(tmp_path / "state.json")
    assert reloaded.get("pat_a").evicted


def test_win_resets_streak(tmp_path):
    state = SkillState(tmp_path / "state.json")
    state.upsert("pat_a", "sig1", "/tmp/a.py")
    state.apply_loss("pat_a")
    state.apply_loss("pat_a")
    state.apply_win("pat_a")
    assert state.get("pat_a").streak == 0


def test_incumbent_prefers_higher_win_rate(tmp_path):
    skills = tmp_path / "skills"
    skills.mkdir()
    sig = "abcdef123456"
    for pid, _rank in (("pat_low", 0), ("pat_high", 3)):
        (skills / f"auto_skill_python_{pid}.py").write_text(
            f'''SKILL_META = {{
    "pattern_id": "{pid}",
    "language": "python",
    "error_signature": "{sig}",
}}
EDITS = []


def execute_macro_fix(source_content, error_context):
    return False, source_content
''',
            encoding="utf-8",
        )
    state = SkillState(skills / "_state" / "skills_state.json")
    state.upsert("pat_low", sig, str(skills / "auto_skill_python_pat_low.py"))
    state.upsert("pat_high", sig, str(skills / "auto_skill_python_pat_high.py"))
    for _ in range(3):
        state.apply_win("pat_high")
    state.apply_win("pat_low")
    state.save()

    reg = EvolvedSkillRegistry(skills_dir=skills)
    assert reg.state.incumbent(sig).skill_id == "pat_high"
    assert reg._loaded_skills[sig][0]["pattern_id"] == "pat_high"


def test_eviction_moves_file_out_of_load_path(tmp_path):
    skills = tmp_path / "skills"
    skills.mkdir()
    skill = skills / "auto_skill_python_deadbeef0000.py"
    skill.write_text(
        '''SKILL_META = {
    "pattern_id": "pat_dead",
    "language": "python",
    "error_signature": "deadbeef0000",
}
EDITS = []


def execute_macro_fix(source_content, error_context):
    return False, source_content
''',
        encoding="utf-8",
    )
    reg = EvolvedSkillRegistry(skills_dir=skills)
    for _ in range(EVICT_AFTER):
        reg.record_loss("deadbeef0000", "pat_dead", note="快车道命中但最终未通过")

    assert not skill.exists()
    assert (skills / "_evicted").exists()
    assert "deadbeef0000" not in reg._loaded_skills


def test_duel_ledger_marks_holdout(tmp_path):
    ledger = DuelLedger(tmp_path / "duels.jsonl")
    holdout_sig = None
    for i in range(1000):
        sig = f"{i:012x}"
        if is_holdout(sig):
            holdout_sig = sig
            break
    assert holdout_sig is not None

    ledger.append({"signature": holdout_sig, "winner_id": "pat_x", "winner_kind": "incumbent"})
    ledger.append({"signature": "fffffffffffffa", "winner_id": "pat_y", "winner_kind": "incumbent"})

    recs = ledger.records()
    assert len(recs) == 2
    assert recs[0]["is_holdout"] is True
    assert "ts" in recs[0]


# ------------------------------------------------------------ hold-out 隔离

def test_miner_skips_holdout_samples(tmp_path):
    telemetry = tmp_path / "telemetry"
    telemetry.mkdir()
    err = "AssertionError: assert 120.0 == 80.0"
    sig = TrajectoryMiner.extract_error_signature(err)
    assert is_holdout(sig) is False, "本用例需要非 hold-out 签名，换一条样本"

    session = {
        "trace_id": "trace_1",
        "final_verdict": "SUCCESS",
        "task_meta": {"language": "python"},
        "steps": [
            {
                "role": "fixer",
                "passed": True,
                "error_input": err,
                "source_slice": SOURCE,
                "response": FIXED,
            }
        ],
    }
    (telemetry / "s1.json").write_text(json.dumps(session), encoding="utf-8")

    miner = TrajectoryMiner(telemetry_dir=telemetry)
    assert len(miner.mine_successful_patterns(min_frequency=1)) == 1
    assert len(miner.mine_successful_patterns(min_frequency=1, skip_holdout=True)) == 1

    # 构造一条 hold-out 签名，确认被过滤
    # 注意：签名会把数字归一成 N，所以样本必须靠「非数字」变化来区分
    holdout_err = None
    for k in range(1, 2000):
        candidate = "AssertionError: assert " + "a" * k
        if is_holdout(TrajectoryMiner.extract_error_signature(candidate)):
            holdout_err = candidate
            break
    assert holdout_err is not None
    session["steps"][0]["error_input"] = holdout_err
    (telemetry / "s2.json").write_text(json.dumps(session), encoding="utf-8")

    patterns = miner.mine_successful_patterns(min_frequency=1, skip_holdout=True)
    assert all(p.pattern_id != f"pat_python_{TrajectoryMiner.extract_error_signature(holdout_err)}" for p in patterns)


def test_miner_skips_evicted_trajectory(tmp_path):
    telemetry = tmp_path / "telemetry"
    telemetry.mkdir()
    err = "TypeError: unsupported operand type(s) for +: int and str"
    session = {
        "trace_id": "trace_bad",
        "final_verdict": "SUCCESS",
        "task_meta": {"language": "python"},
        "steps": [
            {"role": "fixer", "passed": True, "error_input": err, "source_slice": SOURCE, "response": FIXED}
        ],
    }
    (telemetry / "s1.json").write_text(json.dumps(session), encoding="utf-8")

    miner = TrajectoryMiner(telemetry_dir=telemetry)
    assert len(miner.mine_successful_patterns(min_frequency=1, skip_holdout=False)) == 1
    assert miner.mine_successful_patterns(min_frequency=1, evicted_trajectories={"trace_bad"}) == []
