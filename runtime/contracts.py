"""边界契约沉淀：从历史任务里挖出「同一形态的函数、同一输入、稳定返回什么」。

和 ``curator`` 的区别：
- curator 沉淀的是**过程规范**（该怎么做），写进 HARNESS.md；
- 这里沉淀的是**函数契约**（该返回什么），只生成候选，不自动生效。

为什么不自动生效：契约错的代价是「实现和测试一起错」——
测试会通过，错误被静默交付，比实现和测试打架难发现得多。
所以状态机只负责提出候选，采纳权留给人。

聚类口径是**函数形态**而不是函数名：
``count_lines(text: str) -> int`` 和 ``count_words(text: str) -> int``
在契约上是一类东西——同一个输入 ``""`` 返回整型，语义不同但约束同形。
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field
from typing import Any

MIN_TASKS = 2
_CONTRACT_KIND = "function_contract"
_BOUNDARY_RE = re.compile(r"^(.*?)\s*=>\s*(.*)$")


@dataclass
class ContractCandidate:
    """一条可复用的边界建议。"""

    shape: str
    probe: str
    expected: str
    tasks: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)

    @property
    def occurrences(self) -> int:
        return len(self.tasks)

    @property
    def promoted(self) -> bool:
        return self.occurrences >= MIN_TASKS


def signature_shape(signature: str) -> str:
    """把签名归一成 ``(str) -> int`` 形态，失败返回空串。

    只保留类型，不保留参数名和函数名——参数名是可变的，类型组合才是契约。
    """
    text = (signature or "").strip()
    if not text.startswith("def "):
        return ""
    if text.endswith(":"):
        text = text[:-1]
    try:
        node = ast.parse(text + ":\n    ...")
    except SyntaxError:
        return ""
    func = node.body[0] if node.body else None
    if not isinstance(func, ast.FunctionDef):
        return ""

    args = [a for a in func.args.args if a.arg not in ("self", "cls")]
    if func.args.vararg:
        args.append(func.args.vararg)
    params = []
    for arg in args:
        if arg.annotation is None:
            params.append("?")
        else:
            params.append(_unparse(arg.annotation))
    ret = _unparse(func.returns) if func.returns is not None else "?"
    return f"({', '.join(params)}) -> {ret}"


def _unparse(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:  # noqa: BLE001
        return "?"


def _parse_boundary(raw: str) -> tuple[str, str] | None:
    match = _BOUNDARY_RE.match(str(raw or "").strip())
    if not match:
        return None
    probe, expected = match.group(1).strip(), match.group(2).strip()
    if not probe or not expected:
        return None
    return probe, expected


def collect_contracts(
    store: Any,
    *,
    project_path: str | None = None,
) -> tuple[list[ContractCandidate], int]:
    """扫历史 ``function_contract`` 事件，返回 (候选列表, 参与统计的任务数)。"""
    bucket: dict[tuple[str, str, str], ContractCandidate] = {}
    task_count = 0

    for task_id in store.list_tasks():
        events = store.replay(task_id)
        if not events:
            continue
        if project_path and not _in_project(events, project_path):
            continue
        task_count += 1

        for event in events:
            if event.get("kind") != _CONTRACT_KIND:
                continue
            payload = event.get("payload") or {}
            signatures = payload.get("signatures") or {}
            boundaries = payload.get("boundaries") or {}
            for name, items in boundaries.items():
                shape = signature_shape(str(signatures.get(name, "")))
                if not shape:
                    continue
                for item in items:
                    parsed = _parse_boundary(str(item))
                    if not parsed:
                        continue
                    probe, expected = parsed
                    key = (shape, probe, expected)
                    hit = bucket.get(key)
                    if hit is None:
                        bucket[key] = ContractCandidate(
                            shape=shape,
                            probe=probe,
                            expected=expected,
                            tasks=[task_id],
                            examples=[name],
                        )
                        continue
                    if task_id not in hit.tasks:
                        hit.tasks.append(task_id)
                    if name not in hit.examples:
                        hit.examples.append(name)

    ordered = sorted(bucket.values(), key=lambda c: (c.occurrences, c.shape), reverse=True)
    return ordered, task_count


def _in_project(events: list[dict[str, Any]], project_path: str) -> bool:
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


def render_candidates(candidates: list[ContractCandidate], *, limit: int = 6) -> str:
    """写进 HARNESS.md 的候选段落：只陈述事实和出现次数，不下结论。"""
    promoted = [c for c in candidates if c.promoted][:limit]
    if not promoted:
        return ""
    lines = ["", "## 边界契约候选（建议人工确认后再采纳）", ""]
    for cand in promoted:
        examples = "、".join(cand.examples[:3]) or "-"
        lines.append(
            f"- `{cand.shape}` 输入 {cand.probe} → {cand.expected}"
            f" ｜{cand.occurrences} 个任务一致 ｜样例: {examples}"
        )
    lines.append("")
    return "\n".join(lines)
