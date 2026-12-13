"""工具集：MCP 注册与编排循环共用同一份定义。

抽出来的目的：让 ``runtime.standalone`` 不必回头 import ``mcp_server.server``，
避免循环依赖，同时保证 MCP 暴露的工具与编排实际调用的工具永远一致。
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable

from tools.analysis_tools import (
    analyze_project_structure_impl,
    get_code_slice_impl,
    infer_build_steps_impl,
)
from tools.edit_tools import edit_file as edit_file_impl
from tools.exec_tools import execute_shell_command_impl

# ---------------------------------------------------------------------------
# 五个核心原语
# ---------------------------------------------------------------------------


def analyze_project_structure(project_path: str) -> str:
    """分析项目结构与特征指纹"""
    return analyze_project_structure_impl(project_path)


def infer_build_steps(fingerprint_json: str) -> str:
    """根据指纹推理构建与测试指令"""
    return infer_build_steps_impl(fingerprint_json)


def execute_shell_command(command: str, cwd: str = None) -> str:
    """执行底层 Shell 命令并返回结果（物理构建与测试执行器）"""
    return execute_shell_command_impl(command, cwd)


def get_code_slice(
    file_path: str, target_line: int = None, context_window: int = 15, symbol_name: str = None
) -> str:
    """根据行号精准切片代码，提取局部函数与依赖上下文（Token 降噪 90%+）"""
    return get_code_slice_impl(file_path, target_line, context_window, symbol_name)


def edit_file(file_path: str, old_string: str, new_string: str) -> str:
    """在文件中精准查找并替换代码内容"""
    return edit_file_impl(file_path, old_string, new_string)


# ---------------------------------------------------------------------------
# 共享工作区文件读写
# ---------------------------------------------------------------------------


def read_shared_file(project_path: str, filename: str) -> Any:
    """从工作区读取约定文件"""
    path = os.path.join(project_path, filename)
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.loads(f.read())


def write_shared_file(project_path: str, filename: str, data: Any) -> None:
    """写入共享工作区文件"""
    path = os.path.join(project_path, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ---------------------------------------------------------------------------
# 元数据
# ---------------------------------------------------------------------------

TOOL_FUNCS: dict[str, Callable[..., str]] = {
    "analyze_project_structure": analyze_project_structure,
    "infer_build_steps": infer_build_steps,
    "execute_shell_command": execute_shell_command,
    "get_code_slice": get_code_slice,
    "edit_file": edit_file,
}

# 传递给大模型的极简工具清单（降低 prompt 开销）
TOOL_SPECS: list[dict[str, str]] = [
    {"name": "analyze_project_structure", "description": "分析项目结构指纹与源文件列表"},
    {"name": "infer_build_steps", "description": "根据项目结构推理构建和测试指令"},
    {"name": "execute_shell_command", "description": "执行物理命令 (如构建、测试、编译等)"},
    {"name": "get_code_slice", "description": "提取局部目标函数块及依赖，降低 Token 消耗"},
    {"name": "edit_file", "description": "在目标文件中查找并替换修复代码"},
]

# 核心参数白名单过滤器
TOOL_PARAMS: dict[str, list[str]] = {
    "analyze_project_structure": ["project_path"],
    "infer_build_steps": ["fingerprint_json"],
    "execute_shell_command": ["command", "cwd", "workdir"],
    "get_code_slice": ["file_path", "target_line", "context_window", "symbol_name"],
    "edit_file": ["file_path", "old_string", "new_string"],
}


def build_tool_map() -> dict[str, Callable[..., str]]:
    return dict(TOOL_FUNCS)
