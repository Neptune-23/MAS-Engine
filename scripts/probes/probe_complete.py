"""诊断：complete 为什么 800 token 还写不完。"""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
_sys.path.insert(0, str(_Path(__file__).resolve().parent))

from demo_fill import CONTEXT, SPECS

from kernel.fill import SYSTEM
from mcp_server.llm_provider import LocalLLMProvider

spec = next(s for s in SPECS if s.name == "complete")
prompt = "\n\n".join(
    [
        f"项目背景: {CONTEXT}",
        f"函数签名: {spec.signature}",
        f"语义: {spec.doc}",
        f"约束: {spec.constraints}",
        "同文件已实现的函数签名（可直接调用）:\n"
        "def next_id(tasks: list[dict]) -> int:\n"
        "def list_tasks(tasks: list[dict]) -> list[dict]:\n"
        "def save_tasks(path: str, tasks: list[dict]) -> None:",
        "只输出该函数的完整实现。",
    ]
)

provider = LocalLLMProvider(base_url="http://127.0.0.1:8000/v1")
try:
    out = provider.generate_response(
        system_prompt=SYSTEM,
        user_prompt=prompt,
        temperature=0.1,
        current_state="code_construction",
        max_tokens=800,
    )
    print("OK chars:", len(out))
    print(out[:1200])
except Exception as e:
    print("EXC:", type(e).__name__, e)
