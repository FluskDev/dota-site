import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS match_cache (
    match_id   INTEGER PRIMARY KEY,
    payload    TEXT    NOT NULL,
    fetched_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS profile_cache (
    account_id  INTEGER PRIMARY KEY,
    payload     TEXT    NOT NULL,
    computed_at INTEGER NOT NULL
);
"""


class Store:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self._ensure_schema()

    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(SCHEMA)
                conn.commit()
            finally:
                conn.close()

    def get_match(self, match_id):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT payload FROM match_cache WHERE match_id = ?", (int(match_id),)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        return json.loads(row["payload"])

    def put_match(self, match_id, payload):
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        now = int(time.time())
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO match_cache (match_id, payload, fetched_at) "
                    "VALUES (?, ?, ?) "
                    "ON CONFLICT(match_id) DO UPDATE SET "
                    "payload = excluded.payload, fetched_at = excluded.fetched_at",
                    (int(match_id), text, now),
                )
                conn.commit()
            finally:
                conn.close()

    def get_fresh_profile(self, account_id, ttl_seconds):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT payload, computed_at FROM profile_cache WHERE account_id = ?",
                (int(account_id),),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        if int(time.time()) - int(row["computed_at"]) >= int(ttl_seconds):
            return None
        return json.loads(row["payload"])

    def put_profile(self, account_id, payload):
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        now = int(time.time())
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO profile_cache (account_id, payload, computed_at) "
                    "VALUES (?, ?, ?) "
                    "ON CONFLICT(account_id) DO UPDATE SET "
                    "payload = excluded.payload, computed_at = excluded.computed_at",
                    (int(account_id), text, now),
                )
                conn.commit()
            finally:
                conn.close()
