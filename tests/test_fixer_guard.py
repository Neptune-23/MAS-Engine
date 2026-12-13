"""fixer「零改动」守卫的契约测试。

背景（真实实测）：把可变默认值 `tags=[]` 这类签名级缺陷喂给 mas-fixer，
模型把输入原样返回——语法合法、JSON 合法、不报异常，但一个字符没改。
改造前 session 会照常写盘，于是出现「修了一版、测试还是红」的假动作，
把重试次数耗光。空输出更糟：`clean_format_code` 返回 "" 时会把目标文件
写成 0 字节，等于毁掉源码。
"""

import ast
from pathlib import Path

import pytest

from runtime.session import FIXER_NOOP_LIMIT, classify_fixer_output

REPO_ROOT = Path(__file__).resolve().parent.parent
SESSION_PY = REPO_ROOT / "runtime" / "session.py"


@pytest.mark.parametrize(
    "fixed,source,is_noop,reason_kw",
    [
        ("", "x = 1\n", True, "空输出"),
        ("   \n\t\n", "x = 1\n", True, "空输出"),
        (None, "x = 1\n", True, "空输出"),
        ("x = 1", "x = 1", True, "完全一致"),
        ("x = 1\n\n", "  x = 1  ", True, "完全一致"),  # strip 后相同，换行差异不算改动
        ("x = 2", "x = 1", False, ""),
        ("x = 1\n# 说明", "x = 1", False, ""),  # 只加注释也算改动，不在本守卫拦截范围
    ],
)
def test_classify_fixer_output(fixed, source, is_noop, reason_kw):
    got_noop, got_reason = classify_fixer_output(fixed, source)
    assert got_noop is is_noop
    if is_noop:
        assert reason_kw in got_reason
    else:
        assert got_reason == ""


def test_noop_guard_is_wired_into_self_healing():
    """守卫必须真的挂在 _stage_self_healing 里，不能只是写了个函数没人调。"""
    tree = ast.parse(SESSION_PY.read_text(encoding="utf-8"))
    target = next(
        (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_stage_self_healing"),
        None,
    )
    assert target is not None, "runtime/session.py 里找不到 _stage_self_healing"

    called = {
        node.func.id
        for node in ast.walk(target)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "classify_fixer_output" in called, "零改动守卫没有接进修复路径，等于没加"

    # 守卫必须在构造写盘动作块之前——顺序错了就变成「先写盘再判空」
    guard_lines = [
        node.lineno
        for node in ast.walk(target)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "classify_fixer_output"
    ]
    write_chunk_lines = [
        node.lineno
        for node in ast.walk(target)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "ActionChunk"
    ]
    assert guard_lines and write_chunk_lines
    assert min(guard_lines) < min(write_chunk_lines), "守卫必须位于构造 ActionChunk 之前"


def test_noop_limit_is_sane():
    # 1 次太紧（第一次往往只是没理解缺陷）；超过 3 次等于把迭代预算喂给空转
    assert 2 <= FIXER_NOOP_LIMIT <= 3
