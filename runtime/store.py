"""任务事件流存储。

与原 ``task_states`` 表的关系：
 ``task_states`` 保存**当前快照**（覆盖写，查询快）；
 ``task_events`` 保存**全量历史**（append-only，可回放）。

为什么必须两者都有：快照能回答「现在在哪」，
事件流才能回答「第 N 轮时哪些约束还有效、当时为什么这么决策」。

数据库不可用时自动降级为本地 JSONL，不阻塞主流程。
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

try:
    import pymysql
except ImportError:  # pragma: no cover
    pymysql = None


def _log(msg: str) -> None:
    sys.stderr.write(f"[EventStore] {msg}\n")
    sys.stderr.flush()


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS task_events (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    task_id VARCHAR(64) NOT NULL,
    seq INT NOT NULL,
    kind VARCHAR(32) NOT NULL,
    payload JSON DEFAULT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_task_seq (task_id, seq),
    INDEX idx_kind (kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def _json_default(obj: Any) -> str:
    """payload 里可能混入 Path / set / datetime，统一转字符串。"""
    return str(obj)


class EventStore:
    """append-only 任务事件流。"""

    def __init__(
        self,
        db_config: dict[str, Any] | None = None,
        fallback_dir: str | os.PathLike[str] | None = None,
        enabled: bool = True,
        use_db: bool = True,
    ) -> None:
        self._lock = threading.Lock()
        self._enabled = enabled
        self._use_db = use_db
        self._db_available = False
        self._db_error: str | None = None
        self._seq_cache: dict[str, int] = {}

        cfg = db_config or {}
        self.host = cfg.get("host", os.getenv("DB_HOST", "127.0.0.1"))
        self.user = cfg.get("user", os.getenv("DB_USER", "root"))
        self.password = cfg.get("password", os.getenv("DB_PASSWORD", "0000"))
        self.database = cfg.get("database", os.getenv("DB_NAME", "agent_db"))
        self.charset = cfg.get("charset", "utf8mb4")
        self.port = int(cfg.get("port", os.getenv("DB_PORT", 3306)))

        self._fallback_dir = Path(fallback_dir or os.getenv("EVENT_STORE_DIR", ".agent_events"))
        if enabled and use_db:
            self._ensure_table()

    # ------------------------------------------------------------------
    # 初始化与连接
    # ------------------------------------------------------------------
    def _get_connection(self):
        if pymysql is None:
            raise ImportError("pymysql not installed")
        return pymysql.connect(
            host=self.host,
            user=self.user,
            password=self.password,
            database=self.database,
            charset=self.charset,
            port=self.port,
            autocommit=True,
            connect_timeout=5,
        )

    def _ensure_table(self) -> None:
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                cur.execute(_CREATE_TABLE_SQL)
            conn.close()
            self._db_available = True
            self._db_error = None
        except Exception as exc:  # noqa: BLE001
            self._db_available = False
            self._db_error = str(exc)
            _log(f"数据库不可用，事件流降级为文件模式: {exc}")

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------
    def append(self, task_id: str, kind: str, payload: dict[str, Any] | None = None) -> int:
        """追加一条事件，返回它在任务内的 seq。"""
        if not self._enabled:
            return 0

        payload = payload or {}
        kind_value = getattr(kind, "value", kind)

        with self._lock:
            seq = self._next_seq(task_id)
            if self._db_available:
                try:
                    conn = self._get_connection()
                    with conn.cursor() as cur:
                        cur.execute(
                            "INSERT INTO task_events (task_id, seq, kind, payload) "
                            "VALUES (%s, %s, %s, %s)",
                            (
                                task_id,
                                seq,
                                str(kind_value)[:32],
                                json.dumps(payload, ensure_ascii=False, default=_json_default),
                            ),
                        )
                    conn.close()
                    self._seq_cache[task_id] = seq
                    return seq
                except Exception as exc:  # noqa: BLE001
                    self._db_available = False
                    self._db_error = str(exc)
                    _log(f"写入失败，转入文件模式: {exc}")

            self._append_file(task_id, seq, str(kind_value), payload)
            self._seq_cache[task_id] = seq
            return seq

    def _next_seq(self, task_id: str) -> int:
        if task_id in self._seq_cache:
            return self._seq_cache[task_id] + 1
        if self._db_available:
            try:
                conn = self._get_connection()
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT COALESCE(MAX(seq), 0) FROM task_events WHERE task_id = %s",
                        (task_id,),
                    )
                    row = cur.fetchone()
                conn.close()
                return int(row[0] or 0) + 1
            except Exception:  # noqa: BLE001
                self._db_available = False
        return self._count_file(task_id) + 1

    def _file_path(self, task_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in task_id)
        return self._fallback_dir / f"{safe}.jsonl"

    def _append_file(self, task_id: str, seq: int, kind: str, payload: dict[str, Any]) -> None:
        path = self._file_path(task_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "task_id": task_id,
            "seq": seq,
            "kind": kind,
            "payload": payload,
            "created_at": time.time(),
        }
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, default=_json_default) + "\n")

    def _count_file(self, task_id: str) -> int:
        path = self._file_path(task_id)
        if not path.exists():
            return 0
        with open(path, "r", encoding="utf-8") as fh:
            return sum(1 for line in fh if line.strip())

    # ------------------------------------------------------------------
    # 读取与回放
    # ------------------------------------------------------------------
    def list_events(self, task_id: str, since_seq: int = 0, limit: int = 0) -> list[dict[str, Any]]:
        if not self._enabled:
            return []

        if self._db_available:
            try:
                sql = (
                    "SELECT seq, kind, payload, created_at FROM task_events "
                    "WHERE task_id = %s AND seq > %s ORDER BY seq ASC"
                )
                params: list[Any] = [task_id, since_seq]
                if limit:
                    sql += " LIMIT %s"
                    params.append(int(limit))
                conn = self._get_connection()
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    rows = cur.fetchall()
                conn.close()
                return [
                    {
                        "seq": int(r[0]),
                        "kind": r[1],
                        "payload": json.loads(r[2]) if r[2] else {},
                        "created_at": r[3].timestamp() if hasattr(r[3], "timestamp") else r[3],
                    }
                    for r in rows
                ]
            except Exception as exc:  # noqa: BLE001
                self._db_available = False
                self._db_error = str(exc)
                _log(f"读取失败，转入文件模式: {exc}")

        return self._read_file(task_id, since_seq, limit)

    def _read_file(self, task_id: str, since_seq: int, limit: int) -> list[dict[str, Any]]:
        path = self._file_path(task_id)
        if not path.exists():
            return []
        out: list[dict[str, Any]] = []
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if int(rec.get("seq", 0)) <= since_seq:
                    continue
                out.append(rec)
                if limit and len(out) >= limit:
                    break
        return out

    def replay(self, task_id: str) -> list[dict[str, Any]]:
        """全量回放：返回按 seq 排序的完整事件列表。"""
        return self.list_events(task_id, since_seq=0)

    def list_tasks(self, limit: int = 0) -> list[str]:
        """按最近写入倒序列出所有 task_id。跨任务聚合的入口。"""
        if not self._enabled:
            return []

        if self._db_available:
            try:
                sql = "SELECT task_id FROM task_events GROUP BY task_id ORDER BY MAX(id) DESC"
                params: list[Any] = []
                if limit:
                    sql += " LIMIT %s"
                    params.append(int(limit))
                conn = self._get_connection()
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    rows = cur.fetchall()
                conn.close()
                return [str(r[0]) for r in rows]
            except Exception as exc:  # noqa: BLE001
                self._db_available = False
                self._db_error = str(exc)
                _log(f"任务列表读取失败，转入文件模式: {exc}")

        if not self._fallback_dir.exists():
            return []
        files = sorted(
            self._fallback_dir.glob("*.jsonl"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        out: list[str] = []
        for path in files:
            if limit and len(out) >= limit:
                break
            out.append(self._task_id_of(path) or path.stem)
        return out

    @staticmethod
    def _task_id_of(path: Path) -> str:
        """文件模式下文件名做过 sanitize，真实 task_id 从首行还原。"""
        try:
            with open(path, "r", encoding="utf-8") as fh:
                first = fh.readline().strip()
            if first:
                return str(json.loads(first).get("task_id") or "")
        except (OSError, json.JSONDecodeError):
            pass
        return ""

    def count(self, task_id: str) -> int:
        if not self._enabled:
            return 0
        if self._db_available:
            try:
                conn = self._get_connection()
                with conn.cursor() as cur:
                    cur.execute("SELECT COUNT(*) FROM task_events WHERE task_id = %s", (task_id,))
                    row = cur.fetchone()
                conn.close()
                return int(row[0] or 0)
            except Exception:  # noqa: BLE001
                self._db_available = False
        return self._count_file(task_id)

    # ------------------------------------------------------------------
    # 运维
    # ------------------------------------------------------------------
    def is_db_available(self) -> bool:
        return self._db_available

    def health(self) -> dict[str, Any]:
        return {
            "enabled": self._enabled,
            "db_available": self._db_available,
            "db_error": self._db_error,
            "fallback_dir": str(self._fallback_dir),
        }
