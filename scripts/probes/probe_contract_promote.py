"""验证：两条独立任务的同形态边界能不能被聚合成契约候选。

用一条临时事件（task_id=_probe_contract_2）模拟第二个任务，跑完即删，
不污染真实事件流。
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))



from runtime.contracts import collect_contracts  # noqa: E402
from runtime.curator import curate  # noqa: E402
from runtime.lineage import HarnessLedger  # noqa: E402
from runtime.store import EventStore  # noqa: E402

PROJECT = r"D:\tmp\mas_contract_a"
PROBE_TASK = "_probe_contract_2"


def main() -> int:
    store = EventStore(use_db=True)
    if not store.is_db_available():
        print("数据库不可用，跳过")
        return 1

    for event in store.replay(PROBE_TASK):
        print(f"清理残留事件 seq={event.get('seq')}")

    store.append(
        PROBE_TASK,
        "task_created",
        {"goal": "写文本统计", "project_path": PROJECT, "probe": True},
    )
    store.append(
        PROBE_TASK,
        "function_contract",
        {
            "file": "src/words.py",
            "signatures": {"word_total": "def word_total(text: str) -> int:"},
            "boundaries": {"word_total": ['"" => 0']},
            "probe": True,
        },
    )
    store.append(PROBE_TASK, "task_finished", {"verdict": "SUCCESS"})

    candidates, task_count = collect_contracts(store, project_path=PROJECT)
    print(f"\n参与统计任务={task_count}  候选={len(candidates)}")
    for cand in candidates:
        flag = "PROMOTE" if cand.promoted else "watch  "
        print(f"  [{flag}] {cand.shape}  {cand.probe} => {cand.expected}  样例 {cand.examples}")

    ledger = HarnessLedger(PROJECT)
    res = curate(store, ledger, project_path=PROJECT)
    print(f"\n回填结果: 入规范 {res.added} 条 / 待观察 {res.merged} 条 / 任务 {res.total_tasks}")
    text = ledger.load_rules()
    print(f"\n回灌给下一轮的规范（{len(text)} 字符）:")
    print(text or "  （空）")

    tail = ""
    with open(ledger.path, encoding="utf-8") as fh:
        tail = fh.read()
    if "边界契约候选" in tail:
        print("\nHARNESS.md 候选段:")
        print(tail.split("## 边界契约候选")[-1].strip())

    # 清理探针事件
    if store._db_available:  # noqa: SLF001
        conn = store._get_connection()  # noqa: SLF001
        with conn.cursor() as cur:
            cur.execute("DELETE FROM task_events WHERE task_id = %s", (PROBE_TASK,))
        conn.close()
        print(f"\n已清理探针任务 {PROBE_TASK}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
