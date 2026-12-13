"""HARNESS.md 单文件回填的行为契约。

用户要求：只能有一份 HARNESS.md，每轮任务结束原地回填、带时间戳；
同一结论重复出现必须合并计数，不能生成一堆相似文件。
"""

from __future__ import annotations

import os

from runtime.lineage import (
    FILE_NAME,
    SECTION_BLOCKED,
    SECTION_EFFECTIVE,
    SECTION_WATCH,
    HarnessLedger,
    derive_rules,
    write_harness_ledger,
)


def _ev(seq: int, kind: str, payload: dict | None = None) -> dict:
    return {"seq": seq, "kind": kind, "payload": payload or {}}


SUCCESS_EVENTS = [
    _ev(1, "task_created", {"goal": "写 utils.py"}),
    _ev(2, "stage_change", {"to": "code_construction"}),
    _ev(3, "stage_change", {"to": "web_testing"}),
    _ev(4, "verdict", {"kind": "test", "passed": True}),
    _ev(5, "stage_change", {"to": "delivery_completed"}),
    _ev(6, "task_finished", {"verdict": "SUCCESS", "iterations": 3}),
]

FAILED_EVENTS = [
    _ev(1, "stage_change", {"to": "web_testing"}),
    _ev(2, "verdict", {"kind": "test", "passed": False}),
    _ev(3, "stage_change", {"to": "self_healing"}),
    _ev(4, "llm_error", {"stage": "self_healing", "error": "截断"}),
    _ev(5, "patch_applied", {"status": "blocked", "reason": "纯字典字面量"}),
    _ev(6, "stage_change", {"to": "human_interrupt"}),
]


# ---------------------------------------------------------------- 派生规则


def test_derive_success_produces_effective_rule():
    rules = derive_rules(SUCCESS_EVENTS, goal="写 utils.py", verdict="SUCCESS", iterations=3)

    assert rules, "成功任务必须沉淀至少一条有效做法"
    assert any(r.section == SECTION_EFFECTIVE and r.title == "先验证后交付" for r in rules)
    assert all(r.ts for r in rules), "每条规则都要有时间戳"
    assert all("｜" not in r.rule for r in rules), "正文不得含分隔符，否则解析会坏"


def test_derive_failure_produces_blocked_and_watch():
    rules = derive_rules(FAILED_EVENTS, goal="修 calc.py", verdict="INCOMPLETE", iterations=5)
    sections = {r.section for r in rules}

    assert SECTION_BLOCKED in sections
    assert SECTION_WATCH in sections
    assert any(r.title == "模型阶段必须硬化" for r in rules)
    assert any(r.title == "生成物必须是纯代码" for r in rules)


def test_derive_heal_success_marks_self_healing():
    events = [
        _ev(1, "verdict", {"kind": "test", "passed": False}),
        _ev(2, "stage_change", {"to": "self_healing"}),
        _ev(3, "patch_applied", {"file": "src/calc.py", "skill": "llm"}),
        _ev(4, "stage_change", {"to": "web_testing"}),
        _ev(5, "verdict", {"kind": "test", "passed": True}),
        _ev(6, "task_finished", {"verdict": "SUCCESS", "iterations": 4}),
    ]
    rules = derive_rules(events, goal="修 calc.py", verdict="SUCCESS", iterations=4)

    assert any(r.title == "自愈先定位再修复" for r in rules)


# ---------------------------------------------------------------- 单文件约束


def test_update_creates_exactly_one_file(tmp_path):
    res = write_harness_ledger(
        str(tmp_path),
        SUCCESS_EVENTS,
        goal="写 utils.py",
        verdict="SUCCESS",
        iterations=3,
        ts="2026-12-12 20:00:00",
    )

    assert res.added >= 1
    assert os.path.basename(res.path) == FILE_NAME
    files = [f for f in os.listdir(tmp_path) if not f.startswith(".harness_")]
    assert files == [FILE_NAME], f"只允许存在一份 HARNESS.md，实际: {files}"


def test_repeat_update_merges_instead_of_appending(tmp_path):
    for _ in range(3):
        write_harness_ledger(
            str(tmp_path),
            SUCCESS_EVENTS,
            goal="写 utils.py",
            verdict="SUCCESS",
            iterations=3,
            ts="2026-12-12 20:00:00",
        )

    text = (tmp_path / FILE_NAME).read_text(encoding="utf-8")
    assert text.count("**先验证后交付**") == 1, "同一结论只能有一行，靠计数累加"
    assert "｜出现 3 次" in text
    assert "累计回填：3 次任务" in text


def test_two_different_tasks_share_one_file(tmp_path):
    write_harness_ledger(
        str(tmp_path), SUCCESS_EVENTS, goal="任务A", verdict="SUCCESS", iterations=3
    )
    write_harness_ledger(
        str(tmp_path), FAILED_EVENTS, goal="任务B", verdict="INCOMPLETE", iterations=5
    )

    text = (tmp_path / FILE_NAME).read_text(encoding="utf-8")
    assert "**先验证后交付**" in text
    assert "**未闭环任务需人工**" in text
    assert len([f for f in os.listdir(tmp_path) if f.endswith(".md")]) == 1


def test_no_temp_file_left_behind(tmp_path):
    write_harness_ledger(
        str(tmp_path), SUCCESS_EVENTS, goal="x", verdict="SUCCESS", iterations=1
    )
    leftovers = [f for f in os.listdir(tmp_path) if f.startswith(".harness_")]
    assert leftovers == []


# ---------------------------------------------------------------- 回灌


def test_load_rules_returns_statements_only(tmp_path):
    write_harness_ledger(
        str(tmp_path), FAILED_EVENTS, goal="修 calc.py", verdict="INCOMPLETE", iterations=5
    )
    rules = HarnessLedger(str(tmp_path)).load_rules()

    assert "HARNESS.md 团队规范" in rules
    assert "模型阶段必须硬化" in rules
    assert "任务「修 calc.py」" not in rules, "证据不应回灌，避免上下文膨胀"


def test_load_rules_on_missing_file_returns_empty(tmp_path):
    assert HarnessLedger(str(tmp_path)).load_rules() == ""


def test_load_rules_respects_char_budget(tmp_path):
    """规范是附加约束，不能把 prompt 预算撑爆。"""
    write_harness_ledger(
        str(tmp_path), FAILED_EVENTS, goal="修 calc.py", verdict="INCOMPLETE", iterations=5
    )
    rules = HarnessLedger(str(tmp_path)).load_rules(max_chars=120)

    assert len(rules) <= 200, f"回灌内容超长: {len(rules)}"
    assert "HARNESS.md 团队规范" in rules


def test_ledger_survives_bad_project_path():
    res = write_harness_ledger("", SUCCESS_EVENTS, goal="x", verdict="SUCCESS", iterations=1)
    assert res.path == ""
    assert res.added == 0


def test_header_tracks_last_update_time(tmp_path):
    write_harness_ledger(
        str(tmp_path),
        SUCCESS_EVENTS,
        goal="x",
        verdict="SUCCESS",
        iterations=1,
        ts="2026-12-12 21:34:56",
    )
    text = (tmp_path / FILE_NAME).read_text(encoding="utf-8")
    assert "最后更新：2026-12-12 21:34:56" in text


def test_env_override_writes_single_global_file(tmp_path, monkeypatch):
    """团队想跨项目共用一份规范时，用 MAS_HARNESS_PATH 指到固定位置。"""
    target = tmp_path / "global" / "HARNESS.md"
    monkeypatch.setenv("MAS_HARNESS_PATH", str(target))

    project_a = tmp_path / "a"
    project_b = tmp_path / "b"
    project_a.mkdir()
    project_b.mkdir()
    write_harness_ledger(str(project_a), SUCCESS_EVENTS, goal="A", verdict="SUCCESS", iterations=1)
    write_harness_ledger(str(project_b), FAILED_EVENTS, goal="B", verdict="INCOMPLETE", iterations=2)

    assert target.exists()
    assert not (project_a / FILE_NAME).exists()
    assert not (project_b / FILE_NAME).exists()
    text = target.read_text(encoding="utf-8")
    assert "**先验证后交付**" in text and "**未闭环任务需人工**" in text
