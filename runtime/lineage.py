"""团队规范账本：把一次任务的事件流沉淀进**唯一一份** HARNESS.md。

设计约束（来自用户）：
- 只有一个 HARNESS.md，不按任务或轮次新建文件；
- 每轮任务结束原地回填，不重写历史；
- 每条规范带时间戳；
- 同一结论重复出现时合并计数，避免文件无限膨胀。

写入侧是确定性映射（事件 → 规范条目），不调模型：
能写成规则的判断，就不交给 7B。
读取侧只回灌「规范陈述」，不回灌证据，避免上下文被历史细节撑爆。
"""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

FILE_NAME = "HARNESS.md"

SECTION_EFFECTIVE = "已验证有效的做法"
SECTION_BLOCKED = "被门禁拦下的错误模式"
SECTION_WATCH = "待观察 / 待补强"
SECTIONS = (SECTION_EFFECTIVE, SECTION_BLOCKED, SECTION_WATCH)

_HEADER_TMPL = """# HARNESS.md — 团队规范（自动维护）

> 本文件由 MAS-Engine 依据任务事件流原地回填，全局唯一，不按任务或轮次拆分。
> 写入规则：只合并不重写历史；同一结论重复出现时累加次数，保留首次与最近时间戳。
> 最后更新：{updated} ｜ 累计回填：{total} 次任务

"""

_ENTRY_HINT = "- （暂无）"


@dataclass
class Rule:
    """一条规范。

    ``rule`` 是可复用的规范陈述（会被回灌进后续任务的提示词），
    ``evidence`` 是本轮的具体证据（只写进文件，不回灌）。
    ``tags`` 是相关性标签（create / heal / test / plan），
    决定这条规范在什么任务里该被优先读到。
    """

    section: str
    title: str
    rule: str
    evidence: str = ""
    ts: str = ""
    count: int = 1
    last_seen: str = ""
    tags: tuple[str, ...] = ()


@dataclass
class LedgerResult:
    path: str
    added: int = 0
    merged: int = 0
    total_tasks: int = 0
    sections: dict[str, int] = field(default_factory=dict)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean(text: str, limit: int = 160) -> str:
    """单行化：条目必须是单行，分隔符不能被正文污染。"""
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    flat = flat.replace("｜", "/").replace("`", "'")
    return flat[:limit]


def derive_rules(
    events: list[dict[str, Any]],
    *,
    goal: str,
    verdict: str,
    iterations: int,
    ts: str | None = None,
) -> list[Rule]:
    """事件流 → 规范条目。纯函数，每条都能回溯到 seq。"""
    stamp = ts or _now()
    rules: list[Rule] = []

    def payloads(kind: str) -> list[tuple[int, dict]]:
        return [
            (int(e.get("seq", 0)), e.get("payload") or {})
            for e in events
            if e.get("kind") == kind
        ]

    stage_changes = payloads("stage_change")
    path_txt = "→".join(
        str(p.get("to", "")) for _, p in stage_changes if p.get("to")
    ) or "未知链路"

    verdicts = payloads("verdict")
    did_verify = any(
        str(p.get("kind", "")) in ("test", "create_test", "syntax") for _, p in verdicts
    )
    did_heal = any(str(p.get("to", "")) == "self_healing" for _, p in stage_changes)

    patches = payloads("patch_applied")
    applied = [(s, p) for s, p in patches if p.get("status") != "blocked"]
    blocked = [(s, p) for s, p in patches if p.get("status") == "blocked"]
    skill_hits = [(s, p) for s, p in applied if p.get("skill") not in (None, "", "llm")]
    llm_errors = payloads("llm_error")
    failures = [(s, p) for s, p in verdicts if p.get("passed") is False]

    if verdict == "SUCCESS" and did_verify:
        rules.append(
            Rule(
                section=SECTION_EFFECTIVE,
                title="先验证后交付",
                rule="交付判据必须是可执行验证通过（真实测试或硬门禁），"
                "禁止仅凭语法校验、模型自评或空测试放行。",
                evidence=f"任务「{_clean(goal, 36)}」{iterations} 轮内经 {path_txt} 交付。",
                ts=stamp,
                tags=("create", "test"),
            )
        )

    if verdict == "SUCCESS" and did_heal:
        rules.append(
            Rule(
                section=SECTION_EFFECTIVE,
                title="自愈先定位再修复",
                rule="测试失败时，修复目标必须从失败测试的依赖关系反查出被测源码，"
                "不能回退到默认入口文件；改错文件会让回归永远不过。",
                evidence=f"自愈后回归通过，链路 {path_txt}。",
                ts=stamp,
                tags=("heal", "test"),
            )
        )

    if skill_hits:
        seqs = ",".join(str(s) for s, _ in skill_hits[:3])
        rules.append(
            Rule(
                section=SECTION_EFFECTIVE,
                title="快车道优先于模型",
                rule="已沉淀的错误模式走程序化宏修复（0-token），命中后不再调用模型。",
                evidence=f"命中技能于 seq {seqs}。",
                ts=stamp,
                tags=("heal",),
            )
        )

    if llm_errors:
        seqs = ",".join(str(s) for s, _ in llm_errors[:3])
        stages = "、".join(sorted({str(p.get("stage", "")) for _, p in llm_errors if p.get("stage")}))
        rules.append(
            Rule(
                section=SECTION_BLOCKED,
                title="模型阶段必须硬化",
                rule="每个模型阶段都要有停止准则与输出预算；截断、超时、空输出应降级为人工中断并留痕，"
                "禁止让异常冒泡导致进程裸崩、报告丢失。",
                evidence=f"{stages or '未知阶段'} 发生过模型失败（seq {seqs}）。",
                ts=stamp,
                tags=("create", "heal", "plan"),
            )
        )

    if blocked or failures:
        detail = ""
        if blocked:
            detail = f"动作块门禁拒绝：{_clean(blocked[0][1].get('reason', ''), 70)}"
        else:
            detail = f"验证未通过：{_clean(failures[0][1].get('kind', ''), 30)}"
        seq_all = [s for s, _ in blocked] + [s for s, _ in failures]
        rules.append(
            Rule(
                section=SECTION_BLOCKED,
                title="生成物必须是纯代码",
                rule="生成与修复只允许输出目标文件的纯代码；JSON 信封、解释性段落、多文件混排"
                "一律视为无效产物，由门禁拦下并回填拒绝原因重试。",
                evidence=f"{detail}（seq {','.join(str(s) for s in seq_all[:3])}）。",
                ts=stamp,
                tags=("create", "heal"),
            )
        )

    if verdict != "SUCCESS":
        reason = "未知原因"
        if failures:
            reason = _clean(failures[-1][1].get("error_digest", "") or "验证未通过", 60)
        elif llm_errors:
            reason = _clean(llm_errors[-1][1].get("error", ""), 60)
        rules.append(
            Rule(
                section=SECTION_WATCH,
                title="未闭环任务需人工",
                rule="未闭环任务不要直接重跑：先读本条与上一轮事件，确认失败阶段后再决定重试或改方案。",
                evidence=f"任务「{_clean(goal, 36)}」{iterations} 轮后未闭环，原因：{reason}。",
                ts=stamp,
                tags=("heal",),
            )
        )

    return rules


class HarnessLedger:
    """唯一一份 HARNESS.md 的读写门面。"""

    def __init__(self, project_path: str | None):
        # 默认每个项目一份（规范属于项目）；需要全局统一时用 MAS_HARNESS_PATH 指定绝对路径
        override = os.environ.get("MAS_HARNESS_PATH", "").strip()
        if override:
            self.path = os.path.abspath(override)
            self.project_path = os.path.dirname(self.path) or "."
            return
        self.project_path = project_path or ""
        self.path = os.path.join(self.project_path, FILE_NAME) if self.project_path else ""

    # ------------------------------------------------------------------
    def exists(self) -> bool:
        return bool(self.path) and os.path.exists(self.path)

    def _parse(self) -> tuple[dict[str, list[Rule]], int, str]:
        """返回 (分节条目, 累计任务数, 最后更新时间)。"""
        sections: dict[str, list[Rule]] = {s: [] for s in SECTIONS}
        total = 0
        updated = ""
        if not self.exists():
            return sections, total, updated

        with open(self.path, encoding="utf-8", errors="ignore") as fh:
            text = fh.read()

        m = re.search(r"最后更新：([^｜\n]+)｜ 累计回填：(\d+)", text)
        if m:
            updated = m.group(1).strip()
            total = int(m.group(2))

        current = ""
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("## "):
                current = stripped[3:].strip()
                sections.setdefault(current, [])
                continue
            if not current or not stripped.startswith("- `"):
                continue

            mm = re.match(r"^- `([^`]+)` \*\*(.+?)\*\* — (.+)$", stripped)
            if not mm:
                continue
            ts, title, rest = mm.group(1), mm.group(2), mm.group(3)
            count, last_seen = 1, ts
            if " ｜出现 " in rest:
                rest, meta = rest.rsplit(" ｜出现 ", 1)
                mc = re.match(r"(\d+) 次 · 最近 (.+)$", meta)
                if mc:
                    count, last_seen = int(mc.group(1)), mc.group(2).strip()
            rule, evidence = rest, ""
            if " ｜证据: " in rest:
                rule, evidence = rest.split(" ｜证据: ", 1)
            tags: tuple[str, ...] = ()
            if " ｜标签 " in rule:
                rule, tag_raw = rule.rsplit(" ｜标签 ", 1)
                tags = tuple(t.strip() for t in tag_raw.split(",") if t.strip())
            sections[current].append(
                Rule(
                    section=current,
                    title=title,
                    rule=rule.strip(),
                    evidence=evidence.strip(),
                    ts=ts,
                    count=count,
                    last_seen=last_seen or ts,
                    tags=tags,
                )
            )
        return sections, total, updated

    # ------------------------------------------------------------------
    def update(
        self,
        events: list[dict[str, Any]],
        *,
        goal: str,
        verdict: str,
        iterations: int,
        ts: str | None = None,
    ) -> LedgerResult:
        """按事件流回填本次任务的规范条目。幂等：同任务重复调用只会累加计数。"""
        if not self.path:
            return LedgerResult(path="")

        stamp = ts or _now()
        sections, total, _ = self._parse()
        rules = derive_rules(events, goal=goal, verdict=verdict, iterations=iterations, ts=stamp)

        added = merged = 0
        for rule in rules:
            bucket = sections.setdefault(rule.section, [])
            hit = next((r for r in bucket if r.title == rule.title), None)
            if hit is None:
                rule.last_seen = stamp
                bucket.append(rule)
                added += 1
            else:
                hit.count += 1
                hit.last_seen = stamp
                hit.rule = rule.rule
                hit.evidence = rule.evidence
                merged += 1

        for section in sections:
            sections[section].sort(key=lambda r: r.last_seen or r.ts, reverse=True)

        total += 1
        self._write(sections, total, stamp)
        return LedgerResult(
            path=self.path,
            added=added,
            merged=merged,
            total_tasks=total,
            sections={k: len(v) for k, v in sections.items()},
        )

    def rebuild(
        self,
        sections: dict[str, list[Rule]],
        *,
        task_count: int,
        ts: str | None = None,
        extra: str = "",
    ) -> LedgerResult:
        """从跨任务聚合结果全量重建，而不是增量合并。

        与 ``update`` 的区别：``出现 N 次`` 的口径变成「N 个不同任务」，
        同一任务重跑多少次都不会虚增；调用次数也不影响文件内容（幂等）。
        未知分节一律归入「待观察」，不丢条目。
        """
        if not self.path:
            return LedgerResult(path="")

        stamp = ts or _now()
        full: dict[str, list[Rule]] = {s: [] for s in SECTIONS}
        for section, entries in sections.items():
            target = section if section in full else SECTION_WATCH
            full[target].extend(entries)

        promoted = sum(len(v) for k, v in full.items() if k != SECTION_WATCH)
        total = sum(len(v) for v in full.values())
        for bucket in full.values():
            bucket.sort(key=lambda r: (r.last_seen or r.ts), reverse=True)

        self._write(full, task_count, stamp, extra=extra)
        return LedgerResult(
            path=self.path,
            added=promoted,
            merged=total - promoted,
            total_tasks=task_count,
            sections={k: len(v) for k, v in full.items()},
        )

    def _write(
        self,
        sections: dict[str, list[Rule]],
        total: int,
        updated: str,
        extra: str = "",
    ) -> None:
        body = [_HEADER_TMPL.format(updated=updated, total=total)]
        for section in SECTIONS:
            body.append(f"## {section}\n\n")
            entries = sections.get(section) or []
            if not entries:
                body.append(f"{_ENTRY_HINT}\n\n")
                continue
            for rule in entries:
                line = f"- `{rule.ts}` **{rule.title}** — {rule.rule}"
                if rule.tags:
                    line += f" ｜标签 {','.join(rule.tags)}"
                if rule.evidence:
                    line += f" ｜证据: {rule.evidence}"
                line += f" ｜出现 {rule.count} 次 · 最近 {rule.last_seen or rule.ts}\n"
                body.append(line)
            body.append("\n")

        os.makedirs(self.project_path, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=self.project_path, prefix=".harness_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("".join(body))
                if extra:
                    fh.write(extra)
            os.replace(tmp_path, self.path)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

    # ------------------------------------------------------------------
    def load_rules(
        self, limit: int = 8, max_chars: int = 600, mode: str = ""
    ) -> str:
        """回灌给下一轮任务：只给规范陈述，不给证据。

        ``mode`` 是相关性过滤：create 任务优先读「构建/验证」类规范，
        heal 任务优先读「定位/自愈」类。没有这一步时只能按时间排，
        最近出现但跟当前任务无关的条目会挤掉真正有用的。

        ``max_chars`` 是硬上限：规范是附加约束，不能把 prompt 预算挤爆，
        否则调用方会直接撞 BudgetExceededError。
        """
        if not self.exists():
            return ""
        sections, _, _ = self._parse()
        entries: list[Rule] = []
        for section in SECTIONS:
            entries.extend(sections.get(section) or [])
        if not entries:
            return ""

        now = datetime.now()

        # 标签明确指向别的任务类型时直接排除，不是只降权：
        # 把「上轮未闭环」读进一次全新的 create 任务，是纯粹的负面暗示。
        candidates = [
            rule
            for rule in entries
            if not (mode and rule.tags and mode not in rule.tags)
        ]
        if not candidates:
            # 回退只接受无标签条目（兼容标签字段出现之前的旧文件）。
            # 全是别的任务类型的标签时宁可不读：读错规范比不读更糟。
            candidates = [rule for rule in entries if not rule.tags]
        if not candidates:
            return ""

        def relevance(rule: Rule) -> float:
            score = 1.0
            if mode:
                if rule.tags:
                    score += 2.0 if mode in rule.tags else -0.8
                else:
                    score += 0.2
            try:
                last = datetime.strptime(rule.last_seen or rule.ts, "%Y-%m-%d %H:%M:%S")
                days = max((now - last).days, 0)
                score += max(1.0 - days / 30.0, 0.0) * 0.5
            except ValueError:
                pass
            return score

        candidates.sort(key=relevance, reverse=True)

        lines: list[str] = []
        used = 0
        for rule in candidates[:limit]:
            line = f"- {rule.title}：{rule.rule}"
            if used + len(line) > max_chars and lines:
                break
            lines.append(line)
            used += len(line)
        if not lines:
            return ""
        return (
            "\n【HARNESS.md 团队规范（历轮事件沉淀，优先级高于自由发挥）】:\n"
            + "\n".join(lines)
            + "\n"
        )


def write_harness_ledger(
    project_path: str | None,
    events: list[dict[str, Any]],
    *,
    goal: str,
    verdict: str,
    iterations: int,
    ts: str | None = None,
) -> LedgerResult:
    """便捷入口：失败也不许影响主流程。"""
    try:
        return HarnessLedger(project_path).update(
            events, goal=goal, verdict=verdict, iterations=iterations, ts=ts
        )
    except Exception as exc:  # noqa: BLE001
        return LedgerResult(path=f"<failed: {exc}>")
