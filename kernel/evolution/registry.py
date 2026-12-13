"""自演化技能注册中心：种群装配、incumbent 路由、对决记账与淘汰。

与旧实现的区别只有三点，但每一点都决定了这套机制是「真演化」还是「自我催眠」：

1. 同一签名可以有多个候选，但**线上只用 incumbent**（``_loaded_skills``）。
   挑战者要上位必须先在账本里赢过 incumbent。
2. 每次命中都要记一局：赢了给技能加胜场，输了加连败。连败到阈值就淘汰，
   技能文件移入 ``_evicted/``，不再加载。没有淘汰的种群只是目录，不是种群。
3. 状态落在技能目录下的 ``_state/``，跟 skills_dir 走。这样任何临时目录里
   构造的 registry 都能自洽，不会污染仓库或依赖当前工作目录。
"""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from kernel.evolution.miner import TrajectoryMiner
from kernel.evolution.pool import (
    DuelLedger,
    SkillRecord,
    SkillState,
    archive_skill,
    is_holdout,
)
from kernel.evolution.synthesizer import EVICTED_DIRNAME, SNAPSHOT_DIRNAME, STATE_DIRNAME

LoadedSkill = Tuple[Dict[str, Any], Callable]


def _file_digest(path: Path) -> str:
    """文件内容摘要，用来判断同名技能是否被换了内容。"""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


class EvolvedSkillRegistry:
    """技能注册中心：加载候选、决定谁上台、记账、淘汰。"""

    def __init__(self, skills_dir: Path = None, state_dir: Path = None):
        self.skills_dir = Path(skills_dir or "kernel/skills")
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self.state_dir = Path(state_dir or (self.skills_dir / STATE_DIRNAME))
        self.evicted_dir = self.skills_dir / EVICTED_DIRNAME
        self.snapshot_dir = self.state_dir / SNAPSHOT_DIRNAME

        self.state = SkillState(self.state_dir / "skills_state.json")
        self.ledger = DuelLedger(self.state_dir / "duels.jsonl")

        # 当前上台的技能：signature -> (meta, callable)。保持旧字段名以兼容调用方。
        self._loaded_skills: Dict[str, LoadedSkill] = {}
        # 全部候选：signature -> [(meta, callable, path)]
        self._candidates: Dict[str, List[Tuple[Dict[str, Any], Callable, Path]]] = {}
        # 因快照失败而被拒绝的晋升，供上层记日志
        self.promotion_blocked: List[Dict[str, Any]] = []
        self.reload_skills()

    # ---------------------------------------------------------------- 加载
    def reload_skills(self) -> int:
        """热加载技能目录，按账本决定每个签名的 incumbent。

        换人不是「排序变了就换」：先把即将下台的技能存档，存不下来就留着旧的。
        这是唯一会产生状态切换的地方，所以快照门放在这里就够了。
        """
        self._loaded_skills.clear()
        self._candidates.clear()
        self.promotion_blocked = []

        for py_file in sorted(self.skills_dir.glob("auto_skill_*.py")):
            loaded = self._load_one(py_file)
            if loaded is None:
                continue
            meta, fn = loaded
            sig = meta.get("error_signature")
            if not sig:
                continue
            self._candidates.setdefault(sig, []).append((meta, fn, py_file))
            self.state.upsert(
                skill_id=meta.get("pattern_id", py_file.stem),
                signature=sig,
                path=str(py_file),
                trajectory=str(meta.get("source_trajectory_id", "")),
                content_sha=_file_digest(py_file),
            )

        for sig, entries in self._candidates.items():
            record = self.state.incumbent(sig)
            if record is None:
                continue

            prev_id = self.state.incumbent_id(sig)
            prev_version = self.state.incumbent_version(sig)
            if prev_id and prev_id != record.skill_id:
                previous = self.state.get(prev_id)
                still_live = (
                    previous is not None
                    and not previous.evicted
                    and Path(previous.path).exists()
                )
                if still_live:
                    archived = archive_skill(
                        self.snapshot_dir,
                        Path(previous.path),
                        skill_id=prev_id,
                        signature=sig,
                        version=prev_version,
                        reason=f"incumbent {prev_id} -> {record.skill_id}",
                    )
                    if archived is None:
                        self.promotion_blocked.append(
                            {
                                "signature": sig,
                                "from": prev_id,
                                "to": record.skill_id,
                                "reason": "快照写入失败，保留原 incumbent",
                            }
                        )
                        record = previous

            self.state.set_incumbent(sig, record.skill_id, record.version)

            chosen = None
            for meta, fn, _path in entries:
                if meta.get("pattern_id") == record.skill_id:
                    chosen = (meta, fn)
                    break
            # 账本里没有记录（老技能）时退化为字典序最小的那个，保证可用
            if chosen is None and entries:
                chosen = (entries[0][0], entries[0][1])
            if chosen is not None:
                self._loaded_skills[sig] = chosen

        self.state.save()
        return len(self._loaded_skills)

    def _load_one(self, py_file: Path) -> Optional[LoadedSkill]:
        try:
            spec = importlib.util.spec_from_file_location(py_file.stem, py_file)
            if not spec or not spec.loader:
                return None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:
            return None

        meta = getattr(mod, "SKILL_META", {}) or {}
        fn = getattr(mod, "execute_macro_fix", None)
        if not meta or not callable(fn):
            return None
        if not meta.get("error_signature"):
            return None
        # 淘汰标记不让它回到内存
        existing = self.state.get(meta.get("pattern_id", ""))
        if existing is not None and existing.evicted:
            return None
        return meta, fn

    # ---------------------------------------------------------------- 路由
    def try_fast_path_fix(
        self, language: str, error_message: str, source_content: str
    ) -> Tuple[bool, str, Optional[str]]:
        """0-Token 快车道。只走 incumbent；命中不等于通过，调用方仍需跑验证。"""
        sig = TrajectoryMiner.extract_error_signature(error_message)
        if sig not in self._loaded_skills:
            return False, source_content, None

        meta, skill_func = self._loaded_skills[sig]
        if str(meta.get("language", "")).lower() != str(language).lower():
            return False, source_content, None

        try:
            success, fixed_code = skill_func(source_content, {"error": error_message})
        except Exception:
            return False, source_content, None
        if not success or not isinstance(fixed_code, str) or fixed_code == source_content:
            return False, source_content, None
        return True, fixed_code, meta.get("pattern_id")

    # ---------------------------------------------------------------- 记账
    def record_duel(
        self,
        signature: str,
        winner_id: str,
        loser_id: str = "",
        winner_kind: str = "incumbent",
        inputs_hash: str = "",
        note: str = "",
    ) -> Optional[SkillRecord]:
        """记一局对决。返回获胜方记录；淘汰发生时返回的记录的 evicted_at 已写入。"""
        record = self.state.apply_win(winner_id)
        if record is None:
            return None

        if loser_id:
            loser = self.state.apply_loss(loser_id)
            if loser is not None:
                self._ledger_write_duel(
                    signature=signature,
                    winner_id=winner_id,
                    loser_id=loser_id,
                    winner_kind=winner_kind,
                    inputs_hash=inputs_hash,
                    note=note,
                    evicted=loser.evicted,
                )
                if loser.evicted:
                    self._evict(loser)
        else:
            self._ledger_write_duel(
                signature=signature,
                winner_id=winner_id,
                loser_id="",
                winner_kind=winner_kind,
                inputs_hash=inputs_hash,
                note=note,
                evicted=False,
            )

        self.state.save()
        return record

    def record_loss(
        self,
        signature: str,
        skill_id: str,
        inputs_hash: str = "",
        note: str = "",
    ) -> Optional[SkillRecord]:
        """单独记一败（快车道命中但最终没修好）。连败到阈值即淘汰。"""
        record = self.state.apply_loss(skill_id)
        if record is None:
            return None
        self._ledger_write_duel(
            signature=signature,
            winner_id="",
            loser_id=skill_id,
            winner_kind="none",
            inputs_hash=inputs_hash,
            note=note,
            evicted=record.evicted,
        )
        self.state.save()
        if record.evicted:
            self._evict(record)
            self.reload_skills()
        return record

    def _ledger_write_duel(
        self,
        signature: str,
        winner_id: str,
        loser_id: str,
        winner_kind: str,
        inputs_hash: str,
        note: str,
        evicted: bool,
    ) -> None:
        self.ledger.append(
            {
                "signature": signature,
                "winner_id": winner_id,
                "loser_id": loser_id,
                "winner_kind": winner_kind,
                "inputs_hash": inputs_hash,
                "is_holdout": is_holdout(signature),
                "evicted": bool(evicted),
                "note": note,
            }
        )

    def _evict(self, record: SkillRecord) -> None:
        """把被淘汰的技能文件移出加载范围，并记下时间。

        文件名带版本号：同一个签名淘汰过 v3 和 v7，事后还能分清是谁。
        """
        path = Path(record.path) if record.path else None
        if path is None or not path.exists():
            return
        self.evicted_dir.mkdir(parents=True, exist_ok=True)
        target = (
            self.evicted_dir
            / f"{path.stem}_v{record.version}_{time.strftime('%Y%m%d%H%M%S')}.py"
        )
        try:
            shutil.move(str(path), str(target))
        except OSError:
            return
        self._loaded_skills.pop(record.signature, None)
        self._candidates.pop(record.signature, None)

    # ---------------------------------------------------------------- 巡检
    def pool_snapshot(self) -> Dict[str, Any]:
        """给离线巡检/报告用的池子快照。"""
        out: Dict[str, Any] = {}
        for sig, entries in self._candidates.items():
            records = []
            for meta, _fn, path in entries:
                record = self.state.get(meta.get("pattern_id", ""))
                records.append(
                    {
                        "skill_id": meta.get("pattern_id"),
                        "path": str(path),
                        "version": record.version if record else 0,
                        "wins": record.wins if record else 0,
                        "losses": record.losses if record else 0,
                    }
                )
            incumbent = self._loaded_skills.get(sig)
            out[sig] = {
                "holdout": is_holdout(sig),
                "candidates": len(entries),
                "incumbent": incumbent[0].get("pattern_id") if incumbent else None,
                "records": records,
            }
        return out
