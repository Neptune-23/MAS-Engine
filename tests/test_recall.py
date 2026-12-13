"""前轮次状态回读的行为测试。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.recall import recall_recent

PROJECT = str(Path(__file__).resolve().parents[1])


class FakeStore:
    def __init__(self, tasks: dict[str, list[dict]]):
        self.tasks = tasks

    def list_tasks(self, limit: int = 0) -> list[str]:
        ids = list(self.tasks)
        return ids[:limit] if limit else ids

    def replay(self, task_id: str) -> list[dict]:
        return self.tasks.get(task_id, [])


def _success(project: str = PROJECT, goal: str = "写队列") -> list[dict]:
    return [
        {
            "seq": 1,
            "kind": "task_created",
            "payload": {"goal": goal, "project_path": project},
            "created_at": 1_765_000_000.0,
        },
        {"seq": 2, "kind": "stage_change", "payload": {"to": "requirement_analysis"}},
        {"seq": 3, "kind": "stage_change", "payload": {"to": "code_construction"}},
        {"seq": 4, "kind": "patch_applied", "payload": {"file": "src/queue.py", "status": "applied"}},
        {"seq": 5, "kind": "task_finished", "payload": {"verdict": "SUCCESS"}},
    ]


def _failed(error: str = "4 failed / 0 errors") -> list[dict]:
    return [
        {
            "seq": 1,
            "kind": "task_created",
            "payload": {"goal": "写统计", "project_path": PROJECT},
            "created_at": 1_765_000_100.0,
        },
        {"seq": 2, "kind": "stage_change", "payload": {"to": "self_healing"}},
        {"seq": 3, "kind": "verdict", "payload": {"passed": False, "error_digest": error}},
        {"seq": 4, "kind": "human_interrupt", "payload": {"reason": "达到最大迭代次数"}},
    ]


def test_success_digest():
    store = FakeStore({"t1": _success()})
    text = recall_recent(store, PROJECT)
    assert "前轮次状态" in text
    assert "成功交付" in text
    assert "src/queue.py" in text


def test_failed_digest():
    store = FakeStore({"t1": _failed()})
    text = recall_recent(store, PROJECT)
    assert "未闭环" in text
    assert "4 failed" in text


def test_excludes_current_task():
    store = FakeStore({"current": _success(), "old": _success(goal="旧任务")})
    text = recall_recent(store, PROJECT, exclude_task_id="current")
    assert "旧任务" in text
    assert "写队列" not in text


def test_project_filter():
    store = FakeStore(
        {
            "mine": _success(),
            "other": _success(project="D:/other/place", goal="别的项目"),
        }
    )
    text = recall_recent(store, PROJECT)
    assert "写队列" in text
    assert "别的项目" not in text


def test_unfinished_task_skipped():
    running = [
        {
            "seq": 1,
            "kind": "task_created",
            "payload": {"goal": "还在跑", "project_path": PROJECT},
        },
        {"seq": 2, "kind": "stage_change", "payload": {"to": "code_construction"}},
    ]
    store = FakeStore({"running": running})
    assert recall_recent(store, PROJECT) == ""


def test_limit_respected():
    store = FakeStore(
        {
            "a": _success(goal="任务A"),
            "b": _success(goal="任务B"),
            "c": _success(goal="任务C"),
        }
    )
    text = recall_recent(store, PROJECT, limit=2)
    assert text.count("- [") == 2


def test_max_chars_cut():
    store = FakeStore({f"t{i}": _success(goal="很长的任务描述" * 20) for i in range(4)})
    text = recall_recent(store, PROJECT, limit=4, max_chars=200)
    assert len(text) < 400


def test_empty_store():
    assert recall_recent(FakeStore({}), PROJECT) == ""
    assert recall_recent(None, PROJECT) == ""
