"""验证 Windows 侧到 WSL 推理服务的链路与角色路由。"""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))


from mcp_server.llm_provider import get_llm_provider  # noqa: E402

provider = get_llm_provider()
print("PROBE:", provider.probe())

for state in ("code_construction", "self_healing"):
    text = provider.generate_response(
        system_prompt="你是一个高级 Python 开发工程师，只输出代码。",
        user_prompt="写一个函数 add(a, b) 返回两数之和。",
        temperature=0.1,
        current_state=state,
    )
    print(f"--- {state} -> {provider.last_metrics['role']} ---")
    print(text[:400])
    print("METRICS:", provider.last_metrics)
