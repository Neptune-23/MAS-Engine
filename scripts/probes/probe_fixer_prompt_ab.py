"""fixer 提示词 A/B：训练目标是 JSON 信封，生产提示词却要「纯代码」，谁对？

同一批 8 个用例、同一档喂法（生产现状 head400，即 error_message[:400]），
只换 system prompt：
    code  生产现状：只要纯代码，明确禁止 JSON
    json  与训练集对齐：要 {"target_file","fixed_content"} 信封
判据不只看 pytest 是否转绿，还要看产物是否可直接写盘：
    PASS / NOOP / SYNTAX / FAIL / TRUNC，以及 raw 是否为合法 JSON。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from probe_fixer_hard import CASES, build_prompt, run_pytest  # noqa: E402

from adapters.python_adapter import PythonAdapter  # noqa: E402
from mcp_server.llm_provider import TruncatedError, get_llm_provider  # noqa: E402
from runtime.session import classify_fixer_output  # noqa: E402

PROMPTS = {
    "code": (
        "你是一个代码修复专家 Fixer。请修复 PYTHON 代码缺陷。\n"
        "硬性输出要求：\n"
        "1. 只输出目标文件的完整内容，纯代码，不要 JSON、不要解释、不要多文件；\n"
        "2. 除目标文件外不输出任何其他内容。"
    ),
    "json": (
        "你是一个代码修复专家 Fixer。请修复 PYTHON 代码缺陷。\n"
        "硬性输出要求：\n"
        "1. 只输出一个 JSON 对象，不要解释、不要 markdown 围栏、不要多文件；\n"
        '2. JSON 必须含 "target_file" 与 "fixed_content" 两个字段，'
        "fixed_content 是修复后的完整文件内容；\n"
        "3. 不要省略未改动的部分，不要用省略号代替代码。"
    ),
}


def main() -> int:
    provider = get_llm_provider()
    adapter = PythonAdapter()
    print("PROBE:", provider.probe())

    rows = []
    for variant, system in PROMPTS.items():
        for name, buggy, test_src in CASES:
            with tempfile.TemporaryDirectory() as tmp:
                workdir = Path(tmp)
                module = workdir / "pricing.py"
                module.write_text(buggy, encoding="utf-8")
                (workdir / "test_pricing.py").write_text(test_src, encoding="utf-8")
                code, err = run_pytest(workdir)
                if code == 0:
                    print(f"[{variant}][{name}] 用例本身没失败，跳过")
                    continue

                try:
                    raw = provider.generate_response(
                        system_prompt=system,
                        user_prompt=build_prompt(err[:400], buggy),
                        temperature=0.1,
                        current_state="self_healing",
                    )
                except TruncatedError:
                    rows.append({"variant": variant, "case": name, "verdict": "TRUNC", "json": False})
                    print(f"[{variant}][{name}] TRUNC（撞 max_tokens，产物按约定丢弃）")
                    continue

                fixed = adapter.clean_format_code(raw)
                noop, _ = classify_fixer_output(fixed, buggy)
                if noop:
                    verdict = "NOOP"
                else:
                    module.write_text(fixed, encoding="utf-8")
                    code2, err2 = run_pytest(workdir)
                    module.write_text(buggy, encoding="utf-8")
                    verdict = (
                        "PASS"
                        if code2 == 0
                        else ("SYNTAX" if "SyntaxError" in err2 or "IndentationError" in err2 else "FAIL")
                    )

                try:
                    json.loads(raw.strip())
                    json_ok = True
                except Exception:
                    json_ok = False

                rows.append(
                    {"variant": variant, "case": name, "verdict": verdict, "json": json_ok, "raw": raw[:200]}
                )
                print(f"[{variant}][{name}] {verdict}  json={json_ok}  raw={raw[:70]!r}")

    print("\n=== 汇总 ===")
    print(f"{'用例':<16}{'code':<9}{'json':<9}")
    by_case = {}
    for r in rows:
        by_case.setdefault(r["case"], {})[r["variant"]] = r["verdict"]
    for case in [c[0] for c in CASES]:
        if case in by_case:
            print(f"{case:<16}{by_case[case].get('code', '-'):<9}{by_case[case].get('json', '-'):<9}")

    for variant in PROMPTS:
        vr = [r for r in rows if r["variant"] == variant]
        passed = sum(1 for r in vr if r["verdict"] == "PASS")
        noops = sum(1 for r in vr if r["verdict"] == "NOOP")
        syntax = sum(1 for r in vr if r["verdict"] == "SYNTAX")
        trunc = sum(1 for r in vr if r["verdict"] == "TRUNC")
        json_ok = sum(1 for r in vr if r["json"])
        print(
            f"\n[{variant}] PASS {passed}/{len(vr)}  NOOP {noops}  SYNTAX {syntax}  "
            f"TRUNC {trunc}  合法JSON {json_ok}/{len(vr)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
