"""调用点收敛防护：全仓库引用的模型名必须是服务端存在的 5 个 adapter 之一。

背景（真实 bug）：scripts/benchmark_complex_tasks.py 曾传 default_model="mas-fixer-specialist"，
该名字不在 mas_service.py 的 ADAPTER_MAP 中，服务端对未知 model 静默 fallback 到
mas-architect（mas_service.py:197）——压测测的根本不是 fixer，数字全部失真。

本测试是防回归护栏：任何新代码再写一个不存在的模型名，CI 直接红。
"""

import re
from pathlib import Path

from mcp_server.llm_provider import KNOWN_ROLES

REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = ["mcp_server", "kernel", "tools", "utils", "scripts", "adapters", "config"]

# 匹配任意 "mas-xxx" 形态的模型引用（含带后缀的变体，如 mas-fixer-specialist）
MODEL_REF_RE = re.compile(r'"(mas-[a-z0-9\-]+)"')


def _all_model_refs():
    refs = []
    for d in SCAN_DIRS:
        for py in (REPO_ROOT / d).rglob("*.py"):
            text = py.read_text(encoding="utf-8", errors="ignore")
            for m in MODEL_REF_RE.finditer(text):
                refs.append((py.relative_to(REPO_ROOT).as_posix(), m.group(1)))
    return refs


def test_every_referenced_model_name_exists_on_server():
    bad = [(rel, name) for rel, name in _all_model_refs() if name not in KNOWN_ROLES]
    assert bad == [], f"以下代码引用了服务端不存在的 adapter（将被静默 fallback 到 mas-architect）: {bad}"
