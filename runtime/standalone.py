"""standalone 模式入口。

改造前这里是 1101 行的编排实现，现在只剩组装：
把命令行参数交给 ``TaskSession``，由它驱动状态机。

真正的阶段逻辑在 ``runtime.session``，每个状态一个方法。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# 允许作为独立模块运行
_ROOT = Path(__file__).resolve().parent.parent
for _p in (str(_ROOT), str(_ROOT / "mcp_server")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from runtime.session import (  # noqa: E402,F401
    CONTINUE,
    FALLTHROUGH,
    STOP,
    TaskSession,
    _w,
    gate_is_enforcing,
    record_precheck_rejection,
    render_report,
)


def run_standalone(
    args: Any,
    *,
    state_machine: Any = None,
    event_store: Any = None,
    llm_provider: Any = None,
) -> int:
    """执行一次 standalone 任务，返回进程退出码。"""
    session = TaskSession(
        args,
        state_machine=state_machine,
        event_store=event_store,
        llm_provider=llm_provider,
    )
    return session.run()
