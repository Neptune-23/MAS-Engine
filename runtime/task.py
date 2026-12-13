"""任务领域模型。

把原先散落在 ``context`` 字典里的过程状态收敛成结构化对象：
仍然有效的约束、已生成的产物、已做过的决策、待确认事项、失败尝试。

设计约束（重要）：
 ``TaskContext.from_legacy()`` / ``to_legacy()`` 必须**往返无损**。
 现有编排逻辑仍然读写原始字典，本模块只做视图与校验，
 任何未识别的键都会原样放进 ``extra``，保证改造过程中行为不变。
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class EventKind(str, Enum):
    """任务事件类型（append-only 事件流的 kind 字段）。"""

    TASK_CREATED = "task_created"
    STAGE_CHANGE = "stage_change"
    TOOL_CALL = "tool_call"
    PATCH_APPLIED = "patch_applied"
    VERDICT = "verdict"
    APPROVAL = "approval"
    CIRCUIT_BREAK = "circuit_break"
    HUMAN_INTERRUPT = "human_interrupt"
    TASK_FINISHED = "task_finished"


def sha256_text(text: str) -> str:
    """短哈希，用于产物与补丁指纹。"""
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16]


@dataclass
class Constraint:
    """一条仍然有效的行为约束。

    约束必须能回答「它从哪来、什么时候失效」，
    否则上下文被压缩后 Agent 无法判断它是否还该遵守。
    """

    text: str
    source: str = "unknown"  # agents_md / cli / gate / memory / task
    added_at: float = field(default_factory=time.time)
    expires_at: float | None = None

    def is_active(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        return self.expires_at is None or now < self.expires_at


@dataclass
class Artifact:
    """已生成的产物：路径 + 内容指纹 + 来源步骤。"""

    path: str
    sha256: str = ""
    produced_by: str = ""
    created_at: float = field(default_factory=time.time)
    verified: bool = False


@dataclass
class Attempt:
    """一次失败的修复尝试。"""

    index: int
    error_type: str = ""
    error_digest: str = ""
    patch_hash: str = ""
    stage: str = ""
    created_at: float = field(default_factory=time.time)
    # 原始字典，保证 to_legacy() 往返无损
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Decision:
    """已做出的决策及其依据。"""

    summary: str
    basis: str = ""
    stage: str = ""
    created_at: float = field(default_factory=time.time)


@dataclass
class Pending:
    """待确认事项：被门控拦下、等待人或外部条件的东西。"""

    reason: str
    gate: str = ""
    blocking: bool = True
    created_at: float = field(default_factory=time.time)


# 已知会被结构化的键，其余全部进 extra
_STRUCTURED_KEYS = {
    "description",
    "current_role",
    "project_path",
    "language",
    "specific_file",
    "is_create_mode",
    "completed_steps",
    "healing_attempts",
    "build_retry_count",
    "fix_apply_loop_count",
}


@dataclass
class TaskContext:
    """一次任务的结构化过程状态。"""

    task_id: str
    goal: str = ""
    stage: str = ""
    role: str = ""
    mode: str = "heal"  # create | heal
    project_path: str = ""
    language: str = "python"
    specific_file: str | None = None
    completed_steps: list[str] = field(default_factory=list)

    constraints: list[Constraint] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)
    pending: list[Pending] = field(default_factory=list)
    counters: dict[str, int] = field(default_factory=dict)

    # 未能结构化的原始键值，原样透传
    extra: dict[str, Any] = field(default_factory=dict)
    version: int = 0

    # ---------------------------------------------------------------
    # 与旧字典的双向适配
    # ---------------------------------------------------------------
    @classmethod
    def from_legacy(
        cls, task_id: str, legacy: dict[str, Any] | None, stage: str = ""
    ) -> "TaskContext":
        legacy = dict(legacy or {})
        ctx = cls(task_id=task_id, stage=stage or str(legacy.get("current_state", "")))

        ctx.goal = str(legacy.get("description", "") or "")
        ctx.role = str(legacy.get("current_role", "") or "")
        ctx.project_path = str(legacy.get("project_path", "") or "")
        ctx.language = str(legacy.get("language", "python") or "python")
        ctx.specific_file = legacy.get("specific_file")
        ctx.mode = "create" if legacy.get("is_create_mode") else "heal"
        ctx.completed_steps = list(legacy.get("completed_steps", []) or [])

        ctx.counters["build_retry"] = int(legacy.get("build_retry_count", 0) or 0)
        ctx.counters["fix_loop"] = int(legacy.get("fix_apply_loop_count", 0) or 0)

        for i, raw in enumerate(legacy.get("healing_attempts", []) or [], start=1):
            if not isinstance(raw, dict):
                continue
            ctx.attempts.append(
                Attempt(
                    index=int(raw.get("attempt", i) or i),
                    error_type=str(raw.get("error_type", "")),
                    error_digest=sha256_text(str(raw.get("error_detail", ""))),
                    stage="self_healing",
                    created_at=float(raw.get("timestamp", time.time()) or time.time()),
                    raw=dict(raw),
                )
            )

        ctx.extra = {k: v for k, v in legacy.items() if k not in _STRUCTURED_KEYS}
        return ctx

    def to_legacy(self) -> dict[str, Any]:
        """还原为旧编排逻辑可消费的字典（无损往返的关键）。"""
        legacy: dict[str, Any] = dict(self.extra)

        legacy["description"] = self.goal
        legacy["current_role"] = self.role
        legacy["project_path"] = self.project_path
        legacy["language"] = self.language
        legacy["specific_file"] = self.specific_file
        legacy["is_create_mode"] = self.mode == "create"
        legacy["completed_steps"] = list(self.completed_steps)
        legacy["build_retry_count"] = int(self.counters.get("build_retry", 0))
        legacy["fix_apply_loop_count"] = int(self.counters.get("fix_loop", 0))

        if self.attempts:
            legacy["healing_attempts"] = [
                dict(a.raw)
                if a.raw
                else {
                    "attempt": a.index,
                    "error_type": a.error_type,
                    "error_detail": a.error_digest,
                    "timestamp": a.created_at,
                }
                for a in self.attempts
            ]
        elif "healing_attempts" in self.extra:
            legacy["healing_attempts"] = self.extra["healing_attempts"]

        return legacy

    # ---------------------------------------------------------------
    # 状态操作
    # ---------------------------------------------------------------
    def record_artifact(self, path: str, content: str, produced_by: str = "") -> Artifact:
        art = Artifact(path=path, sha256=sha256_text(content), produced_by=produced_by)
        # 同路径覆盖式更新，避免产物列表随重试无限膨胀
        self.artifacts = [a for a in self.artifacts if a.path != path]
        self.artifacts.append(art)
        return art

    def record_attempt(self, error_type: str, error_detail: str, stage: str = "") -> Attempt:
        att = Attempt(
            index=len(self.attempts) + 1,
            error_type=error_type,
            error_digest=sha256_text(error_detail),
            stage=stage or self.stage,
        )
        self.attempts.append(att)
        return att

    def active_constraints(self, now: float | None = None) -> list[Constraint]:
        return [c for c in self.constraints if c.is_active(now)]

    def add_constraints_from_text(self, text: str, source: str) -> int:
        """把 AGENTS.md 之类的声明式规范拆成独立约束条目。"""
        if not text or not text.strip():
            return 0
        added = 0
        for line in text.splitlines():
            line = line.strip().lstrip("-").lstrip("*").strip()
            if len(line) < 4:
                continue
            self.constraints.append(Constraint(text=line, source=source))
            added += 1
        return added

    def bump(self, key: str, delta: int = 1) -> int:
        self.counters[key] = int(self.counters.get(key, 0)) + delta
        return self.counters[key]

    def reset(self, key: str) -> None:
        self.counters[key] = 0

    def bump_version(self) -> int:
        self.version += 1
        return self.version

    def summary(self) -> dict[str, Any]:
        """给日志/评估器用的轻量快照。"""
        return {
            "task_id": self.task_id,
            "stage": self.stage,
            "mode": self.mode,
            "version": self.version,
            "constraints": len(self.active_constraints()),
            "artifacts": len(self.artifacts),
            "attempts": len(self.attempts),
            "counters": dict(self.counters),
        }
