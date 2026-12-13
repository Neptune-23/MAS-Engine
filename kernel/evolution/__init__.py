"""自演化子系统的对外出口。

四个部件的关系：

    miner       从成功轨迹里找候选（不训练、只生产原料）
    synthesizer 把候选编译成可精确重放的局部补丁
    registry    决定谁上台、记每一局胜负、淘汰连败者
    pool        种群状态、对决账本与 hold-out 判定
"""

from .miner import InducedPattern, TrajectoryMiner
from .patch import Edit, PatchResult, extract_edits
from .pool import (
    EVICT_AFTER,
    DuelLedger,
    SkillRecord,
    SkillState,
    archive_skill,
    is_holdout,
)
from .registry import EvolvedSkillRegistry
from .synthesizer import SkillSynthesizer, unglue

__all__ = [
    "DuelLedger",
    "EVICT_AFTER",
    "Edit",
    "EvolvedSkillRegistry",
    "InducedPattern",
    "PatchResult",
    "SkillRecord",
    "SkillState",
    "SkillSynthesizer",
    "TrajectoryMiner",
    "archive_skill",
    "extract_edits",
    "is_holdout",
    "unglue",
]
