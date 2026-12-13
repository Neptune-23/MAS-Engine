"""边界契约沉淀（候选生成）的行为测试。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.contracts import (
    collect_contracts,
    render_candidates,
    signature_shape,
)
from runtime.curator import curate
from runtime.lineage import HarnessLedger

PROJECT = str(Path(__file__).resolve().parents[1])


class FakeStore:
    def __init__(self, tasks: dict[str, list[dict]]):
        self.tasks = tasks

    def list_tasks(self, limit: int = 0) -> list[str]:
        ids = list(self.tasks)
        return ids[:limit] if limit else ids

    def replay(self, task_id: str) -> list[dict]:
        return self.tasks.get(task_id, [])


def _contract(name: str, signature: str, items: list[str]) -> dict:
    return {
        "seq": 4,
        "kind": "function_contract",
        "payload": {
            "file": "src/textstat.py",
            "boundaries": {name: items},
            "signatures": {name: signature},
        },
        "created_at": 1_765_000_000.0,
    }


def _task(*events: dict, project: str = PROJECT) -> list[dict]:
    return [
        {
            "seq": 1,
            "kind": "task_created",
            "payload": {"goal": "统计文本", "project_path": project},
            "created_at": 1_765_000_000.0,
        },
        *events,
        {
            "seq": 9,
            "kind": "task_finished",
            "payload": {"verdict": "SUCCESS"},
            "created_at": 1_765_000_030.0,
        },
    ]


def test_signature_shape_basic():
    assert signature_shape("def f(text: str) -> int:") == "(str) -> int"
    assert signature_shape("def f(items: list[dict], flag: bool) -> list:") == (
        "(list[dict], bool) -> list"
    )


def test_signature_shape_strips_self():
    assert signature_shape("def f(self, text: str) -> int:") == "(str) -> int"


def test_signature_shape_invalid():
    assert signature_shape("") == ""
    assert signature_shape("not a signature") == ""


def test_same_shape_two_tasks_promoted():
    store = FakeStore(
        {
            "t1": _task(_contract("count_lines", "def count_lines(text: str) -> int:", ['"" => 0'])),
            "t2": _task(_contract("count_words", "def count_words(text: str) -> int:", ['"" => 0'])),
        }
    )
    candidates, count = collect_contracts(store, project_path=PROJECT)
    assert count == 2
    hit = next(c for c in candidates if c.shape == "(str) -> int" and c.probe == '""')
    assert hit.expected == "0"
    assert hit.occurrences == 2
    assert hit.promoted
    assert set(hit.examples) == {"count_lines", "count_words"}


def test_different_shape_not_merged():
    store = FakeStore(
        {
            "t1": _task(_contract("count", "def count(text: str) -> int:", ['"" => 0'])),
            "t2": _task(_contract("words", "def words(text: str) -> list:", ['"" => []'])),
        }
    )
    candidates, _ = collect_contracts(store, project_path=PROJECT)
    shapes = {c.shape for c in candidates}
    assert "(str) -> int" in shapes
    assert "(str) -> list" in shapes
    assert all(c.occurrences == 1 for c in candidates)


def test_single_task_not_promoted():
    store = FakeStore(
        {"t1": _task(_contract("count_lines", "def count_lines(text: str) -> int:", ['"" => 0']))}
    )
    candidates, _ = collect_contracts(store, project_path=PROJECT)
    assert candidates and not candidates[0].promoted


def test_render_candidates_only_promoted():
    store = FakeStore(
        {
            "t1": _task(_contract("a", "def a(text: str) -> int:", ['"" => 0'])),
            "t2": _task(_contract("b", "def b(text: str) -> int:", ['"" => 0'])),
            "t3": _task(_contract("c", "def c(text: str) -> list:", ['"" => []'])),
        }
    )
    candidates, _ = collect_contracts(store, project_path=PROJECT)
    text = render_candidates(candidates)
    assert "边界契约候选" in text
    assert "(str) -> int" in text
    assert "(str) -> list" not in text


def test_curate_embeds_candidates_but_not_into_rules(tmp_path):
    store = FakeStore(
        {
            "t1": _task(_contract("a", "def a(text: str) -> int:", ['"" => 0'])),
            "t2": _task(_contract("b", "def b(text: str) -> int:", ['"" => 0'])),
        }
    )
    ledger = HarnessLedger(str(tmp_path))
    curate(store, ledger, project_path=PROJECT)
    text = Path(ledger.path).read_text(encoding="utf-8")
    assert "边界契约候选" in text
    # 候选不能混进「已验证有效的做法」，否则会被回灌成硬约束
    effective = text.split("## 已验证有效的做法")[1].split("##")[0]
    assert "边界契约候选" not in effective
