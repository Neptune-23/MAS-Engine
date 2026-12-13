"""在真实事件流上跑跨任务聚合，确认状态机能从历史任务里读出数量口径。"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))



from runtime.contracts import collect_contracts, render_candidates  # noqa: E402
from runtime.curator import collect_patterns  # noqa: E402
from runtime.store import EventStore  # noqa: E402


def main() -> int:
    store = EventStore(use_db=True)
    health = store.health()
    print(f"db_available={health['db_available']}  fallback={health['fallback_dir']}")
    if health["db_error"]:
        print(f"db_error={health['db_error']}")

    tasks = store.list_tasks()
    print(f"tasks={len(tasks)}  head={tasks[:6]}")
    if not tasks:
        print("没有历史任务，聚合为空")
        return 0

    patterns, count = collect_patterns(store, project_path=None)
    print(f"参与统计任务={count}  聚合出模式={len(patterns)}")
    for p in patterns:
        flag = "PROMOTE" if p.promoted else "watch  "
        print(
            f"  [{flag}] {p.occurrences}次  {p.section} / {p.title}"
            f"  首次 {p.first_seen}  最近 {p.last_seen}"
        )

    candidates, _ = collect_contracts(store, project_path=None)
    print(f"\n契约候选={len(candidates)}（只有带 signatures 的新事件才能聚类）")
    text = render_candidates(candidates)
    print(text.strip() or "  （暂无 ≥2 个任务一致的边界）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
