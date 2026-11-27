"""Thin, portable database layer (PostgreSQL in production, SQLite locally/tests).

Rules (see ADR-017):
- Write SQL with `?` placeholders; they are converted to `%s` for PostgreSQL.
- Never put a literal `%` in SQL text; pass LIKE patterns as parameters.
- JSON is stored as TEXT (use `dumps`/`loads`), booleans as INTEGER 0/1,
  timestamps as ISO-8601 UTC TEXT, depths as canonical decimal TEXT.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  password_hash TEXT NOT NULL, is_admin INTEGER NOT NULL DEFAULT 0,
  user_type TEXT NOT NULL DEFAULT 'user', active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT, location TEXT,
  created_by TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS project_members (
  project_id TEXT NOT NULL, user_id TEXT NOT NULL, role TEXT NOT NULL,
  PRIMARY KEY (project_id, user_id));
CREATE TABLE IF NOT EXISTS project_activity_members (
  project_id TEXT NOT NULL, activity_id TEXT NOT NULL, user_id TEXT NOT NULL,
  PRIMARY KEY (project_id, activity_id, user_id));
CREATE TABLE IF NOT EXISTS project_activities (
  project_id TEXT NOT NULL, activity_id TEXT NOT NULL,
  PRIMARY KEY (project_id, activity_id));
CREATE TABLE IF NOT EXISTS lists (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT, category TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS list_values (
  id TEXT PRIMARY KEY, list_id TEXT NOT NULL, value TEXT NOT NULL, description TEXT,
  colour TEXT, active INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS headers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, category TEXT, description TEXT,
  fields TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS table_defs (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, label TEXT NOT NULL, category TEXT,
  description TEXT, rule_type TEXT NOT NULL, special_type TEXT NOT NULL DEFAULT 'none',
  allow_gaps INTEGER NOT NULL DEFAULT 0, allow_overlaps INTEGER NOT NULL DEFAULT 0,
  allow_duplicates INTEGER NOT NULL DEFAULT 0, overlap_policy TEXT NOT NULL DEFAULT 'error',
  columns TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activities (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, category TEXT, description TEXT,
  type TEXT NOT NULL DEFAULT 'drillhole', target_depth TEXT, header_id TEXT,
  table_ids TEXT NOT NULL, auto_increment INTEGER NOT NULL DEFAULT 1,
  prefix TEXT NOT NULL DEFAULT 'MX', next_number INTEGER NOT NULL DEFAULT 0,
  negative_dip_down INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS holes (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, activity_id TEXT NOT NULL,
  hole_number TEXT NOT NULL, status TEXT NOT NULL, state TEXT NOT NULL,
  header_values TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  created_by TEXT, created_at TEXT NOT NULL, updated_by TEXT, updated_at TEXT NOT NULL,
  UNIQUE (project_id, activity_id, hole_number));
CREATE TABLE IF NOT EXISTS table_rows (
  id TEXT PRIMARY KEY, hole_id TEXT NOT NULL, table_id TEXT NOT NULL,
  depth_from TEXT, depth_to TEXT, vals TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  created_by TEXT, created_at TEXT NOT NULL, updated_by TEXT, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_rows_hole_table ON table_rows (hole_id, table_id);
CREATE TABLE IF NOT EXISTS files (
  id TEXT PRIMARY KEY, hole_id TEXT, field_id TEXT, filename TEXT NOT NULL,
  mime TEXT, size INTEGER NOT NULL, sha256 TEXT NOT NULL, data {BLOB},
  expired INTEGER NOT NULL DEFAULT 0, created_by TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL, project_id TEXT,
  status TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0, params TEXT NOT NULL,
  idempotency_key TEXT UNIQUE, output_file_id TEXT, log_file_id TEXT, error_summary TEXT,
  attempts INTEGER NOT NULL DEFAULT 0, created_by TEXT, created_at TEXT NOT NULL,
  started_at TEXT, finished_at TEXT, expires_at TEXT);
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY, actor_id TEXT, actor_name TEXT, verb TEXT NOT NULL,
  description TEXT NOT NULL, project_id TEXT, hole_id TEXT, target_path TEXT,
  job_id TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_events_created ON events (created_at);
CREATE TABLE IF NOT EXISTS export_templates (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL, code TEXT, description TEXT,
  shared INTEGER NOT NULL DEFAULT 1, quoting TEXT NOT NULL DEFAULT 'minimal', date_format TEXT NOT NULL DEFAULT 'iso',
  include_files INTEGER NOT NULL DEFAULT 0, files TEXT NOT NULL DEFAULT '[]', created_by TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feedback (
  id TEXT PRIMARY KEY, user_id TEXT, user_name TEXT, text TEXT NOT NULL, page TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS result_status_history (
  id TEXT PRIMARY KEY, result_id TEXT NOT NULL, dispatch_id TEXT NOT NULL, old_status TEXT, new_status TEXT NOT NULL,
  reason TEXT NOT NULL, changed_by TEXT, changed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grids (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, code TEXT, proj4 TEXT, geographic INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hole_coordinates (
  hole_id TEXT PRIMARY KEY, grid_id TEXT, x TEXT, y TEXT, z TEXT, updated_by TEXT, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS striplog_layouts (
  activity_id TEXT PRIMARY KEY, layout TEXT NOT NULL, updated_by TEXT, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS analytes (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT, unit TEXT NOT NULL, lower_dl TEXT, upper_dl TEXT,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lab_services (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, laboratory TEXT, service_type TEXT NOT NULL,
  description TEXT, analyte_ids TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS crms (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, supplier TEXT,
  certified TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS workflows (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT, service_ids TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dispatches (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, number TEXT NOT NULL, workflow_id TEXT NOT NULL,
  laboratory TEXT, notes TEXT, status TEXT NOT NULL, created_by TEXT, created_at TEXT NOT NULL,
  dispatched_at TEXT, released_at TEXT);
CREATE TABLE IF NOT EXISTS dispatch_samples (
  id TEXT PRIMARY KEY, dispatch_id TEXT NOT NULL, sample_id TEXT NOT NULL, hole_id TEXT, row_id TEXT,
  depth_from TEXT, depth_to TEXT, sample_type TEXT, crm_code TEXT, parent_sample TEXT);
CREATE INDEX IF NOT EXISTS ix_dsamples ON dispatch_samples (dispatch_id);
CREATE TABLE IF NOT EXISTS certificates (
  id TEXT PRIMARY KEY, dispatch_id TEXT NOT NULL, version INTEGER NOT NULL, filename TEXT, file_id TEXT,
  created_by TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS results (
  id TEXT PRIMARY KEY, dispatch_id TEXT NOT NULL, certificate_id TEXT NOT NULL, sample_id TEXT NOT NULL,
  analyte_id TEXT NOT NULL, raw TEXT, value TEXT, status TEXT NOT NULL, reason TEXT, is_current INTEGER NOT NULL DEFAULT 1,
  released INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_results_dispatch ON results (dispatch_id);
CREATE TABLE IF NOT EXISTS validation_rules (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT, scope TEXT NOT NULL, target_id TEXT NOT NULL,
  formula TEXT NOT NULL, severity TEXT NOT NULL, message TEXT, field TEXT, active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS project_pins (
  user_id TEXT NOT NULL, project_id TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (user_id, project_id));
CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT, project_id TEXT NOT NULL, activity_id TEXT NOT NULL,
  source TEXT NOT NULL, columns TEXT NOT NULL DEFAULT '[]', filter_formula TEXT, group_by TEXT, aggregates TEXT NOT NULL DEFAULT '[]',
  created_by TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity_groups (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS group_members (group_id TEXT NOT NULL, user_id TEXT NOT NULL, PRIMARY KEY (group_id, user_id));
CREATE TABLE IF NOT EXISTS table_groups (
  table_id TEXT NOT NULL, group_id TEXT NOT NULL, access TEXT NOT NULL, PRIMARY KEY (table_id, group_id));
CREATE TABLE IF NOT EXISTS api_tokens (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, prefix TEXT NOT NULL,
  created_at TEXT NOT NULL, last_used_at TEXT, revoked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS categories (name TEXT PRIMARY KEY, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS posts (
  id TEXT PRIMARY KEY, author_id TEXT NOT NULL, body TEXT NOT NULL, parent_id TEXT,
  project_id TEXT, hole_id TEXT, visibility TEXT NOT NULL DEFAULT 'everyone',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_posts_created ON posts (created_at);
CREATE TABLE IF NOT EXISTS post_viewers (post_id TEXT NOT NULL, user_id TEXT NOT NULL, PRIMARY KEY (post_id, user_id));
CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS ai_log (
  id TEXT PRIMARY KEY, user_id TEXT, question TEXT NOT NULL, answer TEXT, steps TEXT, ms INTEGER,
  ok INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS row_history (
  id TEXT PRIMARY KEY, entity TEXT NOT NULL, entity_id TEXT NOT NULL,
  before_json TEXT, after_json TEXT, changed_by TEXT, changed_at TEXT NOT NULL);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_id() -> str:
    return str(uuid.uuid4())


def dumps(v: Any) -> str:
    return json.dumps(v, separators=(",", ":"), default=str)


def loads(v: Any, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    return json.loads(v)


class Database:
    def __init__(self, url: str):
        self.url = url
        self.is_pg = url.startswith("postgres")
        self._lock = threading.Lock()

    # ---- connections -------------------------------------------------
    def connect(self):
        if self.is_pg:
            import psycopg  # imported lazily so SQLite works without it
            from psycopg.rows import dict_row

            return psycopg.connect(self.url, row_factory=dict_row)
        path = self.url.replace("sqlite:///", "", 1)
        if path != ":memory:" and os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=OFF")
        return conn

    def init_schema(self) -> None:
        ddl = _SCHEMA.replace("{BLOB}", "BYTEA" if self.is_pg else "BLOB")
        conn = self.connect()
        try:
            cur = conn.cursor()
            for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
                cur.execute(stmt)
            conn.commit()
            # additive column migrations (idempotent): (table, column, type)
            for table, col, typ in _COLUMNS:
                if not self._has_column(cur, table, col):
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            conn.commit()
            # BR-HOLE-01 race guard: two concurrent "New" clicks can't both take the same number.
            # Best effort: skipped (logged) if legacy data already holds duplicates.
            try:
                cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_holes_number ON holes (project_id, activity_id, LOWER(hole_number))")
                conn.commit()
            except Exception as e:  # noqa: BLE001
                conn.rollback()
                import logging
                logging.getLogger(__name__).warning("unique hole-number index not created: %s", e)
        finally:
            conn.close()


_COLUMNS = [
    ("activities", "sampling", "TEXT"),
    ("projects", "thumbnail_file_id", "TEXT"),
    ("projects", "boundaries", "TEXT"),
    ("users", "subscription_period", "TEXT"),
    ("users", "expires_at", "TEXT"),
    ("table_defs", "link_lithology", "INTEGER"),
    ("table_defs", "determines_depth", "INTEGER"),
    ("export_templates", "encoding", "TEXT"),
    ("export_templates", "options", "TEXT"),
    ("holes", "assigned_to", "TEXT"),
    ("users", "notifications_seen_at", "TEXT"),
    ("posts", "edited", "INTEGER NOT NULL DEFAULT 0"),
    ("workflows", "header_id", "TEXT"),
    ("dispatches", "header_values", "TEXT"),
    ("users", "token_version", "INTEGER NOT NULL DEFAULT 0"),
]


def _has_column_impl(db, cur, table: str, col: str) -> bool:
    if db.is_pg:
        cur.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s", (table, col))
        return cur.fetchone() is not None
    cur.execute(f"PRAGMA table_info({table})")
    return any((r[1] if not isinstance(r, dict) else r["name"]) == col for r in cur.fetchall())


Database._has_column = lambda self, cur, table, col: _has_column_impl(self, cur, table, col)


class Session:
    """One connection + transaction. Use `commit()`/`rollback()` explicitly."""

    def __init__(self, db: Database):
        self.db = db
        self.conn = db.connect()

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.db.is_pg else sql

    def _prep(self, params: Iterable[Any]) -> tuple:
        out = []
        for p in params:
            if isinstance(p, bool):
                out.append(1 if p else 0)
            else:
                out.append(p)
        return tuple(out)

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), self._prep(params))
        return cur.rowcount

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), self._prep(params))
        rows = cur.fetchall()
        return [dict(r) for r in rows]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def insert(self, table: str, data: dict) -> None:
        cols = list(data.keys())
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"
        self.execute(sql, [data[c] for c in cols])

    def update(self, table: str, id_: str, data: dict) -> int:
        sets = ", ".join(f"{c} = ?" for c in data)
        return self.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*data.values(), id_])

    def commit(self) -> None:
        self.conn.commit()

    def rollback(self) -> None:
        self.conn.rollback()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # pragma: no cover
            pass


def blob(v: Any) -> bytes:
    """Normalise BLOB/BYTEA values (memoryview in psycopg) to bytes."""
    if v is None:
        return b""
    if isinstance(v, memoryview):
        return v.tobytes()
    return bytes(v)
