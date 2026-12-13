"""前轮次状态回读：把上一轮任务的事件流压成几行，注入下一轮的提示词。

两种记忆分工明确：
- ``HARNESS.md`` 回答「该怎么做」——跨任务规范，长期有效；
- 这里是「上轮做到哪、为什么停」——单任务状态，短期有效。

状态必须从事件流现读，不能靠额外写一份文件：
事件流已经是唯一事实源，多一份镜像就多一处不一致。
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

MAX_CHARS = 700
RECENT_TASKS = 2
_TS_FMT = "%Y-%m-%d %H:%M:%S"


def _stamp(value: Any) -> str:
    if isinstance(value, datetime):
        return value.strftime(_TS_FMT)
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value)).strftime(_TS_FMT)
        except (OSError, ValueError):
            return ""
    text = str(value or "").strip()
    return text[:19] if len(text) >= 19 else text


def _same_project(events: list[dict[str, Any]], project_path: str) -> bool:
    for event in events:
        if event.get("kind") != "task_created":
            continue
        created = str((event.get("payload") or {}).get("project_path") or "")
        if not created:
            return True
        try:
            return os.path.normcase(os.path.abspath(created)) == os.path.normcase(
                os.path.abspath(project_path)
            )
        except (OSError, ValueError):
            return True
    return True


def _digest(events: list[dict[str, Any]], task_id: str, limit: int = 220) -> str | None:
    """把一个任务的事件流压成一条摘要。没有结论的任务返回 None。"""
    goal = ""
    stages: list[str] = []
    failures: list[str] = []
    interrupts: list[str] = []
    files: list[str] = []
    verdict = ""
    finished = False
    stamp = ""

    for event in events:
        kind = event.get("kind")
        payload = event.get("payload") or {}
        stamp = _stamp(event.get("created_at")) or stamp

        if kind == "task_created":
            goal = str(payload.get("goal") or payload.get("description") or "")
        elif kind == "stage_change":
            to = str(payload.get("to") or "")
            if to and (not stages or stages[-1] != to):
                stages.append(to)
        elif kind == "verdict":
            if payload.get("passed") is False:
                detail = str(payload.get("error_digest") or payload.get("kind") or "")
                if detail:
                    failures.append(detail.strip().splitlines()[0][:90])
        elif kind == "patch_applied":
            if payload.get("status") != "blocked":
                name = str(payload.get("file") or "")
                if name and name not in files:
                    files.append(name)
        elif kind == "human_interrupt":
            reason = str(payload.get("reason") or "")
            if reason:
                interrupts.append(reason.strip().splitlines()[0][:90])
        elif kind == "task_finished":
            verdict = str(payload.get("verdict") or "").upper()
            finished = True

    if not finished and not failures and not interrupts:
        return None

    ok = verdict == "SUCCESS"
    head = f"- [{stamp or '未知时间'}] 目标：{goal[:60] or '未记录'}"
    head += " → 成功交付" if ok else " → 未闭环"

    tail_parts: list[str] = []
    if stages:
        tail_parts.append("链路 " + "→".join(stages[-4:]))
    if not ok:
        # 具体错误摘要比「达到最大迭代次数」这种笼统原因有用，优先取前者
        detail = failures[-1] if failures else (interrupts[-1] if interrupts else "")
        if detail:
            tail_parts.append("失败：" + detail)
    if files:
        tail_parts.append("改过 " + "、".join(files[:3]))
    if tail_parts:
        head += "\n  " + "；".join(tail_parts)

    return head[:limit]


def recall_recent(
    store: Any,
    project_path: str,
    *,
    exclude_task_id: str = "",
    limit: int = RECENT_TASKS,
    max_chars: int = MAX_CHARS,
) -> str:
    """返回最近 ``limit`` 个已结束任务的状态摘要；没有可读内容时返回空串。"""
    if store is None or not project_path:
        return ""

    try:
        task_ids = store.list_tasks()
    except Exception:  # noqa: BLE001
        return ""

    picked: list[str] = []
    for task_id in task_ids:
        if len(picked) >= limit:
            break
        if task_id == exclude_task_id:
            continue
        try:
            events = store.replay(task_id)
        except Exception:  # noqa: BLE001
            continue
        if not events or not _same_project(events, project_path):
            continue
        line = _digest(events, task_id)
        if line:
            picked.append(line)

    if not picked:
        return ""

    text = "\n".join(picked)
    if len(text) > max_chars:
        text = text[:max_chars].rsplit("\n", 1)[0]
    return (
        "\n【前轮次状态（同项目最近的任务，先看这里再动手，别重复踩）】:\n"
        + text
        + "\n"
    )
