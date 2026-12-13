"""探针：单独追问边界契约，看模型到底输出什么。"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))


from kernel.plan import (
    BOUNDARY_SYSTEM,
    PlannedFunction,
    PlannedModule,
    build_boundary_prompt,
    parse_plan,
)
from mcp_server.llm_provider import LocalLLMProvider

MODULE = PlannedModule(
    path="src/textstat.py",
    summary="文本统计模块",
    functions=[
        PlannedFunction(
            name="line_count",
            signature="def line_count(text: str) -> int:",
            doc="统计文本行数",
        ),
        PlannedFunction(
            name="word_count",
            signature="def word_count(text: str) -> int:",
            doc="统计文本词数",
        ),
        PlannedFunction(
            name="char_count",
            signature="def char_count(text: str) -> int:",
            doc="统计文本字符数",
        ),
        PlannedFunction(
            name="top_three_words",
            signature="def top_three_words(text: str) -> list:",
            doc="返回出现最多的3个词",
        ),
    ],
)


def main() -> int:
    provider = LocalLLMProvider(base_url="http://127.0.0.1:8000/v1")
    prompt = build_boundary_prompt(MODULE)
    print("---- prompt ----")
    print(prompt)
    print("---- 原始输出 ----")
    raw = provider.generate_response(
        system_prompt=BOUNDARY_SYSTEM,
        user_prompt=prompt,
        temperature=0.1,
        current_state="requirement_analysis",
        max_tokens=400,
    )
    print(raw)
    print("---- 解析 ----")
    skeleton = [f"FILE {MODULE.path} :: {MODULE.summary}"]
    for fn in MODULE.functions:
        skeleton.append(
            f"FUNC {MODULE.path} :: {fn.name} :: {fn.signature} :: {fn.doc}"
        )
    parsed = parse_plan("\n".join(skeleton) + "\n" + raw)
    got = parsed.module(MODULE.path)
    if got:
        for fn in got.functions:
            print(f"{fn.name}: {fn.boundaries}")
    print(f"warnings: {parsed.warnings}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
