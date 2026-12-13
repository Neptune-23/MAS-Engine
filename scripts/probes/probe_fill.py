"""能力探针：单函数填充 vs 整文件生成。

用途只有一个——回答「7B 到底能写对多大一粒代码」。
任务取自刚失败的 task queue，函数签名与语义都是需求原文，测试用确定性断言。
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import json
import urllib.request

BASE = "http://127.0.0.1:8000/v1/chat/completions"
MODEL = "mas-developer"

CONTEXT = (
    "项目: Python 任务队列工具。任务用 dict 表示，字段 "
    "id(int 自增)、title(str)、priority(int 1-5，5 最高)、done(bool)、created_at(ISO8601 字符串)。"
)

SPECS = [
    {
        "name": "list_tasks",
        "sig": "def list_tasks(tasks: list[dict]) -> list[dict]:",
        "doc": "返回未完成任务，按 priority 降序、同优先级按 created_at 升序。",
        "constraints": "不修改入参；返回新列表。",
        "test": """
tasks = [
    {"id":1,"priority":3,"done":False,"created_at":"2026-01-01T00:00:02"},
    {"id":2,"priority":5,"done":False,"created_at":"2026-01-01T00:00:03"},
    {"id":3,"priority":3,"done":False,"created_at":"2026-01-01T00:00:01"},
    {"id":4,"priority":5,"done":True, "created_at":"2026-01-01T00:00:00"},
]
assert [t["id"] for t in list_tasks(tasks)] == [2, 3, 1], [t["id"] for t in list_tasks(tasks)]
assert len(tasks) == 4
""",
    },
    {
        "name": "save_tasks",
        "sig": "def save_tasks(path: str, tasks: list[dict]) -> None:",
        "doc": "把 tasks 以 JSON 写入 path，写入必须原子（先写临时文件再替换）。",
        "constraints": "UTF-8；不留下临时文件；不返回内容。",
        "test": """
import os, json, tempfile
d = tempfile.mkdtemp()
p = os.path.join(d, "tasks.json")
save_tasks(p, [{"id": 1, "title": "x"}])
with open(p, encoding="utf-8") as f:
    assert json.load(f) == [{"id": 1, "title": "x"}]
assert not os.path.exists(p + ".tmp"), "残留临时文件"
""",
    },
    {
        "name": "complete",
        "sig": "def complete(tasks: list[dict], task_id: int) -> list[dict]:",
        "doc": "把指定 id 的任务标记为 done 并返回列表；任务不存在时抛 KeyError。",
        "constraints": "不修改原 dict，返回新列表。",
        "test": """
tasks = [{"id": 1, "done": False}]
r = complete(tasks, 1)
assert r[0]["done"] is True
assert tasks[0]["done"] is False, "不应改入参"
try:
    complete([{"id": 1, "done": False}], 99)
    raise AssertionError("应该抛 KeyError")
except KeyError:
    pass
""",
    },
    {
        "name": "stats",
        "sig": "def stats(tasks: list[dict]) -> dict:",
        "doc": '返回 {"total": 总数, "done": 已完成数, "by_priority": {优先级: 数量}}。',
        "constraints": "返回 dict，不要返回 tuple。",
        "test": """
tasks = [
    {"id":1,"priority":1,"done":True},
    {"id":2,"priority":1,"done":False},
    {"id":3,"priority":5,"done":False},
]
s = stats(tasks)
assert isinstance(s, dict), type(s)
assert s["total"] == 3 and s["done"] == 1
assert s["by_priority"][1] == 2 and s["by_priority"][5] == 1
""",
    },
    {
        "name": "next_id",
        "sig": "def next_id(tasks: list[dict]) -> int:",
        "doc": "返回下一个可用 id：空列表返回 1，否则最大 id + 1。",
        "constraints": "不修改入参。",
        "test": """
assert next_id([]) == 1
assert next_id([{"id": 3}, {"id": 7}]) == 8
""",
    },
]


def call(system: str, user: str, max_tokens: int) -> str:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        BASE,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"] or ""


def clean(text: str) -> str:
    """去掉代码围栏，只留代码。"""
    t = text.strip()
    if "```" in t:
        parts = t.split("```")
        # 取最长的一段，规避开头的语言标记
        body = max(parts[1:], key=len) if len(parts) > 1 else t
        if body.lstrip().startswith(("python", "py")):
            body = body.split("\n", 1)[-1]
        return body.strip()
    return t


SINGLE_SYSTEM = (
    "你是一个精通 PYTHON 的开发工程师。只输出这一个函数的完整代码，"
    "包含 def 行；不要输出其他函数、不要写 main、不要解释。"
)

STRICT_SYSTEM = (
    "你是一个精通 PYTHON 的开发工程师。只输出这一个函数，包含 def 行和直接可运行的函数体。"
    "硬性禁止：docstring、doctest 示例（>>>）、注释、示例调用、main、任何解释文字。"
    "代码紧凑，不要罗列多余分支。"
)


def user_prompt(spec: dict) -> str:
    return (
        f"{CONTEXT}\n\n"
        f"函数签名: {spec['sig']}\n"
        f"语义: {spec['doc']}\n"
        f"约束: {spec['constraints']}\n\n"
        "只输出该函数的完整实现。"
    )


def try_import(ns: dict, spec: dict) -> tuple[bool, str]:
    try:
        exec(spec["test"], ns)
        return True, ""
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def run_single(spec: dict, strict: bool = True) -> tuple[bool, str, str]:
    system = STRICT_SYSTEM if strict else SINGLE_SYSTEM
    raw = call(system, user_prompt(spec), 500)
    code = clean(raw)
    ns: dict = {"json": json}
    try:
        exec("import json, os\n" + code, ns)
    except Exception as e:  # noqa: BLE001
        return False, f"代码无法执行: {type(e).__name__}: {e}", raw
    ok, err = try_import(ns, spec)
    return ok, err, raw


def run_whole() -> tuple[int, list[tuple[str, bool, str]], str]:
    """对照组：一次要 5 个函数，模拟整文件生成。"""
    listing = "\n".join(
        f"- {s['sig']}  # {s['doc']}" for s in SPECS
    )
    user = (
        f"{CONTEXT}\n\n请实现以下 5 个函数，全部放在同一个文件里：\n{listing}\n\n"
        "直接输出完整代码。"
    )
    raw = call(STRICT_SYSTEM, user, 1200)
    code = clean(raw)
    ns: dict = {"json": json}
    try:
        exec("import json, os\n" + code, ns)
    except Exception as e:  # noqa: BLE001
        return 0, [(s["name"], False, f"整体无法执行: {e}") for s in SPECS], raw

    results = []
    for spec in SPECS:
        if spec["name"] not in ns:
            results.append((spec["name"], False, "函数未定义"))
            continue
        ok, err = try_import(ns, spec)
        results.append((spec["name"], ok, err))
    passed = sum(1 for _, ok, _ in results if ok)
    return passed, results, raw


def main() -> None:
    print("=" * 66)
    print("A. 单函数填充（每次只给一个签名）")
    print("=" * 66)
    single_pass = 0
    for i, spec in enumerate(SPECS, 1):
        ok, err, raw = run_single(spec)
        single_pass += int(ok)
        print(f"[{i}/{len(SPECS)}] {spec['name']:<12} {'PASS' if ok else 'FAIL'}  {err[:90]}")
        if not ok:
            print(f"      输出前 160 字: {raw[:160]!r}")

    print()
    print("=" * 66)
    print("B. 整文件生成（一次要 5 个函数，max_tokens=768）")
    print("=" * 66)
    whole_pass, results, raw = run_whole()
    for name, ok, err in results:
        print(f"     {name:<12} {'PASS' if ok else 'FAIL'}  {err[:90]}")

    total = len(SPECS)
    print()
    print("=" * 66)
    print(f"单函数填充: {single_pass}/{total}  通过率 {single_pass/total:.0%}")
    print(f"整文件生成: {whole_pass}/{total}  通过率 {whole_pass/total:.0%}")
    print("=" * 66)


if __name__ == "__main__":
    main()
