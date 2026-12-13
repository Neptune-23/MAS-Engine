"""函数级规划解析器与空壳检查的行为测试。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kernel.fill import check_implementation
from kernel.plan import build_plan_prompt, parse_plan

SAMPLE = """FILE src/queue.py :: 任务队列的存储与查询
IMPORT src/queue.py :: import json
IMPORT src/queue.py :: import os
FUNC src/queue.py :: next_id :: def next_id(tasks: list[dict]) -> int: :: 空列表返回1，否则最大id+1
TEST src/queue.py :: next_id :: next_id([]) == 1
TEST src/queue.py :: next_id :: next_id([{"id": 3}]) == 4
FUNC src/queue.py :: list_tasks :: def list_tasks(tasks: list[dict]) -> list[dict]: :: 返回未完成任务
END
"""


def test_parse_plan_basic():
    parsed = parse_plan(SAMPLE)
    assert len(parsed.modules) == 1
    mod = parsed.modules[0]
    assert mod.path == "src/queue.py"
    assert mod.summary == "任务队列的存储与查询"
    assert mod.imports == ["import json", "import os"]
    assert [f.name for f in mod.functions] == ["next_id", "list_tasks"]
    assert mod.functions[0].doc == "空列表返回1，否则最大id+1"
    assert mod.functions[0].asserts == ['next_id([]) == 1', 'next_id([{"id": 3}]) == 4']


def test_test_block_adds_assert_keyword():
    mod = parse_plan(SAMPLE).modules[0]
    block = mod.functions[0].test_block()
    assert block.splitlines()[0] == "assert next_id([]) == 1"
    assert all(line.startswith("assert ") for line in block.splitlines())


def test_header_dedupes_imports():
    text = """FILE a.py :: x
IMPORT a.py :: import os
IMPORT a.py :: import os
FUNC a.py :: f :: def f() -> int: :: 返回1
END"""
    mod = parse_plan(text).modules[0]
    assert mod.header() == "import os"


def test_fence_and_language_line_ignored():
    text = """```python
FILE a.py :: x
FUNC a.py :: f :: def f() -> int: :: 返回1
TEST a.py :: f :: f() == 1
```
"""
    parsed = parse_plan(text)
    assert len(parsed.modules) == 1
    assert parsed.modules[0].functions[0].name == "f"


def test_unknown_line_only_warns():
    text = """这是一句解释
FILE a.py :: x
随便写的垃圾
FUNC a.py :: f :: def f() -> int: :: 返回1
TEST a.py :: f :: f() == 1
END"""
    parsed = parse_plan(text)
    assert len(parsed.modules) == 1
    assert len(parsed.warnings) == 2


def test_invalid_signature_dropped():
    text = """FILE a.py :: x
FUNC a.py :: broken :: def broken( -> : :: 坏签名
FUNC a.py :: good :: def good() -> int: :: 好签名
TEST a.py :: good :: good() == 1
END"""
    parsed = parse_plan(text)
    assert [f.name for f in parsed.modules[0].functions] == ["good"]
    assert any("签名不可解析" in w for w in parsed.warnings)


def test_test_for_unknown_function_dropped():
    text = """FILE a.py :: x
FUNC a.py :: f :: def f() -> int: :: 返回1
TEST a.py :: ghost :: ghost() == 1
END"""
    parsed = parse_plan(text)
    assert parsed.modules[0].functions[0].asserts == []
    assert any("TEST 无归属" in w for w in parsed.warnings)


def test_signature_without_colon_is_fixed():
    text = """FILE a.py :: x
FUNC a.py :: f :: def f() -> int :: 返回1
END"""
    parsed = parse_plan(text)
    assert parsed.modules[0].functions[0].signature.endswith(":")


def test_keyword_glued_to_path():
    text = """FILEsrc/a.py :: 职责
FUNCsrc/a.py :: f :: def f() -> int: :: 返回1
TESTsrc/a.py :: f :: f() == 1
END"""
    parsed = parse_plan(text)
    assert len(parsed.modules) == 1
    assert parsed.modules[0].path == "src/a.py"
    assert parsed.modules[0].functions[0].name == "f"


def test_module_without_functions_removed():
    text = """FILE empty.py :: 空文件
FILE a.py :: 有函数
FUNC a.py :: f :: def f() -> int: :: 返回1
END"""
    parsed = parse_plan(text)
    assert [m.path for m in parsed.modules] == ["a.py"]


def test_empty_output_yields_nothing():
    parsed = parse_plan("")
    assert parsed.modules == []
    assert parsed.warnings == []


def test_parse_boundary_feeds_both_sides():
    text = """FILE a.py :: x
FUNC a.py :: f :: def f(text: str) -> int: :: 计数
BOUNDARY a.py :: f :: "" => 0
BOUNDARY a.py :: f :: "a" => 1
TEST a.py :: f :: f("ab") == 2
END"""
    fn = parse_plan(text).modules[0].functions[0]
    assert fn.boundaries == [('""', "0"), ('"a"', "1")]
    assert fn.boundary_asserts() == ['f("") == 0', 'f("a") == 1']
    assert fn.all_asserts() == ['f("") == 0', 'f("a") == 1', 'f("ab") == 2']
    assert 'f("") 必须返回 0' in fn.boundary_constraints()
    # 契约必须先于普通用例出现在测试块里
    assert fn.test_block().splitlines()[0] == 'assert f("") == 0'


def test_boundary_with_equals_form():
    text = """FILE a.py :: x
FUNC a.py :: f :: def f(text: str) -> int: :: 计数
BOUNDARY a.py :: f :: "" == 0
END"""
    fn = parse_plan(text).modules[0].functions[0]
    assert fn.boundaries == [('""', "0")]


def test_boundary_for_unknown_function_dropped():
    text = """FILE a.py :: x
FUNC a.py :: f :: def f() -> int: :: 返回1
BOUNDARY a.py :: ghost :: "" => 0
END"""
    parsed = parse_plan(text)
    assert parsed.modules[0].functions[0].boundaries == []
    assert any("BOUNDARY" in w for w in parsed.warnings)


def test_arrow_signature_form():
    """模型第六种写法：`类型:参数 => 返回类型:返回名`，无路径短形式。"""
    text = """FILE a.py :: x
FUNC a.py :: count_lines :: str:text => int:line_count :: 统计行数
END"""
    parsed = parse_plan(text)
    fn = parsed.modules[0].functions[0]
    assert fn.signature == "def count_lines(text: str) -> int:"
    assert fn.name == "count_lines"


def test_build_plan_prompt_contains_key_parts():
    prompt = build_plan_prompt("写个队列", "src/queue.py", adapter_name="python")
    assert "写个队列" in prompt
    assert "src/queue.py" in prompt
    assert "FUNC" in prompt


# ---------------------------------------------------------------------------
# 空壳检查：不依赖模型给的断言也要挡住假实现
# ---------------------------------------------------------------------------


def test_check_rejects_pass_only():
    ok, reason = check_implementation("def f():\n    pass\n", "f")
    assert not ok
    assert "pass" in reason


def test_check_rejects_skeleton():
    ok, reason = check_implementation(
        "def f():\n    raise NotImplementedError('f')\n", "f"
    )
    assert not ok
    assert "骨架" in reason


def test_check_rejects_empty_body():
    ok, reason = check_implementation('def f():\n    """只有文档"""\n', "f")
    assert not ok
    assert "为空" in reason


def test_check_accepts_real_implementation():
    ok, _ = check_implementation("def f() -> int:\n    return 1\n", "f")
    assert ok


def test_check_rejects_wrong_name():
    ok, reason = check_implementation("def g():\n    return 1\n", "f")
    assert not ok
    assert "未找到" in reason
