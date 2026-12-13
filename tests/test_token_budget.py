"""token 预算层测试：单一预算源 + 保守估 token + fail-closed。

设计约束（对应 B 方案审查结论）：
- 全系统只允许一个预算数：prompt_limit = max_context_tokens - reserve_output_tokens，
  杜绝 B 方案里 budget.py 按字节、provider 按字符/1.6、reserve 按 900-512 的三套账矛盾。
- 估算必须保守（宁高估勿低估）：CJK 每字符 1 token，ASCII 每 3 字符 1 token，
  对中文场景不得低于 len/1.6 的口径（B 的近似公式对中文是低估，可能击穿 KV 余量）。
- build_fix_prompt 的预算检查针对**完整** prompt（含 wrapper 与 trace），超限抛异常拒发，
  绝不静默截断后半路发送。
"""

import sys
from pathlib import Path

import pytest

root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))

from utils.token_budget import (
    BudgetExceededError,
    ContextBudget,
    build_fix_prompt,
    clamp_file,
    clamp_trace,
    estimate_tokens,
)

# ---------------------------------------------------------------- estimate_tokens

def test_estimate_tokens_ascii_three_chars_per_token():
    assert estimate_tokens("x" * 3) == 1
    assert estimate_tokens("x" * 6) == 2
    assert estimate_tokens("x" * 30) == 10


def test_estimate_tokens_ascii_rounds_up():
    assert estimate_tokens("x" * 31) == 11


def test_estimate_tokens_cjk_one_token_per_char():
    assert estimate_tokens("修复制表逻辑错误") == 8  # 8 个汉字


def test_estimate_tokens_mixed_sums_both_sides():
    text = "def 修复():"  # ascii: "def ()" + ":" 共 7 字符 -> ceil(7/3)=3; cjk: "修复" -> 2
    assert estimate_tokens(text) == 5


def test_estimate_tokens_chinese_never_below_b_scheme():
    """B 方案 len(text)/1.6 对中文是低估；新估算必须不低于该口径（保守方向）。"""
    zh = "这是一个用于修复报错提示词的中文句子"
    assert estimate_tokens(zh) >= len(zh) / 1.6


def test_estimate_tokens_empty_is_zero():
    assert estimate_tokens("") == 0


# ---------------------------------------------------------------- ContextBudget

def test_prompt_limit_is_the_single_number():
    budget = ContextBudget(max_context_tokens=900, reserve_output_tokens=512)
    assert budget.prompt_limit == 388


def test_reserve_rejects_over_limit_prompt():
    budget = ContextBudget(max_context_tokens=900, reserve_output_tokens=512)
    budget.reserve(388)  # 边界内不抛
    with pytest.raises(BudgetExceededError):
        budget.reserve(389)


def test_output_reserve_larger_than_context_is_config_error():
    with pytest.raises(ValueError):
        ContextBudget(max_context_tokens=900, reserve_output_tokens=900)


# ---------------------------------------------------------------- clamp_trace

def test_clamp_trace_keeps_head_and_tail_lines():
    trace = "TypeError: unsupported operand\n" + "\n".join(
        f"frame {i}" for i in range(30)
    )
    out = clamp_trace(trace, max_lines=12)
    lines = out.splitlines()
    assert lines[0] == "TypeError: unsupported operand"  # 首行错误类型保留
    assert "frame 29" in out  # 尾部真实调用点保留
    assert "frame 5" not in out  # 中间 vendor 栈被裁掉
    assert "(truncated)" in out
    assert len(lines) <= 12 + 2


def test_clamp_trace_short_trace_untouched():
    trace = "a\nb\nc"
    assert clamp_trace(trace, max_lines=12) == trace


# ---------------------------------------------------------------- clamp_file

def _make_file(n: int) -> str:
    return "\n".join(f"line {i}" for i in range(1, n + 1))  # 1-based 行号


def test_clamp_file_keeps_window_around_hint_line():
    content = _make_file(100)
    out = clamp_file(content, hint_line=50, context_lines=3)
    assert "line 50" in out
    assert "line 47" in out and "line 53" in out
    assert "line 40" not in out
    assert "omitted" in out


def test_clamp_file_short_file_untouched():
    content = _make_file(5)
    assert clamp_file(content, hint_line=3, context_lines=3) == content


def test_clamp_file_without_hint_returns_head_only():
    content = _make_file(100)
    out = clamp_file(content, hint_line=None, context_lines=3)
    assert "line 1" in out
    assert "line 99" not in out


# ---------------------------------------------------------------- build_fix_prompt

def test_build_fix_prompt_within_budget_contains_all_parts():
    budget = ContextBudget(max_context_tokens=900, reserve_output_tokens=512)
    prompt = build_fix_prompt(
        file_path="app/Services/Pay.php",
        file_content=_make_file(40),
        trace="Error: division by zero\nframe a\nframe b",
        line=20,
        budget=budget,
        language="php",
    )
    assert "app/Services/Pay.php" in prompt
    assert "division by zero" in prompt
    assert estimate_tokens(prompt) <= budget.prompt_limit


def test_build_fix_prompt_fail_closed_on_oversized_prompt():
    """超限必须拒发（抛异常），而不是返回一个截半的 prompt。"""
    budget = ContextBudget(max_context_tokens=200, reserve_output_tokens=150)
    with pytest.raises(BudgetExceededError):
        build_fix_prompt(
            file_path="app/Big.php",
            file_content=_make_file(500),
            trace="x" * 400,
            line=None,  # 无行号时取头部，文件仍远超窗口
            budget=budget,
            language="php",
        )


def test_build_fix_prompt_budget_check_covers_trace_not_only_file():
    """B 方案 bug：只检查文件切片、漏了 trace 与 wrapper。
    构造文件切片合规但完整 prompt 超限的场景，必须拒发。"""
    budget = ContextBudget(max_context_tokens=200, reserve_output_tokens=170)
    big_trace = "致命错误: " + "栈帧数据" * 60  # 中文 trace, ascii 字节口径会漏判
    with pytest.raises(BudgetExceededError):
        build_fix_prompt(
            file_path="app/Ok.php",
            file_content=_make_file(20),
            trace=big_trace,
            line=10,
            budget=budget,
            language="php",
        )


def test_build_fix_prompt_cjk_heavy_trace_rejected_by_conservative_count():
    """纯中文 trace：len/1.6 口径约 75 token 看似合规，
    保守口径约 120 token 超限——必须按保守口径拒发。"""
    budget = ContextBudget(max_context_tokens=260, reserve_output_tokens=150)  # limit=110
    zh_trace = "错误" * 60  # 120 个汉字 -> 保守 120 token, len/1.6 = 75
    assert int(len(zh_trace) / 1.6) < budget.prompt_limit  # B 口径本会放行
    with pytest.raises(BudgetExceededError):
        build_fix_prompt(
            file_path="app/Svc.php",
            file_content=_make_file(10),
            trace=zh_trace,
            line=5,
            budget=budget,
            language="php",
        )
