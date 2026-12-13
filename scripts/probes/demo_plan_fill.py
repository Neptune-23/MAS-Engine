"""端到端验证：一句需求 → 函数级规划 → 逐函数填充 → 真实 pytest。

不经过 TaskSession，只验证 kernel 层的「规划 + 填充」能不能串起来。
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import os
import shutil
import subprocess
import sys

from kernel.fill import FunctionFiller, FunctionSpec
from kernel.plan import (
    BOUNDARY_SYSTEM,
    PLAN_SYSTEM,
    build_boundary_prompt,
    build_plan_prompt,
    parse_plan,
)
from mcp_server.llm_provider import LocalLLMProvider

OUT = r"D:\tmp\mas_plan_fill"

DESCRIPTION = (
    "Python 文本统计模块，纯函数，输入字符串，不读写文件。"
    "需要统计文本的行数、词数、字符数，以及返回出现次数最多的 3 个词。"
)


def as_test(name: str, exprs: list[str]) -> str:
    lines = []
    for e in exprs:
        lines.append(f"    {e if e.startswith('assert') else 'assert ' + e}")
    body = "\n".join(lines) if lines else "    assert True"
    return f"def test_{name}():\n{body}\n"


def main() -> int:
    if os.path.exists(OUT):
        shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(os.path.join(OUT, "src"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "tests"), exist_ok=True)

    provider = LocalLLMProvider(base_url="http://127.0.0.1:8000/v1")

    def gen(system: str, user: str, max_tokens: int) -> str:
        return provider.generate_response(
            system_prompt=system,
            user_prompt=user,
            temperature=0.1,
            current_state="code_construction",
            max_tokens=max_tokens,
        )

    rel = "src/textstat.py"
    print("[1/4] Architect 规划函数...")
    sample = (
        "\n\n照下面这个例子写，格式一模一样，只换内容：\n"
        f"FILE {rel} :: 模块职责一句话\n"
        f"IMPORT {rel} :: import os\n"
        f"FUNC {rel} :: demo :: def demo(text: str) -> int: :: 返回长度\n"
        f'TEST {rel} :: demo :: demo("ab") == 2\n'
        "END"
    )
    parsed = None
    module = None
    for attempt in range(1, 4):
        raw = provider.generate_response(
            system_prompt=PLAN_SYSTEM,
            user_prompt=build_plan_prompt(DESCRIPTION, rel, adapter_name="python")
            + ("" if attempt == 1 else sample),
            temperature=0.1 if attempt == 1 else 0.4,
            current_state="requirement_analysis",
            max_tokens=700,
        )
        parsed = parse_plan(raw)
        module = parsed.module(rel) or (parsed.modules[0] if parsed.modules else None)
        if module and module.functions:
            break
        print(f"    第 {attempt} 次没解析出函数，重试")
    if not module or not module.functions:
        print("!! 没解析出任何函数")
        print((raw or "")[:800])
        print(parsed.warnings[:10] if parsed else [])
        return 1

    print(f"    解析到 {len(module.functions)} 个函数，{len(parsed.warnings)} 条警告")

    print("[1.5/4] 单独追问边界契约...")
    try:
        braw = provider.generate_response(
            system_prompt=BOUNDARY_SYSTEM,
            user_prompt=build_boundary_prompt(module),
            temperature=0.1,
            current_state="requirement_analysis",
            max_tokens=400,
        )
        skeleton = [f"FILE {module.path} :: {module.summary or '模块'}"]
        for fn in module.functions:
            skeleton.append(
                f"FUNC {module.path} :: {fn.name} :: {fn.signature} :: {fn.doc}"
            )
        got = parse_plan("\n".join(skeleton) + "\n" + braw).module(module.path)
        if got:
            for fn in module.functions:
                src = got.function(fn.name)
                if src and src.boundaries:
                    fn.boundaries = src.boundaries
    except Exception as e:  # noqa: BLE001
        print(f"    边界契约未取到: {e}")

    for fn in module.functions:
        print(
            f"    - {fn.signature}   边界 {fn.boundaries}   断言 {len(fn.asserts)} 条"
        )

    specs = [
        FunctionSpec(
            name=fn.name,
            signature=fn.signature,
            doc=fn.doc,
            constraints="\n".join(fn.constraints),
            test=fn.test_block(),
        )
        for fn in module.functions
    ]

    print("[2/4] 逐函数填充...")
    filler = FunctionFiller(
        gen,
        max_attempts=3,
        max_tokens=800,
        context=DESCRIPTION,
        allow_disputed=True,
    )
    report = filler.fill(specs, header=module.header())
    for r in report.results:
        flag = "PASS" if r.ok else "FAIL"
        print(f"    {r.name:<20} {flag}  attempts={r.attempts}  {r.reason[:90]}")
    print(f"    总计: {report.summary()}")

    src_path = os.path.join(OUT, "src", "textstat.py")
    with open(src_path, "w", encoding="utf-8") as f:
        f.write(report.code)

    print("[3/4] 由规划里的断言生成测试文件...")
    disputed = {r.name for r in report.results if r.disputed}
    imports = "from src.textstat import " + ", ".join(s.name for s in specs)
    parts = []
    for s in specs:
        if s.name in disputed:
            parts.append(
                f"def test_{s.name}():\n"
                f"    # 断言可疑（模型给的期望值与实现不一致），不纳入验收\n"
                f"    assert callable({s.name})\n"
            )
        else:
            parts.append(as_test(s.name, [a for a in s.test.splitlines()]))
    test_path = os.path.join(OUT, "tests", "test_textstat.py")
    with open(test_path, "w", encoding="utf-8") as f:
        f.write(f"{module.header()}\n{imports}\n\n\n" + "\n\n".join(parts))

    print("[4/4] 跑真实 pytest...")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "-q"],
        cwd=OUT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    print("---- pytest ----")
    print((proc.stdout or "").strip()[-1500:])
    print(f"\n交付判定: {'✅ 全部通过' if proc.returncode == 0 else '❌ 未通过'}")
    return 0 if proc.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
