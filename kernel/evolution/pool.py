"""技能种群：incumbent / challenger、对决账本、连败淘汰、hold-out 隔离。

对应 plan_v1 的 P3。核心约束有五条，缺一条这套机制就变成自我催眠：

1. **对决必须是同输入**：拿同一个（报错签名 + 源码）去比，否则胜率没有意义。
2. **hold-out 必须隔离**：签名 hash 落在 hold-out 集合里的样本永不参与挖掘，
   只用来记对决。用 hold-out 调参等于把考卷当教材。
3. **淘汰必须回滚**：连败到阈值的技能要真的下架并把技能文件移走，
   否则错误的技能会永远留在快车道里，每命中一次毁一个文件。
4. **改动前必须有快照**：任何会覆盖或替换线上技能的动作，先把旧文件按内容
   摘要存档；存不下来就放弃这次改动。回不去的优化等于赌博。
5. **版本只增不复用**：同一签名内版本号随内容变化单调递增，被拒绝或被覆盖的
   旧版本号永不给第二份内容使用，账本上的 v3 永远指同一份东西。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

# 连败多少次判定失效
EVICT_AFTER = 3

# hold-out 比例：签名 hash 对 5 取模，余 0 即 20% 永不进 miner
HOLDOUT_MODULUS = 5
HOLDOUT_REMAINDER = 0


def is_holdout(signature: str) -> bool:
    """签名是否属于 hold-out 集合（只评估、不训练）。"""
    if not signature:
        return False
    try:
        value = int(signature, 16)
    except ValueError:
        value = int(hashlib.md5(signature.encode("utf-8")).hexdigest()[:8], 16)
    return value % HOLDOUT_MODULUS == HOLDOUT_REMAINDER


@dataclass
class SkillRecord:
    """一个候选技能的胜负账。

    ``version`` 按签名单调递增、随内容变化才 +1；``content_sha`` 是初始化时
    读到的文件摘要，用来判断「同名文件是否被换了内容」——只看文件名会把覆盖
    当成没事发生，这正是旧实现丢版本的原因。
    """

    skill_id: str
    signature: str
    path: str
    source_trajectory_id: str = ""
    wins: int = 0
    losses: int = 0
    streak: int = 0
    evicted_at: str = ""
    version: int = 0
    content_sha: str = ""

    @property
    def evicted(self) -> bool:
        return bool(self.evicted_at)

    @property
    def score(self) -> float:
        """简单胜率，无样本时按 0 处理，避免新技能凭空白占优。"""
        total = self.wins + self.losses
        return (self.wins / total) if total else 0.0


def archive_skill(
    snapshot_root: Path,
    source_path: Path,
    *,
    skill_id: str,
    signature: str,
    version: int = 0,
    reason: str = "",
) -> Optional[Path]:
    """把即将被覆盖或被替换的技能文件存档，返回快照路径；失败返回 None。

    内容寻址：目录名用 sha256 前 12 位，同一份内容重复归档直接复用，
    结构上就满足「不许覆盖已有快照」。调用方拿到 None 必须放弃这次改动，
    不能「先改了再说，反正大概能恢复」。
    """
    try:
        data = Path(source_path).read_bytes()
    except OSError:
        return None

    digest = hashlib.sha256(data).hexdigest()[:12]
    bucket = Path(snapshot_root) / (signature or "unknown") / digest
    target = bucket / "skill.py"
    if target.exists():
        return target

    manifest = bucket / "manifest.json"
    try:
        bucket.mkdir(parents=True, exist_ok=True)
        tmp = bucket / ".skill.py.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, target)
        manifest.write_text(
            json.dumps(
                {
                    "skill_id": skill_id,
                    "signature": signature,
                    "version": int(version or 0),
                    "content_sha": digest,
                    "source_path": str(source_path),
                    "reason": reason,
                    "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        return None
    return target


class SkillState:
    """技能状态账本，一个技能一条记录，落在 data/rsi/skills_state.json。

    ``incumbents`` 记录「每个签名当前上台的是谁、第几版」。它必须落盘，
    否则每次重启都从空开始，晋升动作没有「之前是谁」可比，快照门就永远不触发。
    """

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or "data/rsi/skills_state.json")
        self._records: Dict[str, SkillRecord] = {}
        self._incumbents: Dict[str, Dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        self._records.clear()
        self._incumbents.clear()
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for item in raw.get("skills", []):
            try:
                record = SkillRecord(**item)
            except TypeError:
                continue
            self._records[record.skill_id] = record
        for sig, item in (raw.get("incumbents") or {}).items():
            if isinstance(item, dict) and item.get("skill_id"):
                self._incumbents[str(sig)] = {
                    "skill_id": str(item["skill_id"]),
                    "version": int(item.get("version", 0) or 0),
                }
            elif isinstance(item, str) and item:
                self._incumbents[str(sig)] = {"skill_id": item, "version": 0}

    def save(self) -> None:
        # 没有记录就不落盘：空池子不该在仓库里留一个 20 字节的状态文件，
        # 也不该让「只是构造了一次 registry」的测试产生副作用。
        if not self._records and not self._incumbents:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "skills": [asdict(r) for r in self._records.values()],
            "incumbents": self._incumbents,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def get(self, skill_id: str) -> Optional[SkillRecord]:
        return self._records.get(skill_id)

    def max_version(self, signature: str) -> int:
        """该签名下已用掉的最高版本号（含已淘汰的记录）。"""
        return max(
            (r.version for r in self._records.values() if r.signature == signature),
            default=0,
        )

    def upsert(
        self,
        skill_id: str,
        signature: str,
        path: str,
        trajectory: str = "",
        content_sha: str = "",
        version: int = 0,
    ) -> SkillRecord:
        record = self._records.get(skill_id)
        if record is None:
            # 新记录接在该签名已用过的最高版本之后，永不复用旧号
            assigned = max(int(version or 0), self.max_version(signature) + 1)
            record = SkillRecord(
                skill_id=skill_id,
                signature=signature,
                path=path,
                source_trajectory_id=trajectory,
                version=assigned,
                content_sha=content_sha,
            )
            self._records[skill_id] = record
            return record

        # 路径可能因重新合成而变化，以最新为准
        record.path = path
        if signature:
            record.signature = signature
        if trajectory:
            record.source_trajectory_id = trajectory
        if content_sha and content_sha != record.content_sha:
            # 同名文件被换了内容 = 一次真实的版本更替
            record.version = max(
                record.version + 1,
                self.max_version(signature) + 1,
                int(version or 0),
            )
            record.content_sha = content_sha
        elif version and int(version) > record.version:
            record.version = int(version)
        return record

    def active(self, signature: str) -> List[SkillRecord]:
        """该签名下未被淘汰的候选。"""
        return [
            r
            for r in self._records.values()
            if r.signature == signature and not r.evicted
        ]

    def evicted_trajectories(self) -> set:
        """被淘汰技能的来源轨迹，miner 要跳过它们（淘汰即回滚）。"""
        return {r.source_trajectory_id for r in self._records.values() if r.evicted and r.source_trajectory_id}

    def incumbent(self, signature: str) -> Optional[SkillRecord]:
        """当前上台的候选：先比胜率，再比胜场，最后按 skill_id 稳定排序。"""
        candidates = self.active(signature)
        if not candidates:
            return None
        candidates.sort(key=lambda r: (-r.score, -r.wins, r.skill_id))
        return candidates[0]

    def incumbent_id(self, signature: str) -> str:
        return str((self._incumbents.get(signature) or {}).get("skill_id", "")) or ""

    def incumbent_version(self, signature: str) -> int:
        return int((self._incumbents.get(signature) or {}).get("version", 0) or 0)

    def set_incumbent(self, signature: str, skill_id: str, version: int = 0) -> None:
        self._incumbents[signature] = {"skill_id": skill_id, "version": int(version or 0)}

    def apply_win(self, skill_id: str) -> Optional[SkillRecord]:
        record = self._records.get(skill_id)
        if record is None:
            return None
        record.wins += 1
        record.streak = 0
        return record

    def apply_loss(self, skill_id: str) -> Optional[SkillRecord]:
        record = self._records.get(skill_id)
        if record is None:
            return None
        record.losses += 1
        record.streak += 1
        if record.streak >= EVICT_AFTER and not record.evicted:
            record.evicted_at = time.strftime("%Y-%m-%d %H:%M:%S")
        return record


class DuelLedger:
    """对决账本（append-only JSONL）。

    每条都带 is_holdout 和双方 skill_id，保证「哪一局是不是考卷」可回溯。
    """

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or "data/rsi/duels.jsonl")

    def append(self, record: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(record)
        payload.setdefault("ts", time.strftime("%Y-%m-%d %H:%M:%S"))
        payload.setdefault("is_holdout", is_holdout(str(payload.get("signature", ""))))
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def records(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        out: List[Dict[str, Any]] = []
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        except OSError:
            return []
        return out

    def summary(self) -> Dict[str, Any]:
        """按签名统计胜率，供离线巡检用。"""
        stats: Dict[str, Dict[str, Any]] = {}
        for rec in self.records():
            sig = str(rec.get("signature", ""))
            bucket = stats.setdefault(
                sig, {"total": 0, "holdout": 0, "incumbent_wins": 0, "challenger_wins": 0}
            )
            bucket["total"] += 1
            if rec.get("is_holdout"):
                bucket["holdout"] += 1
            if rec.get("winner_kind") == "incumbent":
                bucket["incumbent_wins"] += 1
            elif rec.get("winner_kind") == "challenger":
                bucket["challenger_wins"] += 1
        return stats


@dataclass
class DuelContext:
    """一次对决的元信息，方便以后接离线跑批。"""

    signature: str
    inputs_hash: str = ""
    note: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)
