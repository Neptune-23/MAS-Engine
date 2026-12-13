"""复现：developer 写 src/task_model.py 时为何 768 token 仍不停止。"""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
import json
import urllib.request

TASK = (
    "构建一个 Python 任务队列命令行工具。任务字段: id(自增int)、title(str)、"
    "priority(1-5，5最高)、done(bool)、created_at(ISO8601)。要求: 1) add(title, priority) "
    "追加任务并持久化到 data/tasks.json，写入必须原子(先写临时文件再替换); "
    "2) list_tasks() 返回未完成任务，按 priority 降序、同优先级按 created_at 升序; "
    "3) complete(task_id) 标记完成，任务不存在时抛 KeyError; "
    "4) stats() 返回 total、done、by_priority 三项统计; "
    "5) 用 argparse 提供 add/list/done/stats 子命令; "
    "6) 附 pytest 测试，覆盖排序规则、complete 的 KeyError、持久化往返。"
)

SYSTEM = (
    "你是一个精通 PYTHON 的高级开发工程师 Developer。"
    "请直接输出目标文件的完整源码，放在 ``` 代码块中。"
)
USER = f"需求: {TASK}\n正在编写文件: src/task_model.py\n\n请给出该文件的完整可运行代码。"

payload = {
    "model": "mas-developer",
    "messages": [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": USER},
    ],
    "temperature": 0.1,
    "max_tokens": 768,
}

req = urllib.request.Request(
    "http://127.0.0.1:8000/v1/chat/completions",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(req, timeout=600) as resp:
    data = json.loads(resp.read().decode("utf-8"))

choice = data["choices"][0]
content = choice["message"]["content"] or ""
print("finish_reason:", choice.get("finish_reason"))
print("usage:", data.get("usage"))
print("chars:", len(content), "| fences:", content.count("```"))
print("=" * 60)
print("HEAD:", repr(content[:300]))
print("-" * 60)
print("TAIL:", repr(content[-500:]))
print("=" * 60)
print(content[:1500])
