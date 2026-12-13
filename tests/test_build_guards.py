"""构建阶段的确定性守卫。

这些规则存在的理由：6.7B 会在「写测试」这种明确指令上直接违规
（把业务代码复制进 tests/），只能由编排层硬拦，不能靠模型自省。
"""

from __future__ import annotations

from evaluator.verdict import IndependentEvaluator, extract_digest
from runtime.session import MAX_PLANNED_FILES, TaskSession


def _bare_session() -> TaskSession:
    return TaskSession.__new__(TaskSession)


# ---------------------------------------------------------------- 假测试拦截


def test_detects_real_pytest_cases():
    code = "from src.x import f\n\n\ndef test_add():\n    assert f(1) == 1\n"
    assert TaskSession._has_test_cases(code) is True


def test_detects_async_and_class_cases():
    assert TaskSession._has_test_cases("async def test_x():\n    pass\n") is True
    assert TaskSession._has_test_cases("class TestRepo:\n    def test_a(self): pass\n") is True


def test_rejects_copied_business_code():
    """真实事故：tests/test_repo.py 是 src/task_repo.py 的逐字复制。"""
    copied = (
        "import json\nimport pytest\n\n\ndef add(title, priority):\n"
        "    ...\n\n\ndef list_tasks():\n    ...\n"
    )
    assert TaskSession._has_test_cases(copied) is False


def test_rejects_empty_or_noise():
    assert TaskSession._has_test_cases("") is False
    assert TaskSession._has_test_cases("# 测试用例\nTODO\n") is False


# ---------------------------------------------------------------- 规划截断


def test_prioritize_truncates_and_orders_source_before_tests():
    session = _bare_session()
    files = [
        "README.md",
        "tests/test_a.py",
        "src/file_tree.py",
        "src/core.py",
        "src/repo.py",
        "tests/test_core.py",
    ]
    out = session._prioritize_planned_files(files)

    assert len(out) == MAX_PLANNED_FILES
    assert "README.md" not in out, "文档优先级最低，超限时先砍"
    assert out[0].startswith("src/"), "源码必须排在测试前面"
    assert "src/file_tree.py" in out


def test_prioritize_keeps_original_order_within_rank():
    session = _bare_session()
    out = session._prioritize_planned_files(["src/b.py", "src/a.py"])
    assert out == ["src/b.py", "src/a.py"]


def test_prioritize_dedupes():
    session = _bare_session()
    out = session._prioritize_planned_files(["src/a.py", "src/a.py", "src/b.py"])
    assert out == ["src/a.py", "src/b.py"]


# ---------------------------------------------------------------- exit 5 语义


def _runner(exit_code: int, stdout: str):
    def _call(command: str, cwd: str):  # noqa: ANN001
        return {"success": exit_code == 0, "exit_code": exit_code, "stdout": stdout, "stderr": ""}

    return _call


def test_exit_5_reports_collection_failure(tmp_path):
    ev = IndependentEvaluator(
        project_path=str(tmp_path),
        adapter=None,
        command_runner=_runner(5, "no tests ran in 0.01s"),
    )
    verdict = ev.run_tests('"py" -m pytest -q')

    assert verdict.passed is False
    assert "没有任何用例被执行" in verdict.reason
    assert "def test_" in verdict.reason


def test_normal_failure_keeps_assert_summary(tmp_path):
    out = "FAILED tests/test_a.py::test_add - assert 1 == 2\n1 failed in 0.1s"
    ev = IndependentEvaluator(
        project_path=str(tmp_path),
        adapter=None,
        command_runner=_runner(1, out),
    )
    verdict = ev.run_tests('"py" -m pytest -q')

    assert verdict.passed is False
    assert "没有任何用例" not in verdict.reason


# ---------------------------------------------------------------- 错误摘要


def test_digest_beats_warning_noise():
    """真实事故：500 字符的 error_message 全是 pytest-asyncio 警告。"""
    noisy = (
        "PytestDeprecationWarning: The configuration option is unset.\n"
        "warnings.warn(PytestDeprecationWarning(...))\n"
        "ERROR tests/test_repo.py - NameError: name 'src' is not defined\n"
    )
    digest = extract_digest(noisy)

    assert "NameError" in digest
    assert "PytestDeprecationWarning" not in digest


def test_digest_falls_back_to_tail_when_nothing_matches():
    out = "随便一段没有关键字的输出"
    assert extract_digest(out) == out


def test_digest_handles_none():
    assert extract_digest(None) == ""
