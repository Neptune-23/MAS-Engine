"""把挖掘到的模式编译成可精确重放的技能文件。

旧实现生成的是 ``fixed = "<整份历史响应>"``：命中就把整个文件换成那个常量。
同签名不同文件会让文件内容变成另一个文件；同文件上下文变了也会毁掉。
现在只写 ``EDITS``：一组「原文块 → 替换块」，运行时要求每个原文块在目标
文件里**恰好出现一次**，做不到就放弃。宁可修不了，也不许覆盖。
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Optional

from kernel.evolution.miner import InducedPattern
from kernel.evolution.patch import extract_edits
from kernel.evolution.pool import archive_skill

# 技能目录下的运行期子目录，不参与加载
STATE_DIRNAME = "_state"
EVICTED_DIRNAME = "_evicted"
SNAPSHOT_DIRNAME = "snapshots"


def unglue(text: str) -> str:
    """还原模型输出里可能残留的 BPE 空白标记。"""
    return (
        (text or "")
        .replace("Ġ", " ")
        .replace("Ċ", "\n")
        .replace("ĉ", "\t")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )


class SkillSynthesizer:
    """程序化技能合成器：把一次成功修复泛化成可重放的替换规则。"""

    def __init__(self, output_skills_dir: Path = None, snapshot_dir: Path = None):
        self.output_skills_dir = Path(output_skills_dir or "kernel/skills")
        self.output_skills_dir.mkdir(parents=True, exist_ok=True)
        self.snapshot_dir = Path(snapshot_dir or (self.output_skills_dir / STATE_DIRNAME / SNAPSHOT_DIRNAME))
        self.last_reject_reason: str = ""

    def synthesize_skill(self, pattern: InducedPattern) -> Optional[Path]:
        """返回技能文件路径；判定不可靠时返回 None，原因写在 ``last_reject_reason``。"""
        self.last_reject_reason = ""

        source = unglue(pattern.source_slice)
        fixed = unglue(pattern.fixed_code)
        result = extract_edits(source, fixed)
        if not result.ok:
            self.last_reject_reason = result.reason
            return None

        edits_literal = ",\n    ".join(
            f"({edit.old!r}, {edit.new!r})" for edit in result.edits
        )
        synthesized = f'''# -*- coding: utf-8 -*-
"""MAS-RSI 自演化技能（局部补丁）：{pattern.pattern_id}

触发签名: {pattern.error_signature}
聚类次数: {pattern.occurrence_count}
样本轨迹: {pattern.sample_trace_id}

只做精确替换：每个原文块必须在目标文件中恰好出现一次。
这不是保守，是必要条件——锚点不唯一时替换会打在错误的位置上。
"""
SKILL_META = {{
    "pattern_id": {pattern.pattern_id!r},
    "language": {pattern.language!r},
    "error_signature": {pattern.error_signature!r},
    "source_trajectory_id": {pattern.sample_trace_id!r},
    "occurrence_count": {int(pattern.occurrence_count)},
    "kind": "patch",
    "auto_generated": True,
}}

EDITS = [
    {edits_literal},
]


def execute_macro_fix(source_content: str, error_context: dict) -> tuple:
    """按 EDITS 顺序重放替换；任一锚点不唯一即整体放弃。"""
    if not EDITS:
        return False, source_content
    for old, new in EDITS:
        if not old or source_content.count(old) != 1:
            return False, source_content
        source_content = source_content.replace(old, new, 1)
    return True, source_content
'''

        try:
            ast.parse(synthesized)
        except SyntaxError as exc:
            self.last_reject_reason = f"合成源码语法错误: {exc}"
            return None

        target_path = (
            self.output_skills_dir
            / f"auto_skill_{pattern.language}_{pattern.error_signature}.py"
        )
        # 覆盖线上技能之前先存档：存不下来就不写。旧实现直接 write_text，
        # 同一签名重新合成会把上一版内容抹掉，出问题无从回退。
        if target_path.exists():
            archived = archive_skill(
                self.snapshot_dir,
                target_path,
                skill_id=pattern.pattern_id,
                signature=pattern.error_signature,
                reason="重新合成覆盖旧技能",
            )
            if archived is None:
                self.last_reject_reason = "旧技能快照写入失败，放弃覆盖"
                return None

        target_path.write_text(synthesized, encoding="utf-8")
        return target_path
