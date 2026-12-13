"""跨任务契约沉淀：让状态机自己决定 HARNESS.md 该写什么。

单任务回填只能回答「这轮踩了什么坑」；跨任务聚合才能回答「哪些坑是团队通病」。

两者最大的差别是**计数口径**：
``update`` 的 ``出现 N 次`` 是「回填了几次」，同一任务重跑 5 次就变成 5 次，
看起来像强规范，其实只有一个样本。这里的口径是「N 个不同任务里出现过」。

判断权留给阈值，不留给模型：
- 出现在 ``MIN_TASKS`` 个以上不同任务 → 进规范正文；
- 只出现 1 次 → 降级进「待观察」，不算团队规范；
- 超过 ``STALE_DAYS`` 天未复现 → 在证据里标注可降级（不自动删除，删除要人点头）。

这条边界是刻意的：契约是团队规范，改契约的权限不能交给概率模型。
状态机负责「有哪些事实、够不够格」，人负责「要不要留」。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from runtime.lineage import SECTION_WATCH, HarnessLedger, LedgerResult, Rule, derive_rules

MIN_TASKS = 2
STALE_DAYS = 30
_TS_FMT = "%Y-%m-%d %H:%M:%S"


@dataclass
class Pattern:
    """一条跨任务复现的模式。"""

    section: str
    title: str
    rule: str
    tasks: list[str] = field(default_factory=list)
    first_seen: str = ""
    last_seen: str = ""
    tags: tuple[str, ...] = ()

    @property
    def occurrences(self) -> int:
        return len(self.tasks)

    @property
    def promoted(self) -> bool:
        """够格进规范正文（出现在 >= MIN_TASKS 个不同任务）。"""
        return self.occurrences >= MIN_TASKS

    def is_stale(self, days: int = STALE_DAYS, now: datetime | None = None) -> bool:
        if not self.last_seen:
            return False
        try:
            last = datetime.strptime(self.last_seen, _TS_FMT)
        except ValueError:
            return False
        return ((now or datetime.now()) - last).days > days


def _stamp(value: Any) -> str:
    """事件时间统一成 ``%Y-%m-%d %H:%M:%S``，字符串可直接比较排序。"""
    if isinstance(value, datetime):
        return value.strftime(_TS_FMT)
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value)).strftime(_TS_FMT)
        except (OSError, ValueError):
            return ""
    text = str(value or "").strip()
    return text[:19] if len(text) >= 19 else text


def _task_time(events: list[dict[str, Any]]) -> str:
    for event in reversed(events):
        stamp = _stamp(event.get("created_at"))
        if stamp:
            return stamp
    return ""


def _task_meta(events: list[dict[str, Any]]) -> tuple[str, str, int, str]:
    """从事件流恢复 (goal, verdict, iterations, project_path)。"""
    goal = ""
    verdict = "INCOMPLETE"
    iterations = 0
    project_path = ""
    for event in events:
        kind = event.get("kind")
        payload = event.get("payload") or {}
        if kind == "task_created":
            goal = goal or str(payload.get("goal") or payload.get("description") or "")
            project_path = project_path or str(payload.get("project_path") or "")
        elif kind == "task_finished":
            if str(payload.get("verdict", "")).upper() == "SUCCESS":
                verdict = "SUCCESS"
        elif kind == "stage_change":
            iterations += 1
    return goal, verdict, iterations, project_path


def _same_path(left: str, right: str) -> bool:
    if not left or not right:
        return False
    try:
        return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))
    except (OSError, ValueError):
        return False


def collect_patterns(
    store: Any,
    *,
    project_path: str | None = None,
) -> tuple[list[Pattern], int]:
    """扫全量事件流，按 (分节, 标题) 聚合，返回 (模式列表, 参与统计的任务数)。

    ``project_path`` 非空时只统计该项目的任务：HARNESS.md 是项目级规范，
    把别的项目的坑混进来会得到一堆无关约束。
    """
    patterns: dict[tuple[str, str], Pattern] = {}
    task_count = 0

    for task_id in store.list_tasks():
        events = store.replay(task_id)
        if not events:
            continue
        goal, verdict, iterations, created_path = _task_meta(events)
        if project_path and created_path and not _same_path(project_path, created_path):
            continue
        task_count += 1
        stamp = _task_time(events)

        for rule in derive_rules(
            events, goal=goal, verdict=verdict, iterations=iterations, ts=stamp
        ):
            key = (rule.section, rule.title)
            hit = patterns.get(key)
            if hit is None:
                patterns[key] = Pattern(
                    section=rule.section,
                    title=rule.title,
                    rule=rule.rule,
                    tasks=[task_id],
                    first_seen=rule.ts,
                    last_seen=rule.ts,
                    tags=rule.tags,
                )
                continue
            if task_id not in hit.tasks:
                hit.tasks.append(task_id)
            hit.rule = rule.rule
            if rule.ts and (not hit.first_seen or rule.ts < hit.first_seen):
                hit.first_seen = rule.ts
            if rule.ts and rule.ts > hit.last_seen:
                hit.last_seen = rule.ts

    ordered = sorted(patterns.values(), key=lambda p: (p.occurrences, p.last_seen), reverse=True)
    return ordered, task_count


def build_rules(patterns: list[Pattern], *, ts: str = "") -> dict[str, list[Rule]]:
    """模式 → 分节规范条目。单次出现的降级进「待观察」。"""
    sections: dict[str, list[Rule]] = {}
    for pattern in patterns:
        target = pattern.section if pattern.promoted else SECTION_WATCH
        stale = pattern.is_stale()
        evidence = f"{pattern.occurrences} 个任务复现，首次 {pattern.first_seen or ts}"
        if stale:
            evidence += f"，已超 {STALE_DAYS} 天未复现（可考虑降级）"
        sections.setdefault(target, []).append(
            Rule(
                section=target,
                title=pattern.title,
                rule=pattern.rule,
                evidence=evidence,
                ts=pattern.first_seen or ts,
                count=pattern.occurrences,
                last_seen=pattern.last_seen or ts,
                tags=pattern.tags,
            )
        )
    return sections


def curate(
    store: Any,
    ledger: HarnessLedger,
    *,
    project_path: str | None = None,
    ts: str | None = None,
) -> LedgerResult:
    """全量重算 + 原地重写。幂等：跑十次结果一样，不会让条目数膨胀。"""
    patterns, task_count = collect_patterns(store, project_path=project_path)
    if not task_count:
        return LedgerResult(path=ledger.path)
    stamp = ts or ""

    # 边界契约候选只写进文件供人确认，不自动注入后续任务：
    # 契约错的代价是实现和测试一起错，测试还会通过，比两者打架更难发现。
    extra = ""
    try:
        from runtime.contracts import collect_contracts, render_candidates

        candidates, _ = collect_contracts(store, project_path=project_path)
        extra = render_candidates(candidates)
    except Exception:  # noqa: BLE001
        extra = ""

    return ledger.rebuild(
        build_rules(patterns, ts=stamp),
        task_count=task_count,
        ts=ts,
        extra=extra,
    )
