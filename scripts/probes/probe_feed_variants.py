"""单用例喂法对比：同一个缺陷，3 种报错喂法 × 3 次采样。

目的不是证明「谁更好看」，而是分清单次 FAIL 是喂法问题还是采样噪声——
6.7B 4-bit 在 temp=0.1 下对提示词长度/噪声极敏感，一次结果不能当结论。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from probe_fixer_hard import CASES, build_prompt, run_pytest  # noqa: E402

from adapters.python_adapter import PythonAdapter  # noqa: E402
from mcp_server.llm_provider import get_llm_provider  # noqa: E402
from runtime.session import build_fixer_system_prompt, condense_error_message  # noqa: E402

CASE_INDEX = int(sys.argv[1]) if len(sys.argv) > 1 else 3
SAMPLES = int(sys.argv[2]) if len(sys.argv) > 2 else 3

name, buggy, test_src = CASES[CASE_INDEX]
adapter = PythonAdapter()
provider = get_llm_provider()
system = build_fixer_system_prompt("PYTHON")

with tempfile.TemporaryDirectory() as tmp:
    wd = Path(tmp)
    module = wd / "pricing.py"
    module.write_text(buggy, encoding="utf-8")
    (wd / "test_pricing.py").write_text(test_src, encoding="utf-8")
    code, err = run_pytest(wd)

    feeds = {
        "head400": err[:400],
        "verdict": "\n".join(
            ln for ln in err.splitlines()
            if ln.strip().startswith(("E ", "FAILED ", "with pytest.raises")) or "DID NOT RAISE" in ln
        )[:600],
        "verdict+src": "\n".join(
            ln for ln in err.splitlines()
            if ln.strip().startswith(("E ", "> ", "FAILED ", "assert ", "def test_", "with pytest.raises"))
            and not ln.strip().startswith("E       +")
        )[:600],
        "head+tail": condense_error_message(err),
    }

    print(f"用例: {name}   err 全长 {len(err)}")
    for tag, feed in feeds.items():
        results = []
        for _ in range(SAMPLES):
            raw = provider.generate_response(
                system_prompt=system,
                user_prompt=build_prompt(feed, buggy),
                temperature=0.1,
                current_state="self_healing",
            )
            fixed = adapter.clean_format_code(raw)
            module.write_text(fixed, encoding="utf-8")
            code2, err2 = run_pytest(wd)
            module.write_text(buggy, encoding="utf-8")
            results.append("PASS" if code2 == 0 else "FAIL")
        print(f"[{tag:<9}] {results}  feed={len(feed)}字符")
