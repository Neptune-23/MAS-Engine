"""运行时层：任务状态、事件流、门控与编排循环。

对外只暴露四件事：
 ``TaskContext``  —— 结构化任务状态
 ``EventStore``   —— append-only 事件流
 ``gates``        —— 四层确定性门控
 ``run_standalone`` —— 单机任务编排入口
"""

from .store import EventStore
from .task import (
    Artifact,
    Attempt,
    Constraint,
    Decision,
    EventKind,
    Pending,
    TaskContext,
    sha256_text,
)

__all__ = [
    "Artifact",
    "Attempt",
    "Constraint",
    "Decision",
    "EventKind",
    "EventStore",
    "Pending",
    "TaskContext",
    "sha256_text",
]
