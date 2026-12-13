"""独立评估器。

职责边界（刻意收窄）：
 只读事件流、只跑测试、只输出判定。
 **不写任何项目文件、不生成补丁、不调用生成模型。**

为什么必须独立：让写代码的角色自己判断「修好了没有」，
在结构上就存在自评偏差；评估角色必须是另一条路径。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class Verdict:
    """一次评估的结论。"""

    passed: bool
    reason: str = ""
    source: str = "unknown"  # test / syntax / static / manual
    evidence: dict[str, Any] = field(default_factory=dict)
    duration: float = 0.0

    def to_event(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reason": self.reason,
            "source": self.source,
            "evidence": self.evidence,
            "duration": round(self.duration, 3),
        }


# pytest 尾部汇总行： "3 failed, 10 passed in 1.23s"
_PYTEST_SUMMARY = re.compile(
    r"(?P<failed>\d+)\s+failed|(?P<passed>\d+)\s+passed|(?P<errors>\d+)\s+error", re.IGNORECASE
)


def parse_pytest_summary(output: str) -> dict[str, int]:
    """从 pytest 输出里提取通过/失败计数，缺失项记 0。"""
    counts = {"passed": 0, "failed": 0, "errors": 0}
    for match in _PYTEST_SUMMARY.finditer(output or ""):
        if match.group("failed"):
            counts["failed"] = max(counts["failed"], int(match.group("failed")))
        if match.group("passed"):
            counts["passed"] = max(counts["passed"], int(match.group("passed")))
        if match.group("errors"):
            counts["errors"] = max(counts["errors"], int(match.group("errors")))
    return counts


class IndependentEvaluator:
    """只读评估器。

    ``command_runner`` 可注入，便于单元测试时替换为假执行器。
    """

    def __init__(
        self,
        *,
        project_path: str,
        adapter: Any = None,
        command_runner: Callable[..., str] | None = None,
    ) -> None:
        self.project_path = str(project_path)
        self.adapter = adapter
        self._runner = command_runner

    # ------------------------------------------------------------------
    def _run(self, command: str) -> dict[str, Any]:
        runner = self._runner
        if runner is None:
            from tools.exec_tools import execute_shell_command_impl

            runner = execute_shell_command_impl
        try:
            raw = runner(command, self.project_path)
            return json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "exit_code": -1, "stderr": str(exc)}

    # ------------------------------------------------------------------
    def check_syntax(self, files: list[str]) -> Verdict:
        """静态语法门禁：逐文件调用适配器校验，首个失败即返回。"""
        started = time.time()
        if not self.adapter:
            return Verdict(
                passed=False, reason="未装配语言适配器，无法执行语法门禁", source="syntax"
            )

        checked = 0
        for rel in files or []:
            path = Path(self.project_path) / rel
            if not path.exists():
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
            ok, msg = self.adapter.validate_syntax(rel, content)
            if not ok:
                return Verdict(
                    passed=False,
                    reason=f"语法校验失败: {rel} -> {msg}",
                    source="syntax",
                    evidence={"failed_file": rel, "checked": checked},
                    duration=time.time() - started,
                )
            checked += 1

        return Verdict(
            passed=True,
            reason=f"全部 {checked} 个文件通过语法门禁",
            source="syntax",
            evidence={"checked": checked},
            duration=time.time() - started,
        )

    # ------------------------------------------------------------------
    def run_tests(self, command: str | None = None) -> Verdict:
        """执行测试命令并给出判定。唯一真值来源。"""
        started = time.time()
        if command is None:
            if not self.adapter:
                return Verdict(passed=False, reason="缺少测试命令", source="test")
            command = self.adapter.get_test_command(Path(self.project_path))

        res = self._run(command)
        exit_code = res.get("exit_code")
        output = f"{res.get('stdout', '')}\n{res.get('stderr', '')}".strip()
        counts = parse_pytest_summary(output)
        passed = bool(res.get("success")) and exit_code == 0

        if not passed and (exit_code == 5 or "no tests ran" in output):
            # exit 5 不是断言失败，是「一条用例都没收集到」——最常见的成因是
            # 测试文件里没有 def test_ 函数，或 import 直接断了
            reason = (
                "测试收集失败：没有任何用例被执行（exit 5）。"
                "通常是测试文件里没有 def test_ 函数，或 import 失败。"
            )
        else:
            reason = "测试通过" if passed else _summarize_failure(output, counts)
        return Verdict(
            passed=passed,
            reason=reason,
            source="test",
            evidence={
                "command": command,
                "exit_code": exit_code,
                "counts": counts,
                "tail": output[-800:],
                "raw": res,
            },
            duration=time.time() - started,
        )

    # ------------------------------------------------------------------
    def evaluate(self, files: list[str] | None = None) -> Verdict:
        """组合评估：先语法门禁，再物理测试。

        短任务可在只需要语法结论时传 ``files``；否则跑完整测试。
        """
        if files:
            syntax = self.check_syntax(files)
            if not syntax.passed:
                return syntax
        return self.run_tests()


def extract_digest(output: str | None, limit: int = 1200) -> str:
    """从测试输出里挑出有诊断价值的行。

    pytest 的 warning 会把 tail 占满，直接取尾部会让 fixer 看不到真正的错误行。
    """
    text = output or ""
    keys = (
        "FAILED",
        "ERROR",
        "NameError",
        "ImportError",
        "ModuleNotFoundError",
        "AttributeError",
        "TypeError",
        "AssertionError",
        "SyntaxError",
        "no tests ran",
        "E   ",
    )
    lines = [ln for ln in text.splitlines() if any(k in ln for k in keys)]
    if not lines:
        return text[-limit:]
    return "\n".join(lines)[-limit:]


def _summarize_failure(output: str, counts: dict[str, int]) -> str:
    if counts["failed"] or counts["errors"]:
        return f"测试失败：{counts['failed']} failed / {counts['errors']} errors"
    tail = (output or "").strip().splitlines()
    return "测试失败：" + (tail[-1][:200] if tail else "无输出")
