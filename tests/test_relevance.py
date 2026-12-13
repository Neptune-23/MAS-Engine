"""相关性过滤（mode 加权）与标签持久化的行为测试。"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.lineage import (
    SECTION_EFFECTIVE,
    HarnessLedger,
    Rule,
    derive_rules,
)


def _ts(days_ago: int) -> str:
    return (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


def _ledger(tmp_path: Path, rules: list[Rule]) -> HarnessLedger:
    ledger = HarnessLedger(str(tmp_path))
    ledger.rebuild({SECTION_EFFECTIVE: rules}, task_count=3)
    return ledger


def _rule(title: str, rule: str, tags: tuple[str, ...], days: int) -> Rule:
    stamp = _ts(days)
    return Rule(
        section=SECTION_EFFECTIVE,
        title=title,
        rule=rule,
        ts=stamp,
        count=2,
        last_seen=stamp,
        tags=tags,
    )


def test_tags_roundtrip(tmp_path):
    ledger = _ledger(
        tmp_path, [_rule("先验证后交付", "必须真跑测试", ("create", "test"), 1)]
    )
    text = Path(ledger.path).read_text(encoding="utf-8")
    assert "｜标签 create,test" in text

    sections, _, _ = ledger._parse()  # noqa: SLF001
    entry = sections[SECTION_EFFECTIVE][0]
    assert entry.tags == ("create", "test")


def test_create_prefers_build_rules(tmp_path):
    ledger = _ledger(
        tmp_path,
        [
            _rule("先验证后交付", "交付前必须真跑测试", ("create", "test"), 5),
            _rule("自愈先定位再修复", "从失败测试反查被测源码", ("heal", "test"), 1),
        ],
    )
    text = ledger.load_rules(mode="create")
    assert "先验证后交付" in text
    # heal 专属条目在 create 任务里应被排除，而不只是排在后面
    assert "自愈先定位再修复" not in text


def test_heal_prefers_heal_rules(tmp_path):
    ledger = _ledger(
        tmp_path,
        [
            _rule("先验证后交付", "交付前必须真跑测试", ("create", "test"), 1),
            _rule("自愈先定位再修复", "从失败测试反查被测源码", ("heal", "test"), 5),
        ],
    )
    text = ledger.load_rules(mode="heal")
    assert "自愈先定位再修复" in text
    assert "先验证后交付" not in text


def test_skip_when_all_mismatched(tmp_path):
    """全是别的任务类型的规范时宁可不读——读错比不读更糟。"""
    ledger = _ledger(
        tmp_path,
        [_rule("只给 heal 的规范", "x", ("heal",), 1)],
    )
    assert ledger.load_rules(mode="create") == ""


def test_untagged_still_rescued(tmp_path):
    """无标签的旧条目仍可作为兜底，不能被过滤逻辑饿死。"""
    ledger = _ledger(
        tmp_path,
        [
            _rule("只给 heal 的规范", "x", ("heal",), 1),
            Rule(section=SECTION_EFFECTIVE, title="老规范", rule="y", ts=_ts(2)),
        ],
    )
    text = ledger.load_rules(mode="create")
    assert "老规范" in text
    assert "只给 heal 的规范" not in text


def test_no_mode_falls_back_to_recency(tmp_path):
    ledger = _ledger(
        tmp_path,
        [
            _rule("旧规范", "旧", ("create",), 10),
            _rule("新规范", "新", ("heal",), 0),
        ],
    )
    text = ledger.load_rules()
    assert text.index("新规范") < text.index("旧规范")


def test_untagged_rules_still_loadable(tmp_path):
    """旧文件没有标签字段，不能因此丢条目。"""
    ledger = HarnessLedger(str(tmp_path))
    stamp = _ts(1)
    Path(ledger.path).write_text(
        "# HARNESS.md\n\n"
        "> 最后更新：2026-12-13 10:00:00 ｜ 累计回填：1 次任务\n\n"
        f"## {SECTION_EFFECTIVE}\n\n"
        f"- `{stamp}` **老规范** — 没有标签的旧条目 ｜出现 2 次 · 最近 {stamp}\n",
        encoding="utf-8",
    )
    text = ledger.load_rules(mode="create")
    assert "老规范" in text


def test_budget_not_exceeded(tmp_path):
    rules = [
        _rule(f"规范{i}", "很长的规范陈述" * 12, ("create",), i) for i in range(10)
    ]
    ledger = _ledger(tmp_path, rules)
    text = ledger.load_rules(mode="create", max_chars=300)
    assert len(text) < 500


def test_derive_rules_carry_tags():
    events = [
        {"seq": 1, "kind": "stage_change", "payload": {"to": "code_construction"}},
        {"seq": 2, "kind": "llm_error", "payload": {"stage": "code_construction", "error": "x"}},
    ]
    rules = derive_rules(events, goal="g", verdict="FAILED", iterations=1)
    hardened = next(r for r in rules if r.title == "模型阶段必须硬化")
    assert "create" in hardened.tags and "heal" in hardened.tags
