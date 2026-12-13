import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from adapters.base import BaseLanguageAdapter


class PythonAdapter(BaseLanguageAdapter):

    def validate_syntax(
            self, file_path_or_code: str, code_content: str = None
        ) -> tuple[bool, str]:
        """校验 Python 代码语法，并防御裸字典 AST（未解包 JSON）"""
        if code_content is None:
            code = file_path_or_code
        else:
            code = code_content

        if not code or not code.strip():
            return False, "代码内容为空"

        try:
            tree = ast.parse(code)
            # 核心守卫：如果 AST 仅包含单个字典表达式，判定为泄漏的 JSON 报文，拒绝放行
            if (
                len(tree.body) == 1
                and isinstance(tree.body[0], ast.Expr)
                and isinstance(tree.body[0].value, ast.Dict)
            ):
                return (
                False,
                "语法校验拦截：检测到内容为纯字典字面量，疑似未解包的 JSON 信封",
            )

            return True, "Python 语法校验通过"
        except SyntaxError as e:
            return False, f"Python 语法错误: {e}"


    """Python 语言插拔式适配器"""

    @property
    def name(self) -> str:
        return "python"

    @property
    def default_entry_file(self) -> str:
        return "main.py"

    @property
    def source_patterns(self) -> List[str]:
        return ["**/*.py"]

    @property
    def exclude_dirs(self) -> Set[str]:
        return {"venv", ".venv", "__pycache__", ".pytest_cache", ".git", "build", "dist"}

    def match_project(self, project_path: Path) -> bool:
        if not project_path.exists():
            return False
        markers = ["requirements.txt", "pyproject.toml", "setup.py", "Pipfile"]
        if any((project_path / m).exists() for m in markers):
            return True
        # 探测是否存在 .py 文件
        return any(project_path.glob("*.py"))

    def classify_files(self, file_paths: List[str]) -> Tuple[List[str], List[str]]:
        test_files = []
        source_files = []
        for f in file_paths:
            basename = os.path.basename(f)
            if basename.startswith("test_") or basename.endswith("_test.py"):
                test_files.append(f)
            else:
                source_files.append(f)
        return source_files, test_files

    def get_test_command(self, project_path: Path) -> str:
        # 用当前解释器，避免 shell PATH 里没有 pytest 导致「测试不可用」被误判为代码失败
        return f'"{sys.executable}" -m pytest -v --tb=short'

    def get_code_slice(self, file_path: Path, target_line: int, window: int = 15) -> Dict[str, Any]:
        if not file_path.exists():
            return {"error": f"文件不存在: {file_path}"}

        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()

        total_lines = len(lines)
        imports = []
        content = "".join(lines)
        enclosing_symbol = None
        start_line = 1
        end_line = total_lines

        try:
            tree = ast.parse(content)
            for node in tree.body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    seg = ast.get_source_segment(content, node)
                    if seg:
                        imports.append(seg)

            if target_line is not None:
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        if hasattr(node, "lineno") and hasattr(node, "end_lineno"):
                            if node.lineno <= target_line <= node.end_lineno:
                                start_line = max(1, node.lineno)
                                end_line = min(total_lines, node.end_lineno)
                                enclosing_symbol = f"function/class {node.name}"
        except SyntaxError:
            pass

        if enclosing_symbol is None and target_line is not None:
            start_line = max(1, target_line - window)
            end_line = min(total_lines, target_line + window)
            enclosing_symbol = f"window_lines_{start_line}_{end_line}"

        sliced_raw = lines[start_line - 1 : end_line]
        sliced_code = []
        for idx, line_text in enumerate(sliced_raw, start=start_line):
            marker = "👉 " if idx == target_line else "   "
            sliced_code.append(f"{marker}{idx:4d} | {line_text.rstrip()}")

        token_saving = max(0, round((1 - len(sliced_raw) / max(1, total_lines)) * 100, 1))
        return {
            "total_lines": total_lines,
            "slice_range": [start_line, end_line],
            "enclosing_symbol": enclosing_symbol,
            "imports": imports,
            "sliced_code": "\n".join(sliced_code),
            "token_saving_percent": f"{token_saving}%",
        }

    def clean_format_code(self, raw_resp: str) -> str:
      """清洗大模型输出，解开 JSON 信封、Markdown 代码块并修复关键词粘连"""
      if not raw_resp or not isinstance(raw_resp, str):
        return ""

      text = raw_resp.strip()

      # 辅助函数：如果是 JSON 字典，提取其中的代码字段
      def _extract_from_json(s: str) -> str:
        s_clean = s.strip().strip("`").strip()
        if s_clean.startswith("{") and s_clean.endswith("}"):
          try:
            data = json.loads(s_clean)
            if isinstance(data, dict):
              for k in [
                  "fixed_content",
                  "code",
                  "content",
                  "source",
                  "fixed_code",
              ]:
                if k in data and isinstance(data[k], str):
                  return data[k].strip()
          except Exception:
            pass
        return s

      # 1. 尝试直接从整体 JSON 解析
      text = _extract_from_json(text)

      # 2. 提取 Markdown 代码块
      code_block_match = re.search(
          r"```(?:[a-zA-Z0-9_\+\-]+)?\n([\s\S]*?)```", text
      )
      if code_block_match:
        text = code_block_match.group(1).strip()

      # 3. 如果代码块内部依然包含 JSON，再次尝试提取
      text = _extract_from_json(text)

      # 4. 提取后如果内部还有嵌套代码块，再剥离一次
      inner_match = re.search(r"```(?:[a-zA-Z0-9_\+\-]+)?\n([\s\S]*?)```", text)
      if inner_match:
        text = inner_match.group(1).strip()

      # 5. 关键词粘连修复 (恢复原有的 defcalculate -> def calculate)
      text = re.sub(r"\bdef([a-zA-Z_])", r"def \1", text)
      text = re.sub(r"\breturn([a-zA-Z0-9_])", r"return \1", text)
      text = re.sub(r"\bimport([a-zA-Z_])", r"import \1", text)
      text = re.sub(r"\bfrom([a-zA-Z_])", r"from \1", text)

      return text
