"""函数级填充器：脚手架 + 单函数生成 + 逐函数验收 + 带反馈重采。

为什么不做整文件生成（2026-12-13 实测，DeepSeek-Coder-6.7B + 5 LoRA）：

- 一次写 5 个函数：0/5。1200 token 仍截断，产物整体不可执行；
- 一次写 1 个函数：2/5；再禁止 docstring/doctest 后 4/5。

瓶颈不是语法或逻辑能力，而是输出纪律（docstring 里塞 doctest 把预算吃光）
和多函数之间的耦合。所以这里只做一件事：一次一个函数，产出立刻用
确定性断言验收，不过就带着失败原因重采，绝不让没验过的代码进目标文件。
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Callable

SYSTEM = (
    "你是一个精通 PYTHON 的开发工程师。只输出这一个函数，包含 def 行和直接可运行的函数体。"
    "硬性禁止：docstring、doctest 示例（>>>）、注释、示例调用、main、任何解释文字。"
    "代码紧凑，不要罗列多余分支。"
)


@dataclass
class FunctionSpec:
    """一个待填充的函数：签名、语义、约束、验收断言。"""

    name: str
    signature: str
    doc: str
    constraints: str = ""
    test: str = ""

    def skeleton(self) -> str:
        return f"{self.signature}\n    raise NotImplementedError({self.name!r})\n"


@dataclass
class FillResult:
    name: str
    ok: bool
    attempts: int
    reason: str = ""
    code: str = ""
    disputed: bool = False


@dataclass
class FillReport:
    code: str = ""
    results: list[FillResult] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.ok)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def disputed(self) -> list[str]:
        return [r.name for r in self.results if r.disputed]

    def summary(self) -> str:
        base = f"{self.passed}/{self.total}"
        if self.disputed:
            base += f"（{len(self.disputed)} 个断言可疑: {', '.join(self.disputed)}）"
        return base


def strip_fence(text: str) -> str:
    """去掉代码围栏；模型经常在代码前后写一句人话。"""
    t = (text or "").strip()
    if "```" not in t:
        return t
    parts = t.split("```")
    if len(parts) < 3:
        return t
    body = parts[1]
    first_line = body.lstrip().split("\n", 1)[0].strip().lower()
    if first_line in ("python", "py", "python3"):
        body = body.split("\n", 1)[-1]
    return body.strip()


def extract_function(text: str, name: str) -> str:
    """只取目标函数的源码；模型多给了别的函数一律丢掉。"""
    body = strip_fence(text)
    if not body:
        return ""
    try:
        tree = ast.parse(body)
    except SyntaxError:
        return ""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            seg = ast.get_source_segment(body, node)
            return (seg or "").strip()
    return ""


def check_implementation(code: str, name: str) -> tuple[bool, str]:
    """确定性空壳检查：能解析、目标函数存在、函数体不是 pass / 纯 raise。

    这条检查不依赖模型给的断言。没有断言时，它至少能挡住「函数体留空」
    「只写 raise NotImplementedError」「直接 pass 骗过收集」这类假实现。
    """
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return False, f"语法错误: {e.msg} (line {e.lineno})"
    fn = next(
        (
            n
            for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
        ),
        None,
    )
    if fn is None:
        return False, f"未找到函数 {name}"
    body = [
        n
        for n in fn.body
        if not (
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, str)
        )
    ]
    if not body:
        return False, "函数体为空（只有 docstring）"
    if len(body) == 1 and isinstance(body[0], ast.Pass):
        return False, "函数体只有 pass"
    if len(body) == 1 and isinstance(body[0], ast.Raise):
        exc = body[0].exc
        target = ""
        if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name):
            target = exc.func.id
        elif isinstance(exc, ast.Name):
            target = exc.id
        if target in ("NotImplementedError", "NotImplemented"):
            return False, "函数体仍是 NotImplementedError 骨架"
    return True, ""


class FunctionFiller:
    """给定 generate(system, user, max_tokens) -> str，逐个把函数填出来。"""

    def __init__(
        self,
        generate: Callable[[str, str, int], str],
        *,
        max_attempts: int = 3,
        max_tokens: int = 600,
        context: str = "",
        timeout: int = 30,
        allow_disputed: bool = False,
    ):
        self._generate = generate
        self.max_attempts = max(1, int(max_attempts))
        self.max_tokens = int(max_tokens)
        self.context = context
        self.timeout = timeout
        # 断言来自模型（而不是人）时才打开：连续多份相同实现都卡在同一条断言，
        # 更可能是断言写错。断言是人给的时候保持严格，三次不过就留骨架。
        self.allow_disputed = allow_disputed

    # ------------------------------------------------------------------
    def scaffold(self, specs: list[FunctionSpec], header: str = "") -> str:
        parts = [header.strip()] if header.strip() else []
        parts.extend(spec.skeleton() for spec in specs)
        return "\n\n\n".join(parts).rstrip() + "\n"

    def fill(
        self, specs: list[FunctionSpec], header: str = ""
    ) -> FillReport:
        known: dict[str, str] = {}
        results: list[FillResult] = []

        for spec in specs:
            code, attempts, reason, feedback = "", 0, "", ""
            disputed = False
            rejected: list[str] = []
            for attempt in range(1, self.max_attempts + 1):
                attempts = attempt
                prompt = self._prompt(spec, specs, known, feedback)
                try:
                    raw = self._generate(SYSTEM, prompt, self.max_tokens)
                except Exception as e:  # noqa: BLE001
                    msg = str(e)
                    if "截断" in msg or "length" in msg.lower():
                        reason = f"生成被截断: {msg[:120]}"
                        # 截断是「太长」而不是「写错」，必须换指令，否则重采只会得到同样的长文
                        feedback = (
                            "上次生成被截断（超出 token 预算）。这次必须显著更短："
                            "禁止 docstring、禁止注释、禁止解释异常行为，函数体控制在 8 行以内。"
                        )
                    else:
                        reason = f"生成失败: {msg[:160]}"
                        feedback = reason
                    continue

                candidate = extract_function(raw, spec.name)
                if not candidate:
                    reason = "未解析到目标函数（可能被截断，或只给了函数体没有 def）"
                    feedback = reason + " 请只输出一个完整函数，不要 docstring。"
                    continue

                ok, err = check_implementation(candidate, spec.name)
                if not ok:
                    reason = err
                    feedback = f"上次输出是空壳: {err}。必须写出真正的实现逻辑。"
                    continue

                ok, err = self._verify(header, known, spec, candidate)
                if ok:
                    code, reason = candidate, ""
                    break
                rejected.append(candidate)
                reason = err
                feedback = f"上次输出未通过断言: {err[:200]}。修正后重新输出该函数。"

            if self.allow_disputed and not code and len(rejected) >= 2:
                # 连续多次写出同一份实现，却始终卡在同一条断言上：
                # 大概率是断言本身写错了（实测 char_count("Hello World") == 10，
                # 实际是 11）。这时不能把实现丢掉，标记为断言可疑，交给真实测试裁决。
                shapes = {re.sub(r"\s+", " ", c).strip() for c in rejected}
                if len(shapes) == 1:
                    code = rejected[0]
                    disputed = True
                    reason = "实现多次一致但断言始终不通过，判定为断言可疑（未采信断言）"

            if code:
                known[spec.name] = code
                results.append(
                    FillResult(spec.name, True, attempts, reason, code, disputed)
                )
            else:
                results.append(FillResult(spec.name, False, attempts, reason, ""))

        return FillReport(code=self._assemble(header, specs, known), results=results)

    # ------------------------------------------------------------------
    def _prompt(
        self,
        spec: FunctionSpec,
        specs: list[FunctionSpec],
        known: dict[str, str],
        feedback: str,
    ) -> str:
        others = [s.signature for s in specs if s.name in known and s.name != spec.name]
        known_block = "\n".join(others) if others else "（同文件其他函数尚未实现）"
        parts = [
            f"项目背景: {self.context}" if self.context else "",
            (
                f"【必须满足，违反即判错】\n{spec.constraints}"
                if spec.constraints
                else ""
            ),
            f"函数签名: {spec.signature}",
            f"语义: {spec.doc}",
            f"同文件已实现的函数签名（可直接调用）:\n{known_block}",
        ]
        if feedback:
            parts.append(f"注意: {feedback}")
        parts.append("只输出该函数的完整实现。")
        return "\n\n".join(p for p in parts if p)

    def _verify(
        self,
        header: str,
        known: dict[str, str],
        spec: FunctionSpec,
        candidate: str,
    ) -> tuple[bool, str]:
        """在独立进程里跑 spec.test。断言失败即拒绝该候选。"""
        source = "\n\n\n".join(
            [p for p in [header.strip(), *known.values(), candidate] if p.strip()]
        )
        script = source.rstrip() + "\n\n\n" + (
            spec.test
            or f"assert callable(globals().get({spec.name!r})), '模块可执行但找不到函数'"
        ) + "\n"

        tmpdir = tempfile.mkdtemp(prefix="mas_fill_")
        path = os.path.join(tmpdir, f"_check_{spec.name}.py")
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(script)
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.run(
                [sys.executable, path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                env=env,
                cwd=tmpdir,
            )
            if proc.returncode == 0:
                return True, ""
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            tail = " | ".join(detail[-3:]) if detail else f"exit {proc.returncode}"
            return False, tail[:400]
        except subprocess.TimeoutExpired:
            return False, f"断言执行超时（>{self.timeout}s），疑似死循环"
        finally:
            for f in os.listdir(tmpdir):
                try:
                    os.unlink(os.path.join(tmpdir, f))
                except OSError:
                    pass
            try:
                os.rmdir(tmpdir)
            except OSError:
                pass

    def _assemble(
        self, header: str, specs: list[FunctionSpec], known: dict[str, str]
    ) -> str:
        parts = [header.strip()] if header.strip() else []
        for spec in specs:
            parts.append(known.get(spec.name) or spec.skeleton().rstrip())
        return "\n\n\n".join(parts).rstrip() + "\n"
