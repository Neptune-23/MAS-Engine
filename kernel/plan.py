"""函数级规划：把「一个文件」拆成「若干带签名与验收的函数」，交给 FunctionFiller 逐个填。

为什么不用 JSON：6.7B 输出嵌套 JSON 的括号平衡失败率高，一处语法错整份规划全废。
这里用行式声明，一行一条，单行出错只丢那一行，其余照常可用。

格式（字段以 `::` 分隔，关键字大小写不敏感）：

    FILE src/queue.py :: 任务队列的存储与查询
    IMPORT src/queue.py :: import json
    FUNC src/queue.py :: next_id :: def next_id(tasks: list[dict]) -> int: :: 空列表返回1，否则最大id+1
    TEST src/queue.py :: next_id :: next_id([]) == 1
    END

提示词里给的是上面这种严格格式，但 2026-12-13 实测 6.7B 实际会写成：

    FILE src/textstat.py          ← 没有 :: 职责
    IMPORT re                     ← 没有路径，只有模块名
    FUNC src/textstat.py :: count_words(text: str) -> int :: 统计词数   ← 省掉独立的名字字段
    TEST src/textstat.py :: count_words("a b") == 2                     ← 同理

解析器必须吸收这些写法，而不是要求模型学我们的格式。原则：
- 路径可以缺，缺了就用当前模块；
- 函数名可以缺，缺了就从签名里解析；
- 断言可以缺名字，缺了就用表达式里出现的函数名反查。
- 实在认不出的行只记 warning，绝不抛异常。
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

SEP = "::"
KEYWORDS = ("FILE", "IMPORT", "FUNC", "BOUNDARY", "TEST", "END")

PLAN_SYSTEM = (
    "你是一个精通 PYTHON 的架构师。只输出行式声明，禁止 JSON、禁止字典字面量、"
    "禁止 markdown、禁止解释。每行以大写关键字开头，字段之间用 :: 分隔。"
    "第一行必须是 FILE 行。"
)

PLAN_RULES = """输出格式（每行一条，字段用 :: 分隔）：

FILE <路径> :: <一句话职责>
IMPORT <路径> :: <一条 import 语句>
FUNC <路径> :: <函数名> :: <完整函数签名，含参数与返回标注> :: <一句话语义>
TEST <路径> :: <函数名> :: <断言表达式，不带 assert>
END

硬性要求：
- 每个函数一行 FUNC，签名必须自成合法 Python（以 def 开头，以冒号结尾）
- 每个函数至少一行 TEST，用具体输入值，例如 next_id([]) == 1
- 函数总数不超过 6 个，不要规划 main、__init__、命令行解析、日志
- IMPORT 要覆盖实现需要的标准库，每个 import 单独一行
- 不要输出 END 之外的任何文字"""


BOUNDARY_SYSTEM = (
    "你是一个严谨的 Python 工程师。只输出 BOUNDARY 行，不要解释，不要代码，不要 JSON。"
)

BOUNDARY_RULES = """任务：给下面每个函数定死边界契约——空输入、空列表、0、缺省参数时返回什么。

只输出这种格式，每行一条：
BOUNDARY <路径> :: <函数名> :: <输入字面量> => <期望返回值>

要求：
- 每个函数至少 1 条，必须是具体的字面量，例如 "" => 0、[] => 1、0 => False
- 输入是函数实参的写法，多个参数用逗号分隔，例如 "a", 1
- 不要写解释、不要写代码、不要写 TEST 行"""


@dataclass
class PlannedFunction:
    name: str
    signature: str
    doc: str = ""
    constraints: list[str] = field(default_factory=list)
    boundaries: list[tuple[str, str]] = field(default_factory=list)
    asserts: list[str] = field(default_factory=list)

    def _as_call(self, raw: str) -> str:
        text = raw.strip()
        return text if f"{self.name}(" in text else f"{self.name}({text})"

    def boundary_asserts(self) -> list[str]:
        return [f"{self._as_call(i)} == {e}" for i, e in self.boundaries]

    def all_asserts(self) -> list[str]:
        """边界契约排在前面：先验契约，再验普通用例。"""
        return self.boundary_asserts() + list(self.asserts)

    def boundary_constraints(self) -> str:
        if not self.boundaries:
            return ""
        lines = ["边界契约（实现必须满足，测试用同一份断言检查）："]
        lines.extend(f"- {self._as_call(i)} 必须返回 {e}" for i, e in self.boundaries)
        return "\n".join(lines)

    def test_block(self) -> str:
        lines = []
        for a in self.all_asserts():
            expr = a.strip()
            if not expr:
                continue
            lines.append(expr if expr.startswith("assert") else f"assert {expr}")
        return "\n".join(lines)


@dataclass
class PlannedModule:
    path: str
    summary: str = ""
    imports: list[str] = field(default_factory=list)
    functions: list[PlannedFunction] = field(default_factory=list)

    def header(self) -> str:
        seen, out = set(), []
        for raw in self.imports:
            line = raw.strip()
            if line and line not in seen:
                seen.add(line)
                out.append(line)
        return "\n".join(out)

    def function(self, name: str) -> PlannedFunction | None:
        for fn in self.functions:
            if fn.name == name:
                return fn
        return None


@dataclass
class PlanParse:
    modules: list[PlannedModule] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def module(self, path: str) -> PlannedModule | None:
        norm = _norm_path(path)
        for mod in self.modules:
            if _norm_path(mod.path) == norm:
                return mod
        return None


def _norm_path(p: str) -> str:
    return (p or "").strip().replace("\\", "/").lstrip("./")


def _split(line: str) -> list[str]:
    return [seg.strip() for seg in line.split(SEP)]


def _clean(text: str) -> list[str]:
    out = []
    for raw in (text or "").splitlines():
        line = raw.strip().strip("`").strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if line.lower() in ("python", "py", "python3", "text", "json"):
            continue
        out.append(line)
    return out


def _normalize(line: str) -> str:
    """把 `FILE src/a.py` 这类无分隔符写法补成 `FILE :: src/a.py`。"""
    if SEP in line:
        return line
    if line.upper() == "END":
        return "END ::"
    parts = line.split(None, 1)
    if len(parts) == 2 and parts[0].upper() in KEYWORDS:
        return f"{parts[0].upper()} {SEP} {parts[1]}"
    return line


def _name_from_signature(sig: str) -> str:
    text = _trim_signature(sig.strip())
    if not text.endswith(":"):
        text += ":"
    try:
        tree = ast.parse(text + "\n    pass\n")
    except SyntaxError:
        return ""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return node.name
    return ""


def _is_method(sig: str) -> bool:
    """类方法（self/cls 作第一参数）不走单函数填充：缩进和实例状态都不是它的活。"""
    m = re.match(r"(?:async\s+)?def\s+\w+\((.*?)\)", sig)
    if not m:
        return False
    first = m.group(1).split(",")[0].strip()
    return first.split(":")[0].strip() in ("self", "cls")


def _valid_signature(sig: str) -> bool:
    text = sig if sig.endswith(":") else sig + ":"
    try:
        tree = ast.parse(text + "\n    pass\n")
    except SyntaxError:
        return False
    return any(
        isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in tree.body
    )


def _trim_signature(text: str) -> str:
    """截到参数括号之后的第一个顶层冒号。

    `def f(x: int) -> int: ...` 里的 `...` 是模型补的省略号，
    直接 find(":") 会错误命中 `x: int` 的冒号，所以按括号深度扫。
    """
    depth = 0
    quote = ""
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"":
            quote = ch
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            return text[: i + 1]
    return text if text.endswith(":") else text + ":"


BUILTIN_TYPES = {
    "str", "int", "float", "bool", "list", "dict", "set", "tuple", "bytes",
    "object", "None", "Any", "Optional", "List", "Dict", "Set", "Tuple",
}


def _normalize_params(params: str) -> str:
    """把「类型:参数名」翻成「参数名: 类型」。

    6.7B 会写 `str:filepath`（Go 风格），但 `text: str` 是正常的 Python 注解，
    区分靠「冒号前是不是内置类型名」，不能一刀切交换。
    """
    out = []
    for part in params.split(","):
        seg = part.strip()
        m = re.fullmatch(r"([\w\[\]., ]+?)\s*:\s*([A-Za-z_]\w*)", seg)
        if m and m.group(1).strip() in BUILTIN_TYPES and m.group(2) not in BUILTIN_TYPES:
            out.append(f"{m.group(2)}: {m.group(1).strip()}")
        else:
            out.append(seg)
    return ", ".join(out)


def _repair_signature_fragment(text: str, name: str) -> str:
    """把模型给的「参数片段」拼成合法签名。

    实测形态：`'text: str'`、`'text: str' : int`、`str:filepath -> int`。
    引号是噪音，箭头或第二个冒号后面是返回类型。
    """
    cleaned = (text or "").strip().replace("'", "").replace('"', "").strip()
    if not cleaned:
        return f"def {name}():"
    ret = ""
    if "=>" in cleaned:
        left, right = cleaned.split("=>", 1)
        cleaned = left.strip()
        raw_ret = right.strip()
        # `int:line_count` 这种「类型:名字」的返回写法，只取类型
        m = re.fullmatch(r"([\w\[\], .|]+?)\s*:\s*([A-Za-z_]\w*)", raw_ret)
        ret = m.group(1).strip() if m and m.group(1).strip() in BUILTIN_TYPES else raw_ret
    elif "->" in cleaned:
        left, right = cleaned.split("->", 1)
        cleaned, ret = left.strip(), right.strip()
    elif cleaned.count(":") >= 2:
        left, right = cleaned.rsplit(":", 1)
        if ":" not in right and re.fullmatch(r"[\w\[\], .|]+", right.strip()):
            cleaned, ret = left.strip(), right.strip()
    params = _normalize_params(cleaned)
    return f"def {name}({params}) -> {ret}:" if ret else f"def {name}({params}):"


def _ensure_signature(sig: str, name: str) -> str:
    text = sig.strip()
    if text.startswith(("def ", "async def ")):
        return _trim_signature(text)
    if text.startswith("("):
        # 模型把「参数+返回」单独写成一段：`(text: str) -> int`
        candidate = _trim_signature(f"def {name}{text}")
        return candidate if _valid_signature(candidate) else f"def {name}():"
    if "(" in text:
        candidate = _trim_signature(f"def {text}")
        return candidate if _valid_signature(candidate) else f"def {name}():"
    return _repair_signature_fragment(text, name)


def _ensure_import(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    if text.startswith(("import ", "from ")):
        return text
    # "IMPORT re :: 正则表达式库" 这一段里第一格才是模块名，中文注释必须丢掉
    if re.fullmatch(r"[A-Za-z_][\w.]*", text):
        return f"import {text}"
    return ""


_PATH_NAME_RE = re.compile(r"^([\w./\\-]*)\.([A-Za-z_]\w*)\((.*)\)$")


def _looks_like_path_token(token: str) -> bool:
    return "/" in token or "\\" in token or token.endswith(".py")


def _parse_func(rest: list[str]) -> tuple[str, str, str]:
    """从 FUNC 的字段里认出 (名字, 签名, 语义)。

    6.7B 不保证字段各就各位，实测出现过四种写法：
        path :: name :: def name(...) -> T: :: 语义         ← 标准
        path.name(params) :: def name(...) -> T: :: 语义    ← 名字签名被塞进第一格
        path :: name :: 'param: type' :: 语义               ← 只给参数片段
        path :: name :: (param: type) -> T :: 语义          ← 参数和返回单独一段
    所以这里按内容特征识别，不按位置切。
    """
    fields = list(rest[1:])

    # 第一格裹着 name(params) 的情况：拆出名字，把参数还原成签名
    if fields and "(" in fields[0] and not fields[0].startswith("def "):
        head = fields[0]
        m = _PATH_NAME_RE.match(head)
        if m and _looks_like_path_token(m.group(1)):
            fields[0] = f"def {m.group(2)}({m.group(3)}):"
        elif not _looks_like_path_token(head.split("(")[0]):
            fields[0] = f"def {head}"

    sig = next(
        (f for f in fields if f.strip().startswith(("def ", "async def "))), ""
    )
    if not sig:
        sig = next((f for f in fields if "(" in f), "")

    name = _name_from_signature(sig) if sig.startswith(("def ", "async def ")) else ""
    if not name:
        name = next((f for f in fields if re.fullmatch(r"[A-Za-z_]\w*", f)), "")
    if not name and "(" in sig:
        name = sig[: sig.index("(")].replace("def ", "").split(".")[-1].strip()

    if not sig and name:
        # 只剩「名字 + 参数片段」两格，把签名拼回去
        params = ""
        for f in fields:
            if ":" in f and "(" not in f and not re.search(r"[\u4e00-\u9fff]", f):
                params = f
                break
        sig = _repair_signature_fragment(params, name)
    elif sig and name and not sig.startswith(("def ", "async def ")):
        sig = _ensure_signature(sig, name)

    doc = ""
    for f in fields:
        if f == sig or f == name:
            continue
        if "(" in f or f.startswith(("def ", "async def ")):
            continue
        if f.startswith(("import ", "from ")):
            continue
        doc = f.strip()
        break
    return name.strip(), sig.strip(), doc


def _parse_boundary(rest: list[str], module: PlannedModule | None) -> tuple[str, str, str]:
    """BOUNDARY 行：`path :: name :: <输入> => <期望>` 或省略路径的 `name :: <输入> => <期望>`。

    返回 (函数名, 输入字面量, 期望字面量)；认不出就给空。
    模型实测经常省略路径，所以按整行找函数名，不看位置。
    """
    if module is None:
        return "", "", ""
    cells = [c.strip() for c in rest]
    name = next((c for c in cells if module.function(c)), "")
    expr = next((c for c in cells if "=>" in c or "==" in c), "")
    if not name or not expr:
        return "", "", ""
    sep = "=>" if "=>" in expr else "=="
    left, right = expr.split(sep, 1)
    return name, left.strip(), right.strip()


def _parse_test(rest: list[str], module: PlannedModule | None) -> tuple[str, str]:
    """从 TEST 的字段里认出 (目标函数名, 断言表达式)。

    归属优先看「哪一格恰好是已知函数名」，其次靠表达式里的调用反查。
    断言里没有目标函数调用的（例如写成 def test_xxx() 或 len(x)==3）
    一律判为无效：拿它当验收只会反复失败，白烧重采预算。
    """
    if module is None:
        return "", ""
    body = rest[1:]
    name = next((f.strip() for f in body if module.function(f.strip())), "")
    expr = ""
    for f in body:
        s = f.strip()
        if not s or s == name:
            continue
        if s.startswith("assert "):
            expr = s[len("assert "):].strip()
            break
        if "(" in s and any(op in s for op in ("==", "!=", " is ", " in ")):
            expr = s
            break
    if not expr:
        return "", ""
    if name:
        return (name, expr) if f"{name}(" in expr else ("", "")
    for fn in module.functions:
        if f"{fn.name}(" in expr:
            return fn.name, expr
    return "", expr


def parse_plan(text: str) -> PlanParse:
    """把模型的行式输出解析成模块列表；无法识别的行只记 warning，不抛异常。"""
    result = PlanParse()
    current: PlannedModule | None = None

    for raw_line in _clean(text):
        line = _normalize(raw_line)
        if SEP not in line:
            result.warnings.append(f"无法识别: {raw_line[:80]}")
            continue

        head, *rest = _split(line)
        keyword = head.upper()

        if keyword not in KEYWORDS:
            for kw in KEYWORDS:
                if head.upper().startswith(kw) and len(head) > len(kw):
                    rest = [head[len(kw):].strip()] + rest
                    keyword = kw
                    break
            else:
                result.warnings.append(f"未知关键字: {raw_line[:80]}")
                continue

        if keyword == "END":
            break

        if keyword == "FILE":
            path = _norm_path(rest[0]) if rest else ""
            if not path:
                result.warnings.append(f"路径为空: {raw_line[:80]}")
                continue
            current = PlannedModule(path=path, summary=" ".join(rest[1:]).strip())
            result.modules.append(current)
            continue

        path = _norm_path(rest[0]) if rest else ""
        target = result.module(path) if path else current
        if target is None:
            target = current
        if target is None:
            result.warnings.append(f"未声明文件即引用: {raw_line[:80]}")
            continue

        if keyword == "IMPORT":
            # "IMPORT re" 归一化后 rest 只有一段，那一段就是模块名；
            # "IMPORT :: os.path :: 用于路径操作" 则是「模块名 + 中文注释」，
            # 逐格试，取第一个能被 _ensure_import 接受的值。
            candidates = [" ".join(rest[1:]).strip()] + [rest[0].strip()]
            prepared = ""
            for cand in candidates:
                prepared = _ensure_import(cand)
                if prepared:
                    break
            if prepared:
                target.imports.append(prepared)
            else:
                result.warnings.append(f"import 为空: {raw_line[:80]}")
            continue

        if keyword == "FUNC":
            name, sig, doc = _parse_func(rest)
            if not name or not name.isidentifier():
                result.warnings.append(f"函数名缺失或非法: {raw_line[:80]}")
                continue
            signature = _ensure_signature(sig, name)
            if not _valid_signature(signature):
                result.warnings.append(f"签名不可解析: {signature[:80]}")
                continue
            if _is_method(signature):
                result.warnings.append(f"跳过类方法: {name}")
                continue
            target.functions.append(
                PlannedFunction(name=name, signature=signature, doc=doc)
            )
            continue

        if keyword == "BOUNDARY":
            name, inp, exp = _parse_boundary(rest, target)
            if not name or not exp:
                result.warnings.append(f"BOUNDARY 无归属: {raw_line[:80]}")
                continue
            fn = target.function(name)
            if fn is None:
                result.warnings.append(f"BOUNDARY 指向未知函数 {name}")
                continue
            fn.boundaries.append((inp, exp))
            continue

        if keyword == "TEST":
            name, expr = _parse_test(rest, target)
            if not name or not expr:
                result.warnings.append(f"TEST 无归属: {raw_line[:80]}")
                continue
            fn = target.function(name)
            if fn is None:
                result.warnings.append(f"TEST 指向未知函数 {name}")
                continue
            fn.asserts.append(expr)

    result.modules = [m for m in result.modules if m.functions]
    return result


def build_boundary_prompt(module: PlannedModule) -> str:
    """单独问一轮边界契约。

    不塞进主规划：2026-12-13 实测，主 prompt 里加 BOUNDARY 规则后，
    6.7B 会只抄结构不填内容（签名退化成 `def f():`），4 个函数全废。
    拆成独立的一问一答反而稳。
    """
    lines = ["函数清单："]
    for fn in module.functions:
        lines.append(f"- {fn.name} :: {fn.signature} :: {fn.doc or '（无说明）'}")
    lines.append("")
    lines.append(BOUNDARY_RULES)
    return "\n".join(lines)


def build_plan_prompt(
    description: str,
    file_path: str,
    *,
    adapter_name: str,
    summary: str = "",
    rules: str = "",
) -> str:
    # 格式说明放最前面：需求里的字段枚举（id(int)、title(str)）会把模型
    # 带回 JSON 模式，2026-12-13 实测先给格式能压住这个倾向。
    parts = [
        PLAN_RULES,
        f"语言环境: {adapter_name.upper()}",
        f"正在规划文件: {file_path}",
        f"该文件职责: {summary}" if summary else "",
        rules.strip(),
        f"需求原文: {description.strip()}",
    ]
    return "\n\n".join(p for p in parts if p)
