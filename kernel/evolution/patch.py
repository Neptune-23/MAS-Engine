"""把一次修复抽成「能在原文里唯一定位」的最小替换对。

自进化的安全性全压在这一层：技能一旦命中，替换块会被写进真实文件。
旧实现把整份历史响应当常量返回，等同于「用一份别的文件覆盖当前文件」——
同签名不同文件必毁，同文件上下文变了也必毁。

所以这里只接受满足全部条件的修复：
1. 修复前后整体相似度 >= min_ratio（不是换了个文件重写）；
2. 每个编辑块都是「替换」，没有纯插入/纯删除（插入没有锚点，定位不可靠）；
3. 编辑块不触及源码切片的末尾（切片是按 500 字符截断的，末行可能被切断）；
4. 编辑块数量不超过 max_edits（改动过于分散说明不是同一个 bug）。

任一条不满足就拒绝合成。学不到这个模式可以接受，改坏用户代码不可以。
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import List, Tuple

# 低于这个相似度，说明模型不是「修了几行」，而是重新生成了一份文件
MIN_RATIO = 0.35

# 单次修复允许的替换块上限
MAX_EDITS = 8


@dataclass(frozen=True)
class Edit:
    """一个可精确重放的替换块。"""

    old: str
    new: str

    def as_tuple(self) -> Tuple[str, str]:
        return self.old, self.new


@dataclass
class PatchResult:
    """抽取结果：要么带 edits，要么带拒绝原因，二者互斥。"""

    edits: List[Edit]
    reason: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.edits) and not self.reason


def _is_blank(text: str) -> bool:
    return not text.strip()


def extract_edits(
    source: str,
    fixed: str,
    *,
    min_ratio: float = MIN_RATIO,
    max_edits: int = MAX_EDITS,
) -> PatchResult:
    """从（源码切片, 修复后整文件）里抽出最小替换对。"""
    if _is_blank(source) or _is_blank(fixed):
        return PatchResult([], "源码或修复结果为空")

    # 行级比对：字符级会让一处改动扩散成整段
    old_lines = source.splitlines()
    new_lines = fixed.splitlines()
    if not old_lines or not new_lines:
        return PatchResult([], "源码或修复结果没有有效行")

    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    ratio = matcher.ratio()
    if ratio < min_ratio:
        return PatchResult([], f"相似度 {ratio:.2f} < {min_ratio}，判定为整文件重写")

    last_old_idx = len(old_lines) - 1
    edits: List[Edit] = []
    dropped_boundary = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag != "replace":
            # insert / delete 没有可靠锚点，一旦命中会插错位置或删错行
            return PatchResult([], f"包含 {tag} 操作，无法唯一定位")

        old_block = "\n".join(old_lines[i1:i2])
        new_block = "\n".join(new_lines[j1:j2])
        if _is_blank(old_block):
            return PatchResult([], "替换块原文为空")

        # 切片末尾可能被截断，这一行不可信
        if i2 > last_old_idx or i1 >= last_old_idx:
            dropped_boundary += 1
            continue

        edits.append(Edit(old_block, new_block))

    if not edits:
        if dropped_boundary:
            return PatchResult([], "全部改动落在源码截断边界上")
        return PatchResult([], "修复前后无实质差异")

    if len(edits) > max_edits:
        return PatchResult([], f"替换块 {len(edits)} 个，超过上限 {max_edits}，改动过于分散")

    # 去掉完全重复的替换块，避免运行时重复应用
    unique: List[Edit] = []
    seen = set()
    for edit in edits:
        key = edit.as_tuple()
        if key in seen:
            continue
        seen.add(key)
        unique.append(edit)

    return PatchResult(unique, "")
