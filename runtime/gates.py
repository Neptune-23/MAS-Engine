"""四层门控：输入 / 执行 / 结果 / 发布。

全部为**纯确定性**判断，不调用任何模型。
宁可多拦一个可疑动作，也不要让 Agent 带着模糊目标或越权路径开跑。

每层返回 ``GateResult``：
 ``allowed=False`` 时，调用方应把 ``action`` 映射为状态机动作
 （``human_interrupt`` / ``retry`` / ``block``），而不是直接吞掉。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


@dataclass
class GateResult:
    allowed: bool
    gate: str
    reason: str = ""
    action: str = "continue"  # continue | retry | human_interrupt | block

    def __bool__(self) -> bool:
        return self.allowed


def _ok(gate: str) -> GateResult:
    return GateResult(allowed=True, gate=gate, action="continue")


def _deny(gate: str, reason: str, action: str = "block") -> GateResult:
    return GateResult(allowed=False, gate=gate, reason=reason, action=action)


# ---------------------------------------------------------------------------
# 第一层：输入门控
# ---------------------------------------------------------------------------
def input_gate(
    *,
    goal: str,
    project_path: str,
    mode: str = "heal",
    max_goal_len: int = 4000,
) -> GateResult:
    """任务启动前判断：目标是否明确、路径是否可用、模式是否合法。

    目标模糊是「达到最大迭代次数」报错的第一大来源，
    在入口处挡掉，比让 Agent 跑五轮再失败便宜得多。
    """
    gate = "input"
    goal = (goal or "").strip()

    if not goal:
        return _deny(gate, "任务目标为空，无法开始", "human_interrupt")
    if len(goal) > max_goal_len:
        return _deny(
            gate, f"任务目标超长（{len(goal)} > {max_goal_len}），请拆分", "human_interrupt"
        )
    if mode not in {"create", "heal"}:
        return _deny(gate, f"未知运行模式: {mode}", "human_interrupt")

    path = (project_path or "").strip()
    if not path:
        return _deny(gate, "项目路径为空", "human_interrupt")

    if mode == "heal" and not os.path.exists(path):
        return _deny(gate, f"目标路径不存在: {path}", "human_interrupt")

    # 目标里如果全是占位词，视为未定义需求
    vague = {"随便", "看着办", "优化一下", "改一下", "todo", "tbd"}
    if goal.lower() in vague and mode == "create":
        return _deny(gate, f"目标过于模糊，无法生成可验证的验收标准: {goal}", "human_interrupt")

    return _ok(gate)


# ---------------------------------------------------------------------------
# 第二层：执行门控
# ---------------------------------------------------------------------------
# 仅收录「一旦执行基本不可逆」的模式，避免误伤正常构建命令
_DANGEROUS_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\brm\s+(-[a-zA-Z]*[rf][a-zA-Z]*\s+)+/(\s|$)", "递归删除根目录"),
    (r"\brm\s+-rf\s+[a-zA-Z]:[\\/]", "递归删除盘符根目录"),
    (r"\bdel\s+/[fsq]\b.*[a-zA-Z]:[\\/]\s*$", "强制删除盘符根目录"),
    (r"\bformat\s+[a-zA-Z]:", "格式化磁盘"),
    (r"\bmkfs(\.\w+)?\b", "创建文件系统"),
    (r"\bdd\s+.*of=/dev/", "裸写块设备"),
    (r"\bshutdown\b|\breboot\b", "关机/重启"),
    (r"git\s+push\s+.*--force", "强制推送远端"),
    (r"\bdrop\s+database\b", "删除数据库"),
    (r"\bdrop\s+table\b", "删除数据表"),
    (r"\btruncate\s+table\b", "清空数据表"),
    (r":\(\)\s*\{\s*:\|:&\s*\};:", "fork 炸弹"),
    (r"\bchmod\s+-R\s+777\s+/(\s|$)", "全盘提权"),
)
_DANGEROUS_RE = tuple((re.compile(p, re.IGNORECASE), why) for p, why in _DANGEROUS_PATTERNS)

_PATH_ARG_KEYS = ("file_path", "path", "project_path", "target_file", "cwd", "workdir")
_WRITE_TOOLS = {"edit_file", "write_file", "apply_patch", "WRITE_FILE"}


def _resolve_within(target: str, root: str) -> bool:
    """目标路径必须落在 root 之内。"""
    if not target:
        return True
    try:
        t = Path(target).resolve()
        r = Path(root).resolve()
        return t == r or str(t).startswith(str(r) + os.sep)
    except Exception:  # noqa: BLE001
        return False


def execution_gate(
    *,
    tool_name: str,
    args: dict[str, Any] | None = None,
    project_path: str = "",
    allowed_roots: Iterable[str] | None = None,
) -> GateResult:
    """单次工具调用前的门控：路径越界 + 不可逆命令。"""
    gate = "execution"
    args = args or {}

    roots = [project_path] if project_path else []
    if allowed_roots:
        roots.extend([r for r in allowed_roots if r])

    # 1) 路径越界
    if roots:
        for key in _PATH_ARG_KEYS:
            value = args.get(key)
            if not isinstance(value, str) or not value.strip():
                continue
            if not _resolve_within(value, roots[0]) and not any(
                _resolve_within(value, r) for r in roots
            ):
                return _deny(gate, f"路径越界：{key}={value} 不在工作区内", "block")

    # 2) 不可逆命令
    if tool_name in {"execute_shell_command", "run_command", "RUN_COMMAND"}:
        command = str(args.get("command", "") or "")
        for pattern, why in _DANGEROUS_RE:
            if pattern.search(command):
                return _deny(gate, f"拦截不可逆命令（{why}）：{command[:120]}", "human_interrupt")

    # 3) 写工具必须能定位到工作区
    if tool_name in _WRITE_TOOLS and not roots:
        return _deny(gate, f"写操作缺少工作区根路径: {tool_name}", "block")

    return _ok(gate)


# ---------------------------------------------------------------------------
# 第三层：结果门控
# ---------------------------------------------------------------------------
def result_gate(
    *,
    test_report: dict[str, Any] | None = None,
    exit_code: int | None = None,
    require_test: bool = True,
) -> GateResult:
    """判断产物是否通过验收。唯一真值来源是测试，不是模型自述。"""
    gate = "result"
    report = test_report or {}

    if report:
        status = str(report.get("status", "")).lower()
        if status == "pass":
            return _ok(gate)
        if status == "fail":
            msg = str(report.get("error_message", ""))[:300]
            return _deny(gate, f"测试未通过: {msg}", "retry")

    if exit_code is not None:
        if exit_code == 0:
            return _ok(gate)
        return _deny(gate, f"命令退出码非零: {exit_code}", "retry")

    if require_test:
        return _deny(gate, "缺少验收证据（未找到测试报告）", "retry")

    return _ok(gate)


# ---------------------------------------------------------------------------
# 第四层：发布门控
# ---------------------------------------------------------------------------
def publish_gate(
    *,
    mode: str,
    syntax_ok: bool,
    test_passed: bool,
    has_write_permission: bool = False,
    target_is_production: bool = False,
) -> GateResult:
    """决定变更能否进入交付/生产。

    create 模式：静态语法门禁全过即可交付；
    heal 模式：必须测试通过 + 具备写权限；
    任何模式触碰生产环境：一律转人工签字。
    """
    gate = "publish"

    if target_is_production:
        return _deny(gate, "变更目标为生产环境，需人工审批", "human_interrupt")

    if not syntax_ok:
        return _deny(gate, "静态语法门禁未通过", "retry")

    if mode == "create":
        return _ok(gate)

    if not test_passed:
        return _deny(gate, "测试未通过，禁止交付", "retry")

    if not has_write_permission:
        return _deny(gate, "缺少写入权限，禁止自动发布", "human_interrupt")

    return _ok(gate)
