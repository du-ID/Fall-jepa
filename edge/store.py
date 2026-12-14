from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class EventStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    created_at INTEGER NOT NULL, clip_status TEXT NOT NULL,
                    clip_path TEXT, object_key TEXT, media_synced INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS pending_messages (
                    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id TEXT UNIQUE NOT NULL, envelope TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS receipts (
                    request_id TEXT PRIMARY KEY, envelope TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS relay_events (
                    relay_url TEXT NOT NULL, event_id TEXT NOT NULL,
                    clip_status TEXT NOT NULL, clip_sent INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(relay_url, event_id)
                );
                CREATE TABLE IF NOT EXISTS event_seen (
                    operator TEXT NOT NULL, event_id TEXT NOT NULL,
                    PRIMARY KEY(operator, event_id)
                );
                CREATE TABLE IF NOT EXISTS activity (
                    id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL, operator TEXT NOT NULL,
                    operation TEXT NOT NULL, message TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS events_time ON events(created_at);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _outbox(db, message):
        db.execute("INSERT OR IGNORE INTO pending_messages(message_id,envelope) VALUES (?,?)",
                   (message["message_id"], json.dumps(message, ensure_ascii=False)))

    def record_event(self, message, clip_status="recording"):
        event = message["payload"]
        with self.connect() as db:
            db.execute("INSERT INTO events(event_id,payload,created_at,clip_status) VALUES (?,?,?,?)",
                       (event["event_id"], json.dumps(event), event["created_at"], clip_status))
            self._outbox(db, message)

    def command_receipt(self, request_id):
        with self.connect() as db:
            row = db.execute("SELECT envelope FROM receipts WHERE request_id=?", (request_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def queue_result(self, request_id, message):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?)", (request_id, json.dumps(message)))
            self._outbox(db, message)

    def save_command_receipt(self, request_id, message):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?)", (request_id, json.dumps(message)))

    def pending_relay_events(self, relay_url, limit=20):
        with self.connect() as db:
            rows = db.execute("""
                SELECT e.payload, e.clip_status FROM events e
                LEFT JOIN relay_events r ON r.relay_url=? AND r.event_id=e.event_id
                WHERE r.event_id IS NULL OR r.clip_status != e.clip_status
                ORDER BY e.created_at, e.event_id LIMIT ?
            """, (relay_url, limit)).fetchall()
        return [{**json.loads(row["payload"]), "clip_status": row["clip_status"]} for row in rows]

    def acknowledge_relay_event(self, relay_url, event_id, clip_status):
        with self.connect() as db:
            db.execute("""
                INSERT INTO relay_events(relay_url,event_id,clip_status) VALUES (?,?,?)
                ON CONFLICT(relay_url,event_id) DO UPDATE SET clip_status=excluded.clip_status
            """, (relay_url, event_id, clip_status))

    def pending_relay_clips(self, relay_url, limit=5):
        with self.connect() as db:
            rows = db.execute("""
                SELECT e.event_id, e.clip_path FROM relay_events r
                JOIN events e ON e.event_id=r.event_id
                WHERE r.relay_url=? AND r.clip_sent=0 AND r.clip_status=e.clip_status AND e.clip_path IS NOT NULL
                ORDER BY e.created_at, e.event_id LIMIT ?
            """, (relay_url, limit)).fetchall()
        return [dict(row) for row in rows]

    def acknowledge_relay_clip(self, relay_url, event_id):
        with self.connect() as db:
            db.execute("UPDATE relay_events SET clip_sent=1 WHERE relay_url=? AND event_id=?", (relay_url, event_id))

    def pending_messages(self, limit=20):
        with self.connect() as db:
            rows = db.execute("SELECT envelope FROM pending_messages ORDER BY ordinal LIMIT ?", (limit,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def acknowledge_message(self, message_id):
        with self.connect() as db:
            db.execute("DELETE FROM pending_messages WHERE message_id=?", (message_id,))

    def pending_count(self):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM pending_messages").fetchone()[0]

    def recover_recordings(self):
        with self.connect() as db:
            db.execute("UPDATE events SET clip_status='interrupted' WHERE clip_status='recording'")

    def set_clip(self, event_id, status, path=None):
        with self.connect() as db:
            db.execute("UPDATE events SET clip_status=?,clip_path=? WHERE event_id=?",
                       (status, str(path) if path else None, event_id))

    def pending_media(self, limit=5):
        with self.connect() as db:
            rows = db.execute("""
                SELECT event_id, clip_path, object_key FROM events
                WHERE clip_path IS NOT NULL AND media_synced=0 ORDER BY created_at LIMIT ?
            """, (limit,)).fetchall()
        return [dict(row) for row in rows]

    def set_media(self, event_id, object_key, synced):
        with self.connect() as db:
            db.execute("UPDATE events SET object_key=?,media_synced=? WHERE event_id=?",
                       (object_key, int(synced), event_id))

    def recent(self, limit=100):
        with self.connect() as db:
            rows = db.execute("""
                SELECT payload,clip_status,clip_path,object_key FROM events
                ORDER BY created_at DESC LIMIT ?
            """, (limit,)).fetchall()
        return [{**json.loads(row["payload"]), "clip_status": row["clip_status"],
                 "clip_path": row["clip_path"], "object_key": row["object_key"]} for row in rows]

    def query(self, *, search="", clip="", start=0, end=2**63-1, order="recent", limit=25, offset=0, operator=None):
        ordering = {"recent": "created_at DESC", "oldest": "created_at ASC", "risk": "json_extract(payload,'$.risk') DESC"}
        where = ["created_at >= ?", "created_at < ?"]
        args = [start, end]
        if search:
            where.append("instr(lower(payload), ?) > 0")
            args.append(search.casefold())
        if clip:
            where.append("clip_status = ?")
            args.append(clip)
        filter_sql = " AND ".join(where)
        with self.connect() as db:
            total = db.execute(f"SELECT COUNT(*) FROM events WHERE {filter_sql}", args).fetchone()[0]
            rows = db.execute(f"""
                SELECT payload,clip_status,clip_path,object_key,media_synced,
                    EXISTS(SELECT 1 FROM event_seen s WHERE s.event_id=events.event_id AND operator=?) AS seen
                FROM events WHERE {filter_sql}
                ORDER BY {ordering[order]}, event_id LIMIT ? OFFSET ?
            """, [operator, *args, limit, offset]).fetchall()
        records = [{**json.loads(row["payload"]), **{key: row[key] for key in row.keys() if key != "payload"}} for row in rows]
        return records, total

    def mark_seen(self, operator, event_id=None):
        with self.connect() as db:
            if event_id:
                db.execute("INSERT OR IGNORE INTO event_seen VALUES (?,?)", (operator, event_id))
            else:
                db.execute("INSERT OR IGNORE INTO event_seen SELECT ?,event_id FROM events", (operator,))

    def mark_unread(self, operator, event_id):
        with self.connect() as db:
            db.execute("DELETE FROM event_seen WHERE operator=? AND event_id=?", (operator, event_id))

    def unread(self, operator):
        with self.connect() as db:
            return db.execute("""
                SELECT COUNT(*) FROM events e WHERE NOT EXISTS(
                    SELECT 1 FROM event_seen s WHERE s.event_id=e.event_id AND s.operator=?
                )
            """, (operator,)).fetchone()[0]

    def record_activity(self, operator, operation, message):
        import time
        with self.connect() as db:
            db.execute("INSERT INTO activity(created_at,operator,operation,message) VALUES (?,?,?,?)",
                       (time.time_ns() // 1_000_000, operator, operation, message))

    def activities(self, search="", *, start=0, end=2**63-1, operation=""):
        with self.connect() as db:
            rows = db.execute("""
                SELECT created_at,operator,operation,message FROM activity
                WHERE created_at >= ? AND created_at < ?
                  AND (operation = ? OR ? = '')
                  AND instr(lower(operator || ' ' || operation || ' ' || message), ?) > 0
                ORDER BY id DESC LIMIT 500
            """, (start, end, operation, operation, search.casefold())).fetchall()
        return [dict(row) for row in rows]

    def daily_summary(self, start, end):
        with self.connect() as db:
            rows = db.execute("""
                SELECT date(created_at / 1000, 'unixepoch', 'localtime') AS day, COUNT(*) AS events,
                    SUM(clip_path IS NOT NULL) AS recorded, SUM(media_synced) AS synced
                FROM events WHERE created_at >= ? AND created_at < ? GROUP BY day ORDER BY day
            """, (start, end)).fetchall()
        return [dict(row) for row in rows]
