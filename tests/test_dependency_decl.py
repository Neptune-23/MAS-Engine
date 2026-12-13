"""依赖声明防护：代码里 import 的第三方包必须在 pyproject.toml 声明。

背景：DeepSeekProvider / OpenAIProvider 裸 import openai（llm_provider.py），
但 openai 从未写进 [project].dependencies——wheel 装完后走云端 fallback 直接崩。
本测试扫描生产代码的顶层 import，与声明的依赖对账，防回归。
"""

import ast
import sys
from pathlib import Path

import tomllib

REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = [
    "mcp_server",
    "kernel",
    "tools",
    "utils",
    "scripts",
    "adapters",
    "config",
    "runtime",
    "evaluator",
]

# 标准库/本仓库顶层包/可选加速依赖不需要在 pyproject 声明
LOCAL_PACKAGES = {
    "mcp_server",
    "kernel",
    "tools",
    "utils",
    "config",
    "adapters",
    "scripts",
    "runtime",
    "evaluator",
}
STDLIB_EXEMPT = {"__future__"}

# server.py 等用 sys.path hack 做的同级裸导入（repo 内部模块，非第三方）
LOCAL_BARE_IMPORTS = {"llm_provider", "memory", "state_machine", "web_server", "server"}


def _local_module_stems() -> set:
    """仓库内任何 .py 的文件名就是合法裸导入名。

    比手工白名单可靠：scripts/probes/ 下的探针互相 import 时不会误判为第三方包。
    """
    stems = set()
    for d in SCAN_DIRS:
        base = REPO_ROOT / d
        if not base.exists():
            continue
        for py in base.rglob("*.py"):
            if any(part in SKIP_DIR_NAMES for part in py.parts):
                continue
            stems.add(py.stem)
    return stems

# 扫描时跳过的目录名（mcp_server/venv 是误嵌套的本地虚拟环境，git 未跟踪）
SKIP_DIR_NAMES = {"venv", ".venv", "__pycache__", "node_modules", "build", "dist"}

# import 名 -> 发行包名的映射（不一致的第三方包）
DIST_NAME_OVERRIDES = {
    "yaml": "pyyaml",
    "bs4": "beautifulsoup4",
    "PIL": "pillow",
    "dotenv": "python-dotenv",
    "pymysql": "pymysql",
    "multipart": "python-multipart",
}


def _declared_dependencies() -> set:
    pyproject = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    deps = set()
    for spec in data["project"]["dependencies"]:
        # 剥离版本约束: "httpx>=0.27.0" -> "httpx"
        name = spec.split(">")[0].split("<")[0].split("=")[0].split("!")[0].split("[")[0].strip()
        deps.add(name.lower())
    return deps


def _third_party_imports() -> dict:
    """返回 {import顶层名: 出现的文件示例}，跳过标准库。"""
    found = {}
    stdlib_names = sys.stdlib_module_names
    local_stems = _local_module_stems()
    for d in SCAN_DIRS:
        for py in (REPO_ROOT / d).rglob("*.py"):
            if any(part in SKIP_DIR_NAMES for part in py.parts):
                continue
            try:
                tree = ast.parse(py.read_text(encoding="utf-8", errors="ignore"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        found.setdefault(alias.name.split(".")[0], py)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    found.setdefault(node.module.split(".")[0], py)
    return {
        name: path
        for name, path in found.items()
        if name not in stdlib_names
        and name not in LOCAL_PACKAGES
        and name not in LOCAL_BARE_IMPORTS
        and name not in local_stems
        and name not in STDLIB_EXEMPT
    }


def test_all_third_party_imports_are_declared():
    declared = _declared_dependencies()
    missing = []
    for import_name, example_path in sorted(_third_party_imports().items()):
        dist = DIST_NAME_OVERRIDES.get(import_name, import_name).lower()
        if dist not in declared:
            missing.append(f"{import_name} (被 {example_path.name} 使用, 发行名 {dist})")
    assert missing == [], f"以下第三方 import 未在 pyproject.toml 声明: {missing}"
