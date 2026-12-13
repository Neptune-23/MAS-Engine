"""token 预算层：全系统唯一的预算口径 + fail-closed 的修复 prompt 构造。

设计原则（对应 MAS-Engine 优化方向 B 的审查结论）：
1. **单一预算源**：ContextBudget 由 max_context_tokens 与 reserve_output_tokens
   两个数导出 prompt_limit，provider 与 prompt 构造器共用，杜绝"字节账 / 字符账 /
   预算账"三套口径互相矛盾。
2. **保守估算**：CJK 每字符 1 token、ASCII 每 3 字符 1 token（向上取整）。
   估算只允许高估——高估的后果是提前拒发（安全），低估的后果是击穿 KV 显存余量（OOM）。
3. **fail-closed**：超限抛 BudgetExceededError，绝不静默截断后继续发送。
"""

from __future__ import annotations

from dataclasses import dataclass


class BudgetExceededError(RuntimeError):
    """prompt 超出预算。调用方必须拒发并走降级路径，禁止截半发送。

    继承 RuntimeError：与 TruncatedError 一样，能被 server.py 主循环既有的
    except RuntimeError 兜底捕获，接入新异常不需要改编排代码。
    """


@dataclass(frozen=True)
class ContextBudget:
    """上下文预算。prompt_limit 是全系统唯一允许出现的"prompt 上限"数字。"""

    max_context_tokens: int = 2048
    reserve_output_tokens: int = 768

    def __post_init__(self) -> None:
        if self.max_context_tokens <= 0:
            raise ValueError(f"max_context_tokens 必须为正: {self.max_context_tokens}")
        if self.reserve_output_tokens >= self.max_context_tokens:
            raise ValueError(
                f"reserve_output_tokens({self.reserve_output_tokens}) "
                f"不能 >= max_context_tokens({self.max_context_tokens})，否则无 prompt 余量"
            )

    @property
    def prompt_limit(self) -> int:
        return self.max_context_tokens - self.reserve_output_tokens

    def reserve(self, prompt_tokens: int) -> None:
        """发送前的最后一道闸：超预算直接抛，调用方必须处理。"""
        if prompt_tokens > self.prompt_limit:
            raise BudgetExceededError(
                f"prompt {prompt_tokens} token 超出预算 {self.prompt_limit}"
                f"（上下文 {self.max_context_tokens}，输出预留 {self.reserve_output_tokens}）。"
                f"请压缩输入，禁止静默截断后发送。"
            )


def estimate_tokens(text: str) -> int:
    """保守 token 估算：CJK 记 1 token/字符，其余记 1 token/3 字符，向上取整。"""
    cjk = sum(1 for ch in text if _is_cjk(ch))
    ascii_chars = len(text) - cjk
    return cjk + -(-ascii_chars // 3)  # 向上取整


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF  # CJK 统一表意文字
        or 0x3400 <= code <= 0x4DBF  # 扩展 A
        or 0x3000 <= code <= 0x303F  # CJK 标点
        or 0xFF00 <= code <= 0xFFEF  # 全角字符
    )


def clamp_trace(trace: str, max_lines: int = 12) -> str:
    """报错堆栈只留首行（错误类型，信息量最大）+ 尾部 N 行（真实调用点）。
    ThinkPHP/PHP 报错常带几十帧 vendor 栈，全量塞入必爆预算。"""
    if not trace:
        return ""
    lines = trace.splitlines()
    if len(lines) <= max_lines:
        return trace
    head = lines[0]
    tail = lines[-max_lines:]
    return head + "\n...(truncated)...\n" + "\n".join(tail)


def clamp_file(content: str, hint_line: int | None = None, context_lines: int = 3) -> str:
    """只保留报错行附近 ±context_lines 的文件切片，不传全文。"""
    lines = content.splitlines()
    if hint_line is not None:
        start = max(0, hint_line - context_lines - 1)
        end = min(len(lines), hint_line + context_lines)
    else:
        start, end = 0, min(len(lines), context_lines * 2 + 1)
    if start == 0 and end >= len(lines):
        return content
    chunk = "\n".join(lines[start:end])
    prefix = f"... ({start} lines omitted)\n" if start else ""
    suffix = f"\n... ({len(lines) - end} lines omitted)" if end < len(lines) else ""
    return prefix + chunk + suffix


def build_fix_prompt(
    file_path: str,
    file_content: str,
    trace: str,
    line: int | None,
    budget: ContextBudget,
    language: str = "php",
    max_trace_lines: int = 12,
    context_lines: int = 3,
) -> str:
    """唯一允许构造修复 prompt 的地方。

    任何人想"多传一点上下文"，必须先改本函数的上限参数并重新测显存峰值，
    不许在业务代码里临时拼接长字符串。
    预算检查针对**完整** prompt（文件切片 + trace + wrapper 全部计入），
    超限抛 BudgetExceededError——fail-closed，绝不返回截半的 prompt。
    """
    content = clamp_file(file_content, hint_line=line, context_lines=context_lines)
    clamped_trace = clamp_trace(trace, max_lines=max_trace_lines)
    prompt = (
        f"修复以下 {language} 文件的错误。\n"
        f"文件: {file_path}\n```{language}\n{content}\n```\n"
        f"报错:\n{clamped_trace}\n"
        f"要求：输出修复后的完整文件内容，不要省略，不要解释。"
    )
    # 完整 prompt（含 wrapper 与 trace）统一过保守口径的预算闸
    budget.reserve(estimate_tokens(prompt))
    return prompt
