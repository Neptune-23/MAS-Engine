"""端到端验证：脚手架 + 单函数填充，能不能把 0/5 变成 5/5 交付。"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import os
import shutil
import subprocess
import sys

from kernel.fill import FunctionFiller, FunctionSpec
from mcp_server.llm_provider import LocalLLMProvider

OUT = r"D:\tmp\mas_fill"

CONTEXT = (
    "Python 任务队列工具。任务用 dict 表示，字段 "
    "id(int 自增)、title(str)、priority(int 1-5，5 最高)、done(bool)、created_at(ISO8601 字符串)。"
)

SPECS = [
    FunctionSpec(
        name="next_id",
        signature="def next_id(tasks: list[dict]) -> int:",
        doc="返回下一个可用 id：空列表返回 1，否则最大 id + 1。",
        constraints="不修改入参。",
        test="""
assert next_id([]) == 1
assert next_id([{"id": 3}, {"id": 7}]) == 8
""",
    ),
    FunctionSpec(
        name="list_tasks",
        signature="def list_tasks(tasks: list[dict]) -> list[dict]:",
        doc="返回未完成任务，按 priority 降序、同优先级按 created_at 升序。",
        constraints="不修改入参；返回新列表。",
        test="""
tasks = [
    {"id":1,"priority":3,"done":False,"created_at":"2026-01-01T00:00:02"},
    {"id":2,"priority":5,"done":False,"created_at":"2026-01-01T00:00:03"},
    {"id":3,"priority":3,"done":False,"created_at":"2026-01-01T00:00:01"},
    {"id":4,"priority":5,"done":True, "created_at":"2026-01-01T00:00:00"},
]
assert [t["id"] for t in list_tasks(tasks)] == [2, 3, 1]
assert len(tasks) == 4
""",
    ),
    FunctionSpec(
        name="save_tasks",
        signature="def save_tasks(path: str, tasks: list[dict]) -> None:",
        doc="把 tasks 以 JSON 写入 path，写入必须原子（先写临时文件再替换）。",
        constraints="UTF-8；不留下临时文件。",
        test="""
import os, json, tempfile
d = tempfile.mkdtemp()
p = os.path.join(d, "tasks.json")
save_tasks(p, [{"id": 1, "title": "x"}])
with open(p, encoding="utf-8") as f:
    assert json.load(f) == [{"id": 1, "title": "x"}]
assert not os.path.exists(p + ".tmp"), "残留临时文件"
""",
    ),
    FunctionSpec(
        name="complete",
        signature="def complete(tasks: list[dict], task_id: int) -> list[dict]:",
        doc="把指定 id 的任务标记为 done 并返回列表；任务不存在时抛 KeyError。",
        constraints=(
            "先复制新列表 [dict(t) for t in tasks] 再改，禁止原地修改；"
            "只把 id == task_id 的那一项 done 置 True，其他项保持不变；"
            "遍历结束后仍未找到则 raise KeyError(task_id)。"
        ),
        test="""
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
    ),
    FunctionSpec(
        name="stats",
        signature="def stats(tasks: list[dict]) -> dict:",
        doc='返回 {"total": 总数, "done": 已完成数, "by_priority": {优先级: 数量}}。',
        constraints="返回 dict，不要返回 tuple。",
        test="""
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
    ),
]

HEADER = "import json\nimport os\nimport tempfile"


def as_test(name: str, body: str) -> str:
    lines = body.strip("\n").splitlines()
    indented = "\n".join(("    " + ln) if ln.strip() else "" for ln in lines)
    return f"def test_{name}():\n{indented}\n"


def main() -> int:
    if os.path.exists(OUT):
        shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(os.path.join(OUT, "src"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "tests"), exist_ok=True)

    provider = LocalLLMProvider(base_url="http://127.0.0.1:8000/v1")

    def generate(system: str, user: str, max_tokens: int) -> str:
        return provider.generate_response(
            system_prompt=system,
            user_prompt=user,
            temperature=0.1,
            current_state="code_construction",
            max_tokens=max_tokens,
        )

    filler = FunctionFiller(generate, max_attempts=3, max_tokens=800, context=CONTEXT)
    report = filler.fill(SPECS, header=HEADER)

    src_path = os.path.join(OUT, "src", "queue.py")
    with open(src_path, "w", encoding="utf-8") as f:
        f.write(report.code)

    imports = "from src.queue import " + ", ".join(s.name for s in SPECS)
    test_body = "\n\n".join(as_test(s.name, s.test) for s in SPECS)
    test_path = os.path.join(OUT, "tests", "test_queue.py")
    with open(test_path, "w", encoding="utf-8") as f:
        f.write(f"import json\nimport os\nimport tempfile\n{imports}\n\n\n{test_body}")

    for r in report.results:
        flag = "PASS" if r.ok else "FAIL"
        print(f"  {r.name:<12} {flag}  attempts={r.attempts}  {r.reason[:100]}")

    print(f"\n填充结果: {report.summary()}")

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
    print((proc.stdout or "").strip()[-1200:])
    if proc.returncode != 0:
        print("---- stderr ----")
        print((proc.stderr or "").strip()[-600:])

    print(f"\n交付判定: {'✅ 全部通过' if proc.returncode == 0 else '❌ 未通过'}")
    print(f"文件: {src_path}")
    return 0 if proc.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
