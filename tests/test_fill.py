"""函数级填充器的行为契约。

核心主张：只让模型写一个函数、写完立刻验收、不过就带着原因重采，
绝不让未验证的代码进目标文件。
"""

from __future__ import annotations

from kernel.fill import (
    FunctionFiller,
    FunctionSpec,
    extract_function,
    strip_fence,
)


def _gen(outputs: list[str]):
    calls: list[tuple[str, int]] = []

    def gen(system: str, user: str, max_tokens: int) -> str:
        calls.append((user, max_tokens))
        return outputs.pop(0)

    return gen, calls


ADD = FunctionSpec(
    name="add",
    signature="def add(a, b):",
    doc="返回两数之和。",
    test="assert add(1, 2) == 3\nassert add(-1, 1) == 0",
)

BAD = "def add(a, b):\n    return a - b\n"
GOOD = "def add(a, b):\n    return a + b\n"


# ---------------------------------------------------------------- 解析


def test_strip_fence_handles_python_fence():
    text = "```python\ndef f():\n    return 1\n```"
    assert strip_fence(text) == "def f():\n    return 1"


def test_strip_fence_keeps_bare_code():
    assert strip_fence("def f():\n    pass") == "def f():\n    pass"


def test_extract_only_target_function():
    text = "```python\ndef a():\n    return 1\n\n\ndef b():\n    return 2\n```"
    got = extract_function(text, "b")
    assert got.startswith("def b")
    assert "def a" not in got


def test_extract_returns_empty_on_truncated_code():
    """截断产物一律丢弃——残缺代码落盘是历史事故根因。"""
    assert extract_function("def add(a, b:\n    return", "add") == ""


def test_extract_returns_empty_when_name_missing():
    assert extract_function("def other():\n    pass", "add") == ""


# ---------------------------------------------------------------- 脚手架


def test_scaffold_marks_unimplemented():
    code = FunctionFiller(lambda *_: "", ).scaffold(
        [ADD], header="import os"
    )
    assert "import os" in code
    assert "raise NotImplementedError" in code
    assert "def add(a, b):" in code


# ---------------------------------------------------------------- 重采


def test_retry_after_failed_assertion():
    gen, calls = _gen([BAD, GOOD])
    report = FunctionFiller(gen, max_attempts=2).fill([ADD])

    assert report.passed == 1
    assert report.results[0].attempts == 2
    assert "a + b" in report.code
    assert len(calls) == 2
    assert "未通过断言" in calls[1][0], "重采必须带上失败原因"


def test_gives_up_and_keeps_skeleton():
    gen, _ = _gen([BAD, BAD])
    report = FunctionFiller(gen, max_attempts=2).fill([ADD])

    assert report.passed == 0
    assert "raise NotImplementedError" in report.code
    assert "a - b" not in report.code, "未验证的代码绝不能进文件"


def test_disputed_keeps_consistent_implementation():
    """断言来自模型时：多份相同实现都卡在同一条断言，保留实现并标记争议。"""
    gen, _ = _gen([BAD, BAD, BAD])
    report = FunctionFiller(gen, max_attempts=3, allow_disputed=True).fill([ADD])

    assert report.passed == 1
    assert report.disputed == ["add"]
    assert "a - b" in report.code
    assert "断言可疑" in report.results[0].reason


def test_truncation_feedback_asks_for_shorter_output():
    def gen(system: str, user: str, max_tokens: int) -> str:
        raise RuntimeError("生成被 max_tokens=600 截断（600 tok），产物已丢弃")

    report = FunctionFiller(gen, max_attempts=2).fill([ADD])
    assert report.passed == 0
    assert "截断" in report.results[0].reason


def test_truncation_scenario_reports_reason():
    calls: list[str] = []

    def gen(system: str, user: str, max_tokens: int) -> str:
        calls.append(user)
        if len(calls) == 1:
            raise RuntimeError("生成被 max_tokens=600 截断")
        return GOOD

    report = FunctionFiller(gen, max_attempts=2).fill([ADD])
    assert report.passed == 1
    assert "更短" in calls[1] or "禁止 docstring" in calls[1]


# ---------------------------------------------------------------- 上下文


def test_later_functions_see_earlier_signatures():
    calls: list[str] = []

    def gen(system: str, user: str, max_tokens: int) -> str:
        calls.append(user)
        if "函数签名: def sub" in user:
            return "def sub(a, b):\n    return a - b\n"
        return "def add(a, b):\n    return a + b\n"

    second = FunctionSpec(
        name="sub", signature="def sub(a, b):", doc="返回差", test="assert sub(3, 1) == 2"
    )
    report = FunctionFiller(gen, max_attempts=1).fill([ADD, second])

    assert report.passed == 2
    assert "def add(a, b):" in calls[1], "后写的函数应看到已实现函数的签名"


def test_report_summary():
    gen, _ = _gen([GOOD])
    report = FunctionFiller(gen, max_attempts=1).fill([ADD])
    assert report.summary() == "1/1"
