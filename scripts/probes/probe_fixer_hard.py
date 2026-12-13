"""难度梯度实测：fixer 在非算术类缺陷上到底能不能修。

每个用例都是「真实 pytest 失败 -> 生产同款 fixer 提示词 -> 写回 -> 再跑 pytest」。
系统提示词直接取自 production（build_fixer_system_prompt），避免探针与线上漂移。
同时对比两种报错喂法：
    head400   改造前的历史喂法（error_message[:400]，只给开头）
    verdict+src  现在的生产喂法（判据行 + 失败用例源码，见 condense_error_message）
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from adapters.python_adapter import PythonAdapter  # noqa: E402
from mcp_server.llm_provider import TruncatedError, get_llm_provider  # noqa: E402
from runtime.session import (  # noqa: E402
    build_fixer_system_prompt,
    classify_fixer_output,
    condense_error_message,
)

FIXER_SYSTEM = build_fixer_system_prompt("PYTHON")


CASES = [
    (
        "1-单字符算术",
        "def apply_discount(price, discount):\n    return price * (1.0 + discount)\n",
        "from pricing import apply_discount\n\n\n"
        "def test_discount():\n    assert apply_discount(100, 0.2) == 80.0\n",
    ),
    (
        "2-表达式语义",
        "def tax(price, rate):\n    return price + rate\n",
        "from pricing import tax\n\n\n"
        "def test_tax():\n    assert abs(tax(200, 0.13) - 226.0) < 1e-9\n",
    ),
    (
        "3-切片边界",
        "def last_n(items, n):\n    return items[-n - 1:-1]\n",
        "from pricing import last_n\n\n\n"
        "def test_last_n():\n    assert last_n([1, 2, 3, 4], 2) == [3, 4]\n",
    ),
    (
        "4-异常契约",
        "def find(tasks, task_id):\n"
        "    for task in tasks:\n"
        "        if task['id'] == task_id:\n"
        "            return task\n"
        "    return None\n",
        "import pytest\n\nfrom pricing import find\n\n\n"
        "def test_find_missing():\n    with pytest.raises(KeyError):\n        find([], 9)\n",
    ),
    (
        "5-可变默认值",
        'def add_tag(tags=[], tag="x"):\n    tags.append(tag)\n    return tags\n',
        "from pricing import add_tag\n\n\n"
        "def test_no_state_leak():\n    add_tag()\n    assert add_tag() == ['x']\n",
    ),
    (
        "6-精度",
        "def split_bill(total, people):\n    return round(total / people)\n",
        "from pricing import split_bill\n\n\n"
        "def test_split():\n    assert split_bill(100, 3) == 33.33\n",
    ),
    (
        "7-缺导入",
        "def parse_date(text):\n"
        "    return datetime.strptime(text, '%Y-%m-%d')\n",
        "from pricing import parse_date\n\n\n"
        "def test_parse():\n    assert parse_date('2020-01-01').year == 2020\n",
    ),
    (
        "8-空输入分支",
        "def summarize(items):\n"
        "    return {'count': len(items), 'total': sum(items)}\n\n\n"
        "def average(items):\n"
        "    stats = summarize(items)\n"
        "    return stats['total'] / stats['count']\n",
        "from pricing import average\n\n\n"
        "def test_empty():\n    assert average([]) == 0.0\n",
    ),
]


def run_pytest(workdir: Path) -> tuple[int, str]:
    env = dict(os.environ)
    env["NO_COLOR"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", "test_pricing.py"],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def build_prompt(error_text: str, source: str) -> str:
    return (
        "文件: pricing.py\n"
        "结论: 单元测试失败\n"
        f"报错信息:\n{error_text}\n"
        f"源码:\n{source}"
    )


def assertion_block(err: str, limit: int = 400) -> str:
    """从 pytest 输出里挑出真正有信息量的几行：断言、异常行、失败用例名。"""
    picked = []
    for line in err.splitlines():
        stripped = line.strip()
        if (
            stripped.startswith("E ")
            or stripped.startswith("assert ")
            or stripped.startswith("FAILED ")
            or "Error" in stripped
            or stripped.startswith("def test_")
        ):
            picked.append(line.rstrip())
        if sum(len(p) + 1 for p in picked) >= limit:
            break
    return "\n".join(picked)[:limit] if picked else err[-limit:]


def failure_line(err: str) -> str:
    for line in err.splitlines():
        if line.strip().startswith("E "):
            return line.strip()[:110]
    for line in reversed(err.splitlines()):
        text = line.strip()
        if text and "warning" not in text.lower() and "Docs:" not in text:
            return text[:110]
    return ""


def main() -> int:
    provider = get_llm_provider()
    adapter = PythonAdapter()
    print("PROBE:", provider.probe())

    rows = []
    for name, buggy, test_src in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            module = workdir / "pricing.py"
            module.write_text(buggy, encoding="utf-8")
            (workdir / "test_pricing.py").write_text(test_src, encoding="utf-8")

            code, err = run_pytest(workdir)
            if code == 0:
                print(f"[{name}] ✗ 用例本身没失败，跳过")
                continue

            for variant in ("head400", "verdict+src"):
                error_text = err[:400] if variant == "head400" else condense_error_message(err)
                try:
                    raw = provider.generate_response(
                        system_prompt=FIXER_SYSTEM,
                        user_prompt=build_prompt(error_text, buggy),
                        temperature=0.1,
                        current_state="self_healing",
                    )
                except TruncatedError as exc:
                    rows.append(
                        {
                            "case": name,
                            "variant": variant,
                            "verdict": "TRUNC",
                            "bleed": False,
                            "json": False,
                            "tok": (exc.metrics or {}).get("completion_tokens"),
                            "sec": (exc.metrics or {}).get("elapsed_s"),
                            "trunc": True,
                        }
                    )
                    print(f"[{name}][{variant}] TRUNC  产物按约定丢弃: {exc}")
                    continue
                fixed = adapter.clean_format_code(raw)
                noop, noop_reason = classify_fixer_output(fixed, buggy)
                if noop:
                    # 守卫拦截：不写盘，只记判定结果——这正是 session 现在的行为
                    code2, err2 = code, err
                else:
                    module.write_text(fixed, encoding="utf-8")
                    code2, err2 = run_pytest(workdir)
                    module.write_text(buggy, encoding="utf-8")

                json_ok = True
                try:
                    json.loads(raw.strip())
                except Exception:
                    json_ok = False

                if noop:
                    verdict = "NOOP"
                else:
                    verdict = "PASS" if code2 == 0 else ("SYNTAX" if "SyntaxError" in err2 or "IndentationError" in err2 else "FAIL")
                m = provider.last_metrics
                rows.append(
                    {
                        "case": name,
                        "variant": variant,
                        "verdict": verdict,
                        "bleed": "###" in raw,
                        "json": json_ok,
                        "tok": m.get("completion_tokens"),
                        "sec": m.get("elapsed_s"),
                        "trunc": m.get("truncated"),
                        "detail": noop_reason if noop else ("" if code2 == 0 else failure_line(err2)),
                        "raw": raw[:180],
                    }
                )
                print(
                    f"[{name}][{variant}] {verdict}  tok={m.get('completion_tokens')} "
                    f"{m.get('elapsed_s')}s  bleed={'###' in raw}  json={json_ok}"
                )
                if noop:
                    print(f"    守卫: {noop_reason}（输出与源码逐字节相同，改判不写盘）")
                    print(f"    模型: {rows[-1]['raw']!r}")
                elif code2 != 0:
                    print(f"    断言: {rows[-1]['detail']}")
                    print(f"    模型: {rows[-1]['raw']!r}")

    print("\n=== 汇总 ===")
    print(f"{'用例':<16}{'喂法':<10}{'结果':<8}{'tok':>5}{'秒':>7}{'泄漏':>6}{'JSON':>6}")
    for r in rows:
        print(
            f"{r['case']:<16}{r['variant']:<10}{r['verdict']:<8}"
            f"{str(r['tok']):>5}{str(r['sec']):>7}{str(r['bleed']):>6}{str(r['json']):>6}"
        )
    passed = sum(1 for r in rows if r["verdict"] == "PASS")
    noops = sum(1 for r in rows if r["verdict"] == "NOOP")
    real_fail = sum(1 for r in rows if r["verdict"] in ("FAIL", "SYNTAX", "TRUNC"))
    print(f"\n通过 {passed}/{len(rows)}，空转 {noops}（守卫已拦截，未写盘），真失败 {real_fail}")
    return 0 if real_fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())


