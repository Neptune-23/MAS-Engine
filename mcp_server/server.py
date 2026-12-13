"""MAS-Engine 服务入口。

本文件只做四件事：
1. 装配 FastMCP 实例并注册核心工具原语；
2. 解析命令行参数；
3. 把 standalone 任务交给 ``runtime.standalone``；
4. 按需启动 HTTP/SSE 或 stdio 通道。

编排逻辑、状态迁移与事件流都在 ``runtime/`` 包内，
本文件不再承载任何业务流程。
"""

import sys
from pathlib import Path

# ============================================================
# 确保当前目录 (mcp_server) 和项目根目录均在 sys.path 中
# 使得独立脚本运行与 mas-engine 控制台命令均能正确解析同级模块
# ============================================================
_CURRENT_DIR = Path(__file__).resolve().parent
if str(_CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CURRENT_DIR))
_ROOT_DIR = _CURRENT_DIR.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from dotenv import load_dotenv  # noqa: E402
from fastmcp import FastMCP  # noqa: E402

from config.settings import DB_CONFIG  # noqa: E402
from runtime.store import EventStore  # noqa: E402
from runtime.toolset import (  # noqa: E402
    analyze_project_structure as _analyze_project_structure,
)
from runtime.toolset import (  # noqa: E402
    edit_file as _edit_file,
)
from runtime.toolset import (  # noqa: E402
    execute_shell_command as _execute_shell_command,
)
from runtime.toolset import (  # noqa: E402
    get_code_slice as _get_code_slice,
)
from runtime.toolset import (  # noqa: E402
    infer_build_steps as _infer_build_steps,
)
from runtime.toolset import (  # noqa: E402
    read_shared_file as _read_shared_file,
)
from runtime.toolset import (  # noqa: E402
    write_shared_file as _write_shared_file,
)
from utils.logger import setup_logger  # noqa: E402

# ===== 日志与基础路径 =====
BASE_DIR = Path(__file__).parent.parent
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
logger = setup_logger()

# ===== MCP 实例与 7 阶状态机 =====
mcp = FastMCP("Company Dev Toolkit")

# 状态机与事件流都在首次使用时才连库，避免导入即阻塞
from state_machine import TaskStateMachine  # noqa: E402

state_machine = TaskStateMachine(DB_CONFIG)
event_store = EventStore(DB_CONFIG)

# ===== 加载 .env =====
env_path = Path(__file__).parent.parent / ".env"
if env_path.exists():
    load_dotenv(env_path)
    sys.stderr.write(f"[Config] 已加载 .env 文件: {env_path}\n")
else:
    sys.stderr.write("[Config] 警告: .env 文件不存在，将使用系统环境变量\n")


# ============================================================
# 核心 MCP 工具原语注册（只保留真正执行的 5 大金刚）
# ============================================================


@mcp.tool()
def analyze_project_structure(project_path: str) -> str:
    """分析项目结构与特征指纹"""
    return _analyze_project_structure(project_path)


@mcp.tool()
def infer_build_steps(fingerprint_json: str) -> str:
    """根据指纹推理构建与测试指令"""
    return _infer_build_steps(fingerprint_json)


@mcp.tool()
def execute_shell_command(command: str, cwd: str = None) -> str:
    """执行底层 Shell 命令并返回结果（物理构建与测试执行器）"""
    return _execute_shell_command(command, cwd)


@mcp.tool()
def get_code_slice(
    file_path: str, target_line: int = None, context_window: int = 15, symbol_name: str = None
) -> str:
    """根据行号精准切片代码，提取局部函数与依赖上下文（Token 降噪 90%+）"""
    return _get_code_slice(file_path, target_line, context_window, symbol_name)


@mcp.tool()
def edit_file(file_path: str, old_string: str, new_string: str) -> str:
    """在文件中精准查找并替换代码内容"""
    return _edit_file(file_path, old_string, new_string)


# ===== 共享工作区文件读写（保持原有导入路径可用）=====
def read_shared_file(project_path, filename):
    """从工作区读取约定文件"""
    return _read_shared_file(project_path, filename)


def write_shared_file(project_path, filename, data):
    """写入共享工作区文件"""
    return _write_shared_file(project_path, filename, data)


# ============================================================
# 启动入口
# ============================================================
def build_arg_parser():
    """独立出来的参数定义，便于测试与 --help 复用。"""
    import argparse

    parser = argparse.ArgumentParser(description="MAS-Engine MCP Server")
    parser.add_argument("--http", action="store_true", help="启动 HTTP 模式（SSE）")
    parser.add_argument("--standalone", action="store_true", help="独立运行模式（不依赖 Cline）")
    parser.add_argument(
        "--project", type=str, default=None, help="独立模式下指定项目路径，自动完成分析、推理、构建"
    )
    parser.add_argument("--create", type=str, default=None, help="从 0 到 1 创建新项目的目标目录")
    parser.add_argument(
        "--lang", type=str, default=None, help="显式指定语言适配器 (如 python, php)，留空则自动探测"
    )
    parser.add_argument(
        "--ui", action="store_true", help="启动 DSH 风格的本地可视化 Web 控制台 (自动打开浏览器)"
    )
    parser.add_argument("--task", type=str, default="", help="独立模式下要执行的任务描述")
    return parser


def main():
    parser = build_arg_parser()
    args = parser.parse_args()

    # 如果指定了 --ui，直接拉起 Web 可视化控制台
    if args.ui:
        from web_server import launch_web_ui

        launch_web_ui()
        sys.exit(0)

    # 只要使用了 --project 或 --create，自动开启 standalone 独立模式
    if args.project or args.create:
        args.standalone = True

    # ===== 强制 stdout 重定向（仅纯 MCP 协议 stdio 模式） =====
    if not args.standalone and not args.http:
        sys.stderr.write("[MCP] stdout redirected to stderr for MCP protocol\n")

    # ===== 独立运行模式 =====
    if args.standalone:
        from runtime.standalone import run_standalone

        sys.exit(
            run_standalone(
                args,
                state_machine=state_machine,
                event_store=event_store,
            )
        )

    # ===== MCP 模式 =====
    if args.http:
        import uvicorn

        if hasattr(mcp, "http_app"):
            app = mcp.http_app(transport="sse")
        elif hasattr(mcp, "sse_app"):
            app = mcp.sse_app()
        else:
            raise RuntimeError("当前 FastMCP 版本不支持 SSE 模式构建")

        sys.stderr.write("🚀 正在启动 FastMCP HTTP (SSE) 服务: 127.0.0.1:8001\n")
        uvicorn.run(app, host="127.0.0.1", port=8001)
    else:
        sys.stderr.write("🔌 正在启动 FastMCP stdio 服务通道...\n")
        mcp.run()


if __name__ == "__main__":
    main()
