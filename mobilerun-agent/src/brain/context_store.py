"""Zero-dependency SQLite WorldState & memory store for background autonomy."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from src.brain.events import OSEvent, ProactiveInsight
from src.brain.pii_guard import PIIGuard

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / ".context_store.db"


class ContextStore:
    """Stores redacted OS events, calendar snapshots, device state, insights, and user preferences."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;

                CREATE TABLE IF NOT EXISTS os_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    timestamp REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_os_events_ts ON os_events(timestamp DESC);
                CREATE INDEX IF NOT EXISTS idx_os_events_type ON os_events(event_type);

                CREATE TABLE IF NOT EXISTS calendar_events (
                    event_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    start_ts REAL NOT NULL,
                    end_ts REAL NOT NULL,
                    location TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_calendar_start ON calendar_events(start_ts);

                CREATE TABLE IF NOT EXISTS device_state (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS insights (
                    insight_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    urgency TEXT NOT NULL,
                    autonomy_level TEXT NOT NULL,
                    spoken_brief TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    is_scam_warning INTEGER NOT NULL DEFAULT 0,
                    is_payment INTEGER NOT NULL DEFAULT 0,
                    suppressed INTEGER NOT NULL DEFAULT 0,
                    suppression_reason TEXT NOT NULL DEFAULT '',
                    suggested_action_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_insights_created ON insights(created_at DESC);

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                """
            )
            self._conn.commit()

    def record_event(self, event: OSEvent) -> OSEvent:
        """Persist a PII-redacted OS event and update rolling device state snapshots."""
        safe_title = PIIGuard.redact(event.title)
        safe_body = PIIGuard.redact(event.body)
        safe_meta = self._redact_dict(event.metadata)

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO os_events (event_type, source, title, body, metadata_json, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_type,
                    event.source,
                    safe_title,
                    safe_body,
                    json.dumps(safe_meta),
                    event.timestamp,
                ),
            )
            # Prune old events beyond latest 200 to keep DB tiny
            self._conn.execute(
                """
                DELETE FROM os_events WHERE id NOT IN (
                    SELECT id FROM os_events ORDER BY timestamp DESC LIMIT 200
                )
                """
            )
            self._conn.commit()

        # Update structured device state snapshots
        if event.event_type == "battery":
            self.set_device_state("battery", safe_meta)
        elif event.event_type == "network":
            self.set_device_state("network", safe_meta)
        elif event.event_type == "location":
            self.set_device_state("location", safe_meta)
        elif event.event_type == "call_state":
            self.set_device_state("call_state", safe_meta)
        elif event.event_type == "foreground_app":
            self.set_device_state("foreground_app", {"package": event.source, **safe_meta})
        elif event.event_type == "calendar_sync":
            items = safe_meta.get("events")
            if isinstance(items, list):
                self.replace_calendar_events(items)
        elif event.event_type == "calendar_event":
            self.upsert_calendar_event(
                event_id=str(safe_meta.get("event_id") or f"evt_{int(event.timestamp)}"),
                title=safe_title or "Calendar event",
                start_ts=float(safe_meta.get("start_ts") or event.timestamp),
                end_ts=float(safe_meta.get("end_ts") or (event.timestamp + 1800)),
                location=str(safe_meta.get("location") or ""),
                notes=safe_body,
            )

        return event.model_copy(update={"title": safe_title, "body": safe_body, "metadata": safe_meta})

    def upsert_calendar_event(
        self,
        *,
        event_id: str,
        title: str,
        start_ts: float,
        end_ts: float,
        location: str = "",
        notes: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO calendar_events (event_id, title, start_ts, end_ts, location, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                    title=excluded.title,
                    start_ts=excluded.start_ts,
                    end_ts=excluded.end_ts,
                    location=excluded.location,
                    notes=excluded.notes
                """,
                (
                    event_id,
                    PIIGuard.redact(title),
                    start_ts,
                    end_ts,
                    PIIGuard.redact(location),
                    PIIGuard.redact(notes),
                ),
            )
            self._conn.commit()

    def replace_calendar_events(self, events: list[dict[str, Any]]) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM calendar_events")
            for idx, item in enumerate(events[:100]):
                if not isinstance(item, dict):
                    continue
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO calendar_events (event_id, title, start_ts, end_ts, location, notes)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(item.get("event_id") or f"cal_{idx}"),
                        PIIGuard.redact(str(item.get("title") or "Event")),
                        float(item.get("start_ts") or 0),
                        float(item.get("end_ts") or 0),
                        PIIGuard.redact(str(item.get("location") or "")),
                        PIIGuard.redact(str(item.get("notes") or "")),
                    ),
                )
            self._conn.commit()

    def get_upcoming_calendar(self, *, hours: float = 24.0, now: float | None = None) -> list[dict[str, Any]]:
        ts = now if now is not None else time.time()
        window_end = ts + (hours * 3600)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT event_id, title, start_ts, end_ts, location, notes
                FROM calendar_events
                WHERE end_ts >= ? AND start_ts <= ?
                ORDER BY start_ts ASC
                LIMIT 20
                """,
                (ts, window_end),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_recent_events(self, *, limit: int = 20, event_type: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if event_type:
                rows = self._conn.execute(
                    """
                    SELECT event_type, source, title, body, metadata_json, timestamp
                    FROM os_events WHERE event_type = ?
                    ORDER BY timestamp DESC LIMIT ?
                    """,
                    (event_type, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT event_type, source, title, body, metadata_json, timestamp
                    FROM os_events ORDER BY timestamp DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            result.append(item)
        return result

    def set_device_state(self, key: str, value: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO device_state (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json=excluded.value_json,
                    updated_at=excluded.updated_at
                """,
                (key, json.dumps(self._redact_dict(value)), time.time()),
            )
            self._conn.commit()

    def get_device_state(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM device_state").fetchall()
        return {row["key"]: json.loads(row["value_json"]) for row in rows}

    def set_preference(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO user_preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value=excluded.value,
                    updated_at=excluded.updated_at
                """,
                (key.strip().lower(), PIIGuard.redact(value), time.time()),
            )
            self._conn.commit()

    def get_preferences(self) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM user_preferences").fetchall()
        return {row["key"]: row["value"] for row in rows}

    def save_insight(self, insight: ProactiveInsight, status: str = "pending") -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO insights (
                    insight_id, event_type, urgency, autonomy_level, spoken_brief,
                    reason, is_scam_warning, is_payment, suppressed, suppression_reason,
                    suggested_action_json, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    insight.insight_id,
                    insight.event_type,
                    insight.urgency,
                    insight.autonomy_level,
                    PIIGuard.redact(insight.spoken_brief),
                    PIIGuard.redact(insight.reason),
                    int(insight.is_scam_warning),
                    int(insight.is_payment),
                    int(insight.suppressed),
                    insight.suppression_reason,
                    insight.suggested_action.model_dump_json(),
                    status,
                    insight.created_at,
                ),
            )
            self._conn.commit()

    def update_insight_status(self, insight_id: str, status: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE insights SET status = ? WHERE insight_id = ?",
                (status, insight_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_insight(self, insight_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM insights WHERE insight_id = ?",
                (insight_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_insight_dict(row)

    def get_insights(self, *, limit: int = 30, urgency: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if urgency:
            clauses.append("urgency = ?")
            params.append(urgency)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)

        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM insights {where} ORDER BY created_at DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [self._row_to_insight_dict(r) for r in rows]

    def record_audit(self, category: str, summary: str, risk_level: str, outcome: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO audit_log (category, summary, risk_level, outcome, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (category, PIIGuard.redact(summary), risk_level, PIIGuard.redact(outcome), time.time()),
            )
            self._conn.commit()

    def build_context_snapshot(self, *, now: float | None = None) -> dict[str, Any]:
        """Compact, PII-safe snapshot used by InsightEngine and IntentCompiler."""
        return {
            "device_state": self.get_device_state(),
            "upcoming_calendar": self.get_upcoming_calendar(hours=24.0, now=now),
            "recent_events": self.get_recent_events(limit=10),
            "user_preferences": self.get_preferences(),
        }

    @staticmethod
    def _row_to_insight_dict(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["is_scam_warning"] = bool(item["is_scam_warning"])
        item["is_payment"] = bool(item["is_payment"])
        item["suppressed"] = bool(item["suppressed"])
        item["suggested_action"] = json.loads(item.pop("suggested_action_json") or "{}")
        return item

    @classmethod
    def _redact_dict(cls, data: dict[str, Any]) -> dict[str, Any]:
        safe: dict[str, Any] = {}
        for k, v in data.items():
            if isinstance(v, str):
                safe[k] = PIIGuard.redact(v)
            elif isinstance(v, dict):
                safe[k] = cls._redact_dict(v)
            elif isinstance(v, list):
                safe[k] = [
                    cls._redact_dict(i)
                    if isinstance(i, dict)
                    else (PIIGuard.redact(i) if isinstance(i, str) else i)
                    for i in v
                ]
            else:
                safe[k] = v
        return safe
