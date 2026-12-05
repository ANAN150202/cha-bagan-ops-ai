"""AuditStore on SQLite: append-only history events, incident records,
idempotency keys. Survives refresh and restart, and stays readable when the
monitored service is down, because it never reads telemetry.

Events are only ever inserted. There is no update or delete for them. A reset never
deletes either: rotate() moves the whole file to an archive and starts a new one.

Owner: Adil.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from core.model.incident import EventType, HistoryEvent

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT UNIQUE NOT NULL,
    entity_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    note TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS incidents (id TEXT PRIMARY KEY, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS idempotency (key TEXT PRIMARY KEY, outcome TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS console_docs (kind TEXT NOT NULL, id TEXT NOT NULL, doc TEXT NOT NULL, PRIMARY KEY (kind, id));
"""


class SqliteStore:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._path = str(path)
        self._db = sqlite3.connect(self._path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._lock = threading.RLock()  # one statement at a time across API threads

    def rotate(self, archive_to: str | Path | None) -> str | None:
        """Start a new, empty log. The old file is moved to archive_to, not deleted.
        Returns where it went (None for an in-memory store, which has no file)."""
        with self._lock:
            self._db.close()
            moved = None
            if self._path != ":memory:" and archive_to is not None and Path(self._path).exists():
                Path(archive_to).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(self._path, str(archive_to))
                moved = str(archive_to)
            self._db = sqlite3.connect(self._path, check_same_thread=False)
            self._db.executescript(SCHEMA)
            self._issued = 0
        return moved

    @property
    def path(self) -> str:
        return self._path

    # ---------- history ----------

    def next_event_id(self) -> str:
        """A new id, never handed out twice even when several threads (agent runs, replays,
        API requests) ask before either has appended its event."""
        with self._lock:
            n = self._db.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM events").fetchone()[0]
            n = max(n, getattr(self, "_issued", 0) + 1)
            self._issued = n
        return f"EVT-{n:05d}"

    def append(self, event: HistoryEvent) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO events (id, entity_id, event_type, actor, timestamp, note, data) VALUES (?,?,?,?,?,?,?)",
                (event.id, event.entity_id, event.event_type.value, event.actor,
                 event.timestamp.isoformat(), event.note, json.dumps(event.data, default=str)))

    def history(self, entity_id: str) -> list[HistoryEvent]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, entity_id, event_type, actor, timestamp, note, data FROM events "
                "WHERE entity_id = ? ORDER BY seq", (entity_id,)).fetchall()
        return [HistoryEvent(r[0], r[1], EventType(r[2]), r[3], datetime.fromisoformat(r[4]), r[5], json.loads(r[6]))
                for r in rows]

    def recent(self, limit: int = 100) -> list[HistoryEvent]:
        """The newest events across every entity, newest first (the audit page)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, entity_id, event_type, actor, timestamp, note, data FROM events "
                "ORDER BY seq DESC LIMIT ?", (int(limit),)).fetchall()
        return [HistoryEvent(r[0], r[1], EventType(r[2]), r[3], datetime.fromisoformat(r[4]), r[5], json.loads(r[6]))
                for r in rows]

    def count_since(self, event_type: str, since: datetime) -> int:
        """How many events of one type were written since a moment (the hourly action budget)."""
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM events WHERE event_type = ? AND timestamp >= ?",
                                    (event_type, since.isoformat())).fetchone()[0]

    # ---------- incident records ----------

    def save_record(self, record: dict[str, Any]) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO incidents (id, record) VALUES (?, ?)",
                             (record["id"], json.dumps(record, default=str)))

    def get_record(self, incident_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT record FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_records(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT record FROM incidents ORDER BY id").fetchall()
        return [json.loads(r[0]) for r in rows]

    # ---------- operator console: what the detector opened, so a restart can rebuild the inbox ----------

    def save_console(self, doc_id: str, kind: str, doc: dict[str, Any]) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO console_docs (kind, id, doc) VALUES (?, ?, ?)",
                             (kind, doc_id, json.dumps(doc, default=str)))

    def list_console(self, kind: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT doc FROM console_docs WHERE kind = ? ORDER BY rowid", (kind,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    # ---------- idempotency ----------

    def seen_key(self, idempotency_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT outcome FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        return json.loads(row[0]) if row else None

    def record_key(self, idempotency_key: str, outcome: dict[str, Any]) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO idempotency (key, outcome) VALUES (?, ?)",
                             (idempotency_key, json.dumps(outcome, default=str)))
