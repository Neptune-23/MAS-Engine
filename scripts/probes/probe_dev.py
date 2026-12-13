"""诊断：developer 在真实编排 prompt 下到底输出了什么。"""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
import json
import urllib.request

SYSTEM = (
    "你是一个精通 PYTHON 的高级开发工程师 Developer。"
    "请直接输出目标文件的完整源码，放在 ``` 代码块中。"
)
USER = (
    "需求: 写一个 Python 模块 utils.py，提供 add(a,b) 和 sub(a,b) 两个函数\n"
    "正在编写文件: src/utils.py\n\n"
    "请给出该文件的完整可运行代码。"
)

payload = {
    "model": "mas-developer",
    "messages": [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": USER},
    ],
    "temperature": 0.1,
    "max_tokens": 1200,
}

req = urllib.request.Request(
    "http://127.0.0.1:8000/v1/chat/completions",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(req, timeout=300) as resp:
    data = json.loads(resp.read().decode("utf-8"))

choice = data["choices"][0]
print("finish_reason:", choice["finish_reason"])
print("usage:", data.get("usage"))
print("=" * 60)
print(choice["message"]["content"])
print("=" * 60)
print("chars:", len(choice["message"]["content"]))
