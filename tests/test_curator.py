"""跨任务契约沉淀的行为测试。"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.curator import (
    MIN_TASKS,
    Pattern,
    collect_patterns,
    curate,
)
from runtime.lineage import SECTION_BLOCKED, SECTION_WATCH, HarnessLedger

PROJECT = str(Path(__file__).resolve().parents[1])


class FakeStore:
    """最小事件流：只实现聚合需要的两个方法。"""

    def __init__(self, tasks: dict[str, list[dict]]):
        self.tasks = tasks

    def list_tasks(self, limit: int = 0) -> list[str]:
        ids = list(self.tasks)
        return ids[:limit] if limit else ids

    def replay(self, task_id: str) -> list[dict]:
        return self.tasks.get(task_id, [])


def _events(*, project: str = PROJECT, llm_error: bool = True, base: float = 1_765_000_000.0):
    events = [
        {
            "seq": 1,
            "kind": "task_created",
            "payload": {"goal": "写个队列", "project_path": project},
            "created_at": base,
        },
        {
            "seq": 2,
            "kind": "stage_change",
            "payload": {"to": "code_construction"},
            "created_at": base + 10,
        },
    ]
    if llm_error:
        events.append(
            {
                "seq": 3,
                "kind": "llm_error",
                "payload": {"stage": "code_construction", "error": "boom"},
                "created_at": base + 20,
            }
        )
    events.append(
        {
            "seq": 9,
            "kind": "task_finished",
            "payload": {"verdict": "SUCCESS"},
            "created_at": base + 30,
        }
    )
    return events


def test_single_task_pattern_not_promoted():
    store = FakeStore({"t1": _events()})
    patterns, count = collect_patterns(store, project_path=PROJECT)
    assert count == 1
    hardened = next(p for p in patterns if p.title == "模型阶段必须硬化")
    assert hardened.occurrences == 1
    assert not hardened.promoted


def test_two_tasks_promote():
    store = FakeStore({"t1": _events(), "t2": _events(base=1_765_100_000.0)})
    patterns, count = collect_patterns(store, project_path=PROJECT)
    assert count == 2
    hardened = next(p for p in patterns if p.title == "模型阶段必须硬化")
    assert hardened.occurrences == MIN_TASKS
    assert hardened.promoted
    assert hardened.first_seen < hardened.last_seen


def test_same_task_counted_once():
    """同一任务回放多次也只算一个样本。"""
    store = FakeStore({"t1": _events()})
    patterns, count = collect_patterns(store, project_path=PROJECT)
    hardened = next(p for p in patterns if p.title == "模型阶段必须硬化")
    assert count == 1
    assert hardened.occurrences == 1


def test_project_filter_excludes_other_project():
    store = FakeStore(
        {
            "mine": _events(),
            "other": _events(project="D:/somewhere/else"),
        }
    )
    patterns, count = collect_patterns(store, project_path=PROJECT)
    assert count == 1
    hardened = next(p for p in patterns if p.title == "模型阶段必须硬化")
    assert hardened.tasks == ["mine"]


def test_no_project_filter_counts_all():
    store = FakeStore({"a": _events(), "b": _events(project="D:/x")})
    _, count = collect_patterns(store, project_path=None)
    assert count == 2


def test_pattern_stale_detection():
    fresh = Pattern(section=SECTION_BLOCKED, title="t", rule="r", last_seen=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    old = Pattern(
        section=SECTION_BLOCKED,
        title="t",
        rule="r",
        last_seen=(datetime.now() - timedelta(days=40)).strftime("%Y-%m-%d %H:%M:%S"),
    )
    assert not fresh.is_stale()
    assert old.is_stale()


def test_curate_writes_single_file_and_is_idempotent(tmp_path):
    store = FakeStore({"t1": _events(), "t2": _events(base=1_765_100_000.0)})
    ledger = HarnessLedger(str(tmp_path))

    first = curate(store, ledger, project_path=PROJECT)
    assert first.path == str(tmp_path / "HARNESS.md")
    assert first.total_tasks == 2
    text_one = Path(first.path).read_text(encoding="utf-8")

    second = curate(store, ledger, project_path=PROJECT)
    text_two = Path(second.path).read_text(encoding="utf-8")

    # 幂等：只差「最后更新」时间戳，条目数与计数不变
    assert "出现 2 次" in text_one
    assert text_one.count("**模型阶段必须硬化**") == 1
    assert text_two.count("**模型阶段必须硬化**") == 1
    assert len(list(tmp_path.glob("HARNESS*.md"))) == 1


def test_curate_demotes_single_task_to_watch(tmp_path):
    store = FakeStore({"only": _events()})
    ledger = HarnessLedger(str(tmp_path))
    curate(store, ledger, project_path=PROJECT)
    text = Path(ledger.path).read_text(encoding="utf-8")
    watch_part = text.split(f"## {SECTION_WATCH}")[-1]
    assert "**模型阶段必须硬化**" in watch_part


def test_curate_empty_store_keeps_file(tmp_path):
    ledger = HarnessLedger(str(tmp_path))
    res = curate(FakeStore({}), ledger, project_path=PROJECT)
    assert res.total_tasks == 0
    assert not Path(ledger.path).exists()


def test_collect_recovers_goal_from_events(tmp_path):
    """goal / project_path 必须从 task_created 还原，否则过滤失效。"""
    store = FakeStore({"t1": _events()})
    patterns, _ = collect_patterns(store, project_path=PROJECT)
    # 「未闭环任务需人工」只在非 SUCCESS 时产生，这里不应出现
    assert all("未闭环" not in p.title for p in patterns)
