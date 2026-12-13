"""探针：6.7B 能不能把「一个文件」规划成合法的行式 DSL。"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import os

from kernel.plan import PLAN_SYSTEM, build_plan_prompt, parse_plan
from mcp_server.llm_provider import LocalLLMProvider

CASES = [
    (
        "Python 任务队列命令行工具。任务用 dict 表示，字段 "
        "id(int 自增)、title(str)、priority(int 1-5，5 最高)、done(bool)、"
        "created_at(ISO8601 字符串)。要能新增、列出未完成、完成、统计。",
        "src/queue.py",
    ),
    (
        "Python 文本统计模块。统计一段文本的行数、词数、字符数、出现最多的 3 个词。",
        "src/textstat.py",
    ),
]


def main() -> int:
    provider = LocalLLMProvider(base_url="http://127.0.0.1:8000/v1")
    role = os.environ.get("MAS_PLAN_ROLE", "requirement_analysis")
    print(f"角色: {role}\n")
    for desc, path in CASES:
        print("=" * 78)
        print(f"目标文件: {path}")
        print("=" * 78)
        prompt = build_plan_prompt(desc, path, adapter_name="python")
        try:
            raw = provider.generate_response(
                system_prompt=PLAN_SYSTEM,
                user_prompt=prompt,
                temperature=0.1,
                current_state=role,
                max_tokens=700,
            )
        except Exception as e:  # noqa: BLE001
            print(f"!! 生成失败: {e}")
            continue

        print("---- 原始输出 ----")
        print(raw.strip()[:1600])
        print("---- 解析结果 ----")
        parsed = parse_plan(raw)
        for mod in parsed.modules:
            print(f"文件 {mod.path} | 职责 {mod.summary}")
            print(f"  imports: {mod.imports}")
            for fn in mod.functions:
                print(f"  函数 {fn.name}")
                print(f"    签名: {fn.signature}")
                print(f"    语义: {fn.doc}")
                print(f"    断言: {fn.asserts}")
        print(f"警告 {len(parsed.warnings)} 条: {parsed.warnings[:8]}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
