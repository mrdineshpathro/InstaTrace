"""SQLite persistence: scan history, URLs, sources, queries and imports.

The schema is intentionally SQLite-only and portable so the tool runs on Kali
Linux, Termux and any desktop Python. Writes are serialised with a lock so
concurrent async tasks cannot interleave statements.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import __version__
from .models import (
    DiscoveredURL,
    ImportResult,
    ProfileInfo,
    ScanSummary,
    isoformat,
    utcnow,
)

SCHEMA_VERSION = 2

VERIFICATION_RANK = {"confirmed": 3, "probable": 2, "unverified": 1}

_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    username_lower TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    engine TEXT DEFAULT '',
    depth TEXT DEFAULT 'standard',
    modules TEXT DEFAULT '',
    results_dir TEXT DEFAULT '',
    report_path TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    tool_version TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_scans_user ON scans(username_lower, id DESC);
CREATE INDEX IF NOT EXISTS idx_scans_status ON scans(status);

CREATE TABLE IF NOT EXISTS urls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    username_lower TEXT NOT NULL,
    url TEXT NOT NULL,
    normalized_url TEXT NOT NULL,
    category TEXT NOT NULL,
    origin TEXT NOT NULL,
    module TEXT DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.0,
    verification TEXT NOT NULL DEFAULT 'unverified',
    owner_username TEXT,
    shortcode TEXT,
    source_type TEXT,
    source_url TEXT,
    query TEXT,
    engine TEXT,
    title TEXT,
    snippet TEXT,
    status TEXT NOT NULL DEFAULT 'unknown',
    http_status INTEGER,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    notes TEXT DEFAULT '',
    UNIQUE(username_lower, normalized_url, origin)
);
CREATE INDEX IF NOT EXISTS idx_urls_user ON urls(username_lower, category);
CREATE INDEX IF NOT EXISTS idx_urls_origin ON urls(username_lower, origin);

CREATE TABLE IF NOT EXISTS scan_urls (
    scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    url_id INTEGER NOT NULL REFERENCES urls(id) ON DELETE CASCADE,
    seen_at TEXT NOT NULL,
    query TEXT,
    engine TEXT,
    PRIMARY KEY (scan_id, url_id)
);
CREATE INDEX IF NOT EXISTS idx_scan_urls_url ON scan_urls(url_id);

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url_id INTEGER NOT NULL REFERENCES urls(id) ON DELETE CASCADE,
    source_type TEXT,
    source_url TEXT,
    query TEXT,
    engine TEXT,
    title TEXT,
    snippet TEXT,
    seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sources_url ON sources(url_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_unique
    ON sources(url_id, IFNULL(source_url, ''), IFNULL(query, ''), IFNULL(engine, ''));

CREATE TABLE IF NOT EXISTS queries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    engine TEXT DEFAULT '',
    module TEXT DEFAULT '',
    query TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    result_count INTEGER DEFAULT 0,
    error TEXT DEFAULT '',
    executed_at TEXT NOT NULL,
    UNIQUE(scan_id, engine, query)
);
CREATE INDEX IF NOT EXISTS idx_queries_scan ON queries(scan_id);

CREATE TABLE IF NOT EXISTS imported_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username_lower TEXT NOT NULL,
    url TEXT NOT NULL,
    normalized_url TEXT NOT NULL,
    comment_text TEXT DEFAULT '',
    timestamp TEXT DEFAULT '',
    source_file TEXT DEFAULT '',
    imported_at TEXT NOT NULL,
    UNIQUE(username_lower, normalized_url, comment_text, timestamp)
);
CREATE INDEX IF NOT EXISTS idx_imported_comments_user ON imported_comments(username_lower);

CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT DEFAULT '',
    username_lower TEXT DEFAULT '',
    source_file TEXT DEFAULT '',
    export_type TEXT DEFAULT '',
    likes INTEGER DEFAULT 0,
    comments INTEGER DEFAULT 0,
    skipped INTEGER DEFAULT 0,
    warnings TEXT DEFAULT '',
    imported_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id INTEGER,
    username TEXT NOT NULL,
    username_lower TEXT NOT NULL,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_profiles_user ON profiles(username_lower, id DESC);

CREATE TABLE IF NOT EXISTS ai_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed',
    summary TEXT DEFAULT '',
    error TEXT DEFAULT '',
    source_count INTEGER DEFAULT 0,
    item_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    payload TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_ai_analyses_scan ON ai_analyses(scan_id, id DESC);

CREATE TABLE IF NOT EXISTS ai_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id INTEGER NOT NULL REFERENCES ai_analyses(id) ON DELETE CASCADE,
    scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    url_id INTEGER,
    source_url TEXT NOT NULL,
    url TEXT DEFAULT '',
    category TEXT DEFAULT 'other',
    original_category TEXT DEFAULT '',
    verification TEXT DEFAULT 'unverified',
    false_positive INTEGER NOT NULL DEFAULT 0,
    duplicate_of TEXT,
    confidence REAL DEFAULT 0.0,
    reason TEXT DEFAULT '',
    model TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_findings_analysis ON ai_findings(analysis_id);
CREATE INDEX IF NOT EXISTS idx_ai_findings_scan ON ai_findings(scan_id, url_id);

CREATE TABLE IF NOT EXISTS ai_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id INTEGER NOT NULL REFERENCES ai_analyses(id) ON DELETE CASCADE,
    scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT DEFAULT '',
    source_urls TEXT DEFAULT '[]',
    model TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_notes_analysis ON ai_notes(analysis_id);
CREATE INDEX IF NOT EXISTS idx_ai_notes_scan ON ai_notes(scan_id);

CREATE TABLE IF NOT EXISTS ai_queries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    answer TEXT DEFAULT '',
    model TEXT DEFAULT '',
    source_urls TEXT DEFAULT '[]',
    confidence TEXT DEFAULT '',
    error TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_queries_scan ON ai_queries(scan_id, id DESC);

CREATE TABLE IF NOT EXISTS ai_dork_suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username_lower TEXT NOT NULL,
    query TEXT NOT NULL,
    rationale TEXT DEFAULT '',
    model TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(username_lower, query)
);
CREATE INDEX IF NOT EXISTS idx_ai_dorks_user ON ai_dork_suggestions(username_lower, id DESC);
"""


class Database:
    """Thin, explicit SQLite wrapper (no ORM, no hidden magic)."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    # ----------------------------------------------------------- connection
    @property
    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.path), timeout=30.0, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
        return self._conn

    def connect(self) -> Database:
        self.init_schema()
        return self

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.commit()
                finally:
                    self._conn.close()
                    self._conn = None

    def __enter__(self) -> Database:
        return self.connect()

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self.connection
            try:
                yield conn
            except Exception:
                conn.rollback()
                raise
            else:
                conn.commit()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cursor = self.connection.execute(sql, tuple(params))
            self.connection.commit()
            return cursor

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            cursor = self.connection.execute(sql, tuple(params))
            return cursor.fetchall()

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # --------------------------------------------------------------- schema
    def init_schema(self) -> None:
        with self._lock:
            conn = self.connection
            conn.executescript(_SCHEMA)
            conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES('version', ?)",
                (str(SCHEMA_VERSION),),
            )
            conn.commit()

    def schema_version(self) -> int:
        row = self.query_one("SELECT value FROM schema_meta WHERE key='version'")
        try:
            return int(row["value"]) if row else 0
        except (TypeError, ValueError):
            return 0

    # ---------------------------------------------------------------- scans
    def start_scan(
        self,
        username: str,
        *,
        engine: str = "",
        depth: str = "standard",
        modules: Sequence[str] = (),
        results_dir: str = "",
    ) -> int:
        now = isoformat(utcnow())
        cursor = self.execute(
            """
            INSERT INTO scans
                (username, username_lower, started_at, status, engine, depth,
                 modules, results_dir, notes, tool_version)
            VALUES (?, ?, ?, 'running', ?, ?, ?, ?, '', ?)
            """,
            (
                username,
                username.lower(),
                now,
                engine,
                depth,
                ",".join(modules),
                results_dir,
                __version__,
            ),
        )
        return int(cursor.lastrowid or 0)

    def update_scan(self, scan_id: int, **fields: Any) -> None:
        allowed = {
            "status",
            "finished_at",
            "engine",
            "depth",
            "modules",
            "results_dir",
            "report_path",
            "notes",
        }
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key in updates)
        params: list[Any] = list(updates.values())
        params.append(scan_id)
        self.execute(f"UPDATE scans SET {assignments} WHERE id = ?", params)

    def add_scan_note(self, scan_id: int, note: str) -> None:
        row = self.query_one("SELECT notes FROM scans WHERE id = ?", (scan_id,))
        existing = (row["notes"] or "") if row else ""
        notes = "; ".join(part for part in (existing, note) if part)
        self.update_scan(scan_id, notes=notes)

    def finish_scan(self, scan_id: int, status: str = "completed", report_path: str = "") -> None:
        fields: dict[str, Any] = {"status": status, "finished_at": isoformat(utcnow())}
        if report_path:
            fields["report_path"] = report_path
        self.update_scan(scan_id, **fields)

    def get_scan(self, scan_id: int) -> sqlite3.Row | None:
        return self.query_one("SELECT * FROM scans WHERE id = ?", (scan_id,))

    def latest_scan(
        self, username: str | None = None, statuses: Sequence[str] | None = None
    ) -> sqlite3.Row | None:
        sql = "SELECT * FROM scans"
        params: list[Any] = []
        clauses: list[str] = []
        if username:
            clauses.append("username_lower = ?")
            params.append(username.lower())
        if statuses:
            placeholders = ", ".join("?" for _ in statuses)
            clauses.append(f"status IN ({placeholders})")
            params.extend(statuses)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC LIMIT 1"
        return self.query_one(sql, params)

    def previous_scan(
        self,
        username: str,
        exclude_scan_id: int,
        statuses: Sequence[str] = ("completed", "partial"),
    ) -> sqlite3.Row | None:
        """Most recent finished scan for ``username`` other than ``exclude_scan_id``."""
        placeholders = ", ".join("?" for _ in statuses)
        return self.query_one(
            f"""
            SELECT * FROM scans
            WHERE username_lower = ? AND id != ? AND status IN ({placeholders})
            ORDER BY id DESC LIMIT 1
            """,
            [username.lower(), exclude_scan_id, *statuses],
        )

    def find_resumable_scan(self, username: str) -> sqlite3.Row | None:
        return self.latest_scan(username, statuses=("running", "interrupted", "partial", "paused"))

    def set_scan_status(self, scan_id: int, status: str, *, finish: bool = False) -> None:
        """Update only the lifecycle status (used by the web control plane)."""
        fields: dict[str, Any] = {"status": status}
        if finish:
            fields["finished_at"] = isoformat(utcnow())
        self.update_scan(scan_id, **fields)

    def mark_stale_scans(self, username: str | None = None) -> int:
        """Flag scans left ``running`` by a crash as ``interrupted``."""
        sql = "UPDATE scans SET status='interrupted', finished_at=? WHERE status='running'"
        params: list[Any] = [isoformat(utcnow())]
        if username:
            sql += " AND username_lower = ?"
            params.append(username.lower())
        cursor = self.execute(sql, params)
        return cursor.rowcount or 0

    def list_scans(self, limit: int = 20, username: str | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM scans"
        params: list[Any] = []
        if username:
            sql += " WHERE username_lower = ?"
            params.append(username.lower())
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, int(limit)))
        return self.query(sql, params)

    def delete_scan(self, scan_id: int) -> None:
        with self.transaction() as conn:
            conn.execute("DELETE FROM scans WHERE id = ?", (scan_id,))

    # ------------------------------------------------------------- profiles
    def save_profile(self, scan_id: int | None, profile: ProfileInfo) -> None:
        self.execute(
            """
            INSERT INTO profiles (scan_id, username, username_lower, data, fetched_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                scan_id,
                profile.username,
                profile.username.lower(),
                json.dumps(profile.to_dict(), ensure_ascii=False),
                isoformat(profile.fetched_at),
            ),
        )

    def get_profile(
        self, username: str | None = None, scan_id: int | None = None
    ) -> dict[str, Any] | None:
        if scan_id is not None:
            row = self.query_one(
                "SELECT data FROM profiles WHERE scan_id = ? ORDER BY id DESC LIMIT 1", (scan_id,)
            )
        elif username:
            row = self.query_one(
                "SELECT data FROM profiles WHERE username_lower = ? ORDER BY id DESC LIMIT 1",
                (username.lower(),),
            )
        else:
            row = self.query_one("SELECT data FROM profiles ORDER BY id DESC LIMIT 1")
        if not row:
            return None
        try:
            data = json.loads(row["data"])
        except (TypeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    # ----------------------------------------------------------------- urls
    def add_url(self, scan_id: int, username: str, item: DiscoveredURL) -> tuple[int, bool]:
        """Insert or refresh a URL. Returns ``(url_id, created)``."""
        now = isoformat(item.discovered_at or utcnow())
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT id, confidence, verification, title, snippet, status, source_url
                FROM urls WHERE username_lower = ? AND normalized_url = ? AND origin = ?
                """,
                (username.lower(), item.normalized_url, item.origin),
            ).fetchone()
            if row is None:
                cursor = conn.execute(
                    """
                    INSERT INTO urls
                        (username, username_lower, url, normalized_url, category, origin,
                         module, confidence, verification, owner_username, shortcode,
                         source_type, source_url, query, engine, title, snippet, status,
                         http_status, first_seen, last_seen, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        username,
                        username.lower(),
                        item.url,
                        item.normalized_url,
                        item.category,
                        item.origin,
                        item.module,
                        float(item.confidence),
                        item.verification,
                        item.owner_username,
                        item.shortcode,
                        item.source_type,
                        item.source_url,
                        item.query,
                        item.engine,
                        item.title,
                        item.snippet,
                        item.status,
                        item.http_status,
                        now,
                        now,
                        item.notes,
                    ),
                )
                url_id = int(cursor.lastrowid or 0)
                created = True
            else:
                url_id = int(row["id"])
                existing_verification = row["verification"] or "unverified"
                best_verification = (
                    item.verification
                    if VERIFICATION_RANK.get(item.verification, 1)
                    >= VERIFICATION_RANK.get(existing_verification, 1)
                    else existing_verification
                )
                conn.execute(
                    """
                    UPDATE urls SET
                        confidence = MAX(confidence, ?),
                        verification = ?,
                        module = CASE WHEN ? != '' THEN ? ELSE module END,
                        title = COALESCE(NULLIF(title, ''), ?),
                        snippet = COALESCE(NULLIF(snippet, ''), ?),
                        status = CASE WHEN ? != 'unknown' THEN ? ELSE status END,
                        http_status = COALESCE(?, http_status),
                        last_seen = ?
                    WHERE id = ?
                    """,
                    (
                        float(item.confidence),
                        best_verification,
                        item.module,
                        item.module,
                        item.title,
                        item.snippet,
                        item.status,
                        item.status,
                        item.http_status,
                        now,
                        url_id,
                    ),
                )
                created = False

            conn.execute(
                """
                INSERT INTO scan_urls (scan_id, url_id, seen_at, query, engine)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(scan_id, url_id) DO NOTHING
                """,
                (scan_id, url_id, now, item.query, item.engine),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO sources
                    (url_id, source_type, source_url, query, engine, title, snippet, seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    url_id,
                    item.source_type,
                    item.source_url,
                    item.query,
                    item.engine,
                    item.title,
                    item.snippet,
                    now,
                ),
            )
        return url_id, created

    def set_url_status(self, url_id: int, status: str, http_status: int | None = None) -> None:
        self.execute(
            "UPDATE urls SET status = ?, http_status = ?, last_seen = ? WHERE id = ?",
            (status, http_status, isoformat(utcnow()), url_id),
        )

    def update_url_classification(
        self,
        url_id: int,
        *,
        category: str,
        shortcode: str | None,
        owner_username: str | None,
    ) -> None:
        self.execute(
            "UPDATE urls SET category = ?, shortcode = ?, owner_username = ? WHERE id = ?",
            (category, shortcode, owner_username, url_id),
        )

    def _visible_clause(self, scan_id: int, username: str, include_imports: bool) -> tuple[str, list[Any]]:
        """SQL condition selecting every URL visible to a scan (no duplicates)."""
        params: list[Any] = [username.lower()]
        sql = "u.username_lower = ?"
        if include_imports:
            sql += (
                " AND (u.origin LIKE 'import:%'"
                " OR u.id IN (SELECT url_id FROM scan_urls WHERE scan_id = ?))"
            )
            params.append(scan_id)
        else:
            sql += " AND u.id IN (SELECT url_id FROM scan_urls WHERE scan_id = ?)"
            params.append(scan_id)
        return sql, params

    def urls_for_scan(
        self, scan_id: int, username: str, include_imports: bool = True
    ) -> list[dict[str, Any]]:
        condition, params = self._visible_clause(scan_id, username, include_imports)
        sql = f"""
            SELECT u.*,
                   (SELECT su.seen_at FROM scan_urls su
                    WHERE su.url_id = u.id AND su.scan_id = ?
                    ORDER BY su.seen_at LIMIT 1) AS scan_seen_at
            FROM urls u
            WHERE {condition}
            ORDER BY u.category, u.id
        """
        rows = self.query(sql, [scan_id] + params)
        return [dict(row) for row in rows]

    def urls_for_username(self, username: str, include_imports: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT * FROM urls WHERE username_lower = ?"
        params: list[Any] = [username.lower()]
        if not include_imports:
            sql += " AND origin NOT LIKE 'import:%'"
        sql += " ORDER BY category, id"
        return [dict(row) for row in self.query(sql, params)]

    def get_url(self, url_id: int) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM urls WHERE id = ?", (url_id,))
        return dict(row) if row else None

    def find_url(self, username: str, normalized_url: str) -> dict[str, Any] | None:
        row = self.query_one(
            "SELECT * FROM urls WHERE username_lower = ? AND normalized_url = ? LIMIT 1",
            (username.lower(), normalized_url),
        )
        return dict(row) if row else None

    def sources_for_urls(self, url_ids: Sequence[int]) -> dict[int, list[dict[str, Any]]]:
        if not url_ids:
            return {}
        placeholders = ", ".join("?" for _ in url_ids)
        rows = self.query(
            f"""
            SELECT url_id, source_type, source_url, query, engine, title, snippet, seen_at
            FROM sources WHERE url_id IN ({placeholders})
            ORDER BY id
            """,
            list(url_ids),
        )
        grouped: dict[int, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(int(row["url_id"]), []).append(dict(row))
        return grouped

    def _group_count(
        self, column: str, scan_id: int, username: str, include_imports: bool = True
    ) -> dict[str, int]:
        condition, params = self._visible_clause(scan_id, username, include_imports)
        rows = self.query(
            f"SELECT {column} AS key, COUNT(*) AS total FROM urls u "
            f"WHERE {condition} GROUP BY {column}",
            params,
        )
        return {str(row["key"] or ""): int(row["total"]) for row in rows}

    def count_urls(self, scan_id: int, username: str) -> dict[str, int]:
        """Unique URL counts per category (a URL found twice is counted once)."""
        condition, params = self._visible_clause(scan_id, username, True)
        rows = self.query(
            f"SELECT u.category AS key, COUNT(DISTINCT u.normalized_url) AS total "
            f"FROM urls u WHERE {condition} GROUP BY u.category",
            params,
        )
        counts = {str(row["key"]): int(row["total"]) for row in rows}
        total_row = self.query_one(
            f"SELECT COUNT(DISTINCT u.normalized_url) AS total FROM urls u WHERE {condition}",
            params,
        )
        counts["total"] = int(total_row["total"]) if total_row else sum(counts.values())
        return counts

    def verification_counts(self, scan_id: int, username: str) -> dict[str, int]:
        return self._group_count("u.verification", scan_id, username)

    def origin_counts(self, scan_id: int, username: str) -> dict[str, int]:
        return self._group_count("u.origin", scan_id, username)

    def module_counts(self, scan_id: int, username: str) -> dict[str, int]:
        return self._group_count("u.module", scan_id, username)

    def count_imported_comments(self, username: str) -> int:
        row = self.query_one(
            "SELECT COUNT(*) AS total FROM imported_comments WHERE username_lower = ?",
            (username.lower(),),
        )
        return int(row["total"]) if row else 0

    def imported_urls(self, username: str, origin: str) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.query(
                """
                SELECT * FROM urls
                WHERE username_lower = ? AND origin = ?
                ORDER BY id
                """,
                (username.lower(), origin),
            )
        ]

    # -------------------------------------------------------------- queries
    def record_query(
        self,
        scan_id: int,
        *,
        engine: str,
        module: str,
        query: str,
        status: str,
        result_count: int = 0,
        error: str = "",
    ) -> None:
        self.execute(
            """
            INSERT INTO queries
                (scan_id, engine, module, query, status, result_count, error, executed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(scan_id, engine, query) DO UPDATE SET
                module = excluded.module,
                status = excluded.status,
                result_count = excluded.result_count,
                error = excluded.error,
                executed_at = excluded.executed_at
            """,
            (
                scan_id,
                engine,
                module,
                query,
                status,
                int(result_count),
                error,
                isoformat(utcnow()),
            ),
        )

    def queries_for_scan(self, scan_id: int) -> list[dict[str, Any]]:
        rows = self.query("SELECT * FROM queries WHERE scan_id = ? ORDER BY id", (scan_id,))
        return [dict(row) for row in rows]

    def completed_queries(self, scan_id: int) -> set[tuple[str, str]]:
        rows = self.query(
            """
            SELECT engine, query FROM queries
            WHERE scan_id = ? AND status IN ('ok', 'empty', 'manual')
            """,
            (scan_id,),
        )
        return {(str(row["engine"]), str(row["query"])) for row in rows}

    def scan_query_stats(self, scan_id: int) -> dict[str, int]:
        rows = self.query(
            "SELECT status, COUNT(*) AS total FROM queries WHERE scan_id = ? GROUP BY status",
            (scan_id,),
        )
        stats = {str(row["status"]): int(row["total"]) for row in rows}
        stats["total"] = sum(stats.values())
        return stats

    # -------------------------------------------------------------- imports
    def add_imported_comments(
        self,
        username: str,
        entries: Iterable[tuple[str, str, Any, str]],
    ) -> int:
        """Store comment records from an authorized export.

        ``entries`` are ``(url, comment_text, timestamp, source_file)`` tuples.
        Returns the number of newly inserted records.
        """
        inserted = 0
        now = isoformat(utcnow())
        with self.transaction() as conn:
            for url, text, timestamp, source_file in entries:
                normalized = str(url)
                stamp = isoformat(timestamp) if hasattr(timestamp, "tzinfo") else str(timestamp or "")
                cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO imported_comments
                        (username_lower, url, normalized_url, comment_text, timestamp,
                         source_file, imported_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        username.lower(),
                        normalized,
                        normalized,
                        text or "",
                        stamp,
                        str(source_file or ""),
                        now,
                    ),
                )
                inserted += cursor.rowcount or 0
        return inserted

    def imported_comments_for(self, username: str) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.query(
                """
                SELECT * FROM imported_comments
                WHERE username_lower = ?
                ORDER BY timestamp DESC, id DESC
                """,
                (username.lower(),),
            )
        ]

    def record_import(self, username: str, result: ImportResult) -> int:
        cursor = self.execute(
            """
            INSERT INTO imports
                (username, username_lower, source_file, export_type, likes, comments,
                 skipped, warnings, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                username,
                username.lower(),
                result.source,
                result.export_type,
                len(result.likes),
                len(result.comments),
                result.skipped,
                json.dumps(result.warnings, ensure_ascii=False),
                isoformat(utcnow()),
            ),
        )
        return int(cursor.lastrowid or 0)

    def imports_for_user(self, username: str) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.query(
                "SELECT * FROM imports WHERE username_lower = ? ORDER BY id DESC",
                (username.lower(),),
            )
        ]

    def list_imports(self, limit: int = 20) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.query("SELECT * FROM imports ORDER BY id DESC LIMIT ?", (limit,))
        ]

    # ----------------------------------------------------------- AI engine
    def save_ai_analysis(
        self,
        scan_id: int,
        *,
        model: str,
        status: str,
        summary: str,
        payload: dict[str, Any],
        findings: Sequence[dict[str, Any]],
        notes: Sequence[dict[str, Any]],
        error: str = "",
        source_count: int = 0,
    ) -> int:
        """Persist one completed (or partial) local-AI analysis."""
        now = isoformat(utcnow())
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO ai_analyses
                    (scan_id, model, status, summary, error, source_count,
                     item_count, created_at, completed_at, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    scan_id,
                    model,
                    status,
                    summary or "",
                    error or "",
                    int(source_count),
                    len(findings),
                    now,
                    now,
                    json.dumps(payload, ensure_ascii=False, default=str),
                ),
            )
            analysis_id = int(cursor.lastrowid or 0)
            for finding in findings:
                source_url = str(finding.get("source_url") or "").strip()
                if not source_url.startswith(("http://", "https://")):
                    # A finding without a real source is not allowed. Skip rather
                    # than inventing provenance.
                    continue
                conn.execute(
                    """
                    INSERT INTO ai_findings
                        (analysis_id, scan_id, url_id, source_url, url, category,
                         original_category, verification, false_positive, duplicate_of,
                         confidence, reason, model, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        analysis_id,
                        scan_id,
                        finding.get("url_id"),
                        source_url,
                        str(finding.get("url") or ""),
                        str(finding.get("category") or "other"),
                        str(finding.get("original_category") or ""),
                        str(finding.get("verification") or "unverified"),
                        1 if finding.get("false_positive") else 0,
                        finding.get("duplicate_of"),
                        float(finding.get("confidence") or 0.0),
                        str(finding.get("reason") or "")[:500],
                        model,
                        now,
                    ),
                )
            for note in notes:
                if not str(note.get("body") or "").strip():
                    continue
                note_urls = [
                    str(url).strip()
                    for url in (note.get("source_urls") or [])
                    if str(url).strip().startswith(("http://", "https://"))
                ]
                if not note_urls:
                    # Uncited research notes would be unverifiable.
                    continue
                conn.execute(
                    """
                    INSERT INTO ai_notes
                        (analysis_id, scan_id, title, body, source_urls, model, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        analysis_id,
                        scan_id,
                        str(note.get("title") or "Research note")[:200],
                        str(note.get("body") or "")[:4000],
                        json.dumps(note_urls, ensure_ascii=False),
                        model,
                        now,
                    ),
                )
        return analysis_id

    @staticmethod
    def _decode_json(value: Any, fallback: Any) -> Any:
        try:
            parsed = json.loads(value) if isinstance(value, str) else value
        except (TypeError, ValueError):
            return fallback
        return parsed if isinstance(parsed, type(fallback)) else fallback

    def latest_ai_analysis(self, scan_id: int) -> dict[str, Any] | None:
        row = self.query_one(
            "SELECT * FROM ai_analyses WHERE scan_id = ? ORDER BY id DESC LIMIT 1",
            (scan_id,),
        )
        if row is None:
            return None
        payload = self._decode_json(row["payload"], {})
        data = dict(payload) if isinstance(payload, dict) else {}
        data.update(
            {
                "id": int(row["id"]),
                "scan_id": int(row["scan_id"]),
                "model": str(row["model"]),
                "status": str(row["status"]),
                "summary": str(row["summary"] or data.get("summary") or ""),
                "error": str(row["error"] or data.get("error") or ""),
                "source_count": int(row["source_count"] or 0),
                "item_count": int(row["item_count"] or 0),
                "created_at": str(row["created_at"]),
                "completed_at": str(row["completed_at"] or ""),
            }
        )
        findings = self.ai_findings_for(analysis_id=int(row["id"]))
        if findings:
            data["findings"] = findings
        data["notes"] = self.ai_notes_for(analysis_id=int(row["id"]))
        data["queries"] = self.ai_queries_for(scan_id)
        return data

    def ai_analysis(self, analysis_id: int) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM ai_analyses WHERE id = ?", (analysis_id,))
        if row is None:
            return None
        data = self._decode_json(row["payload"], {})
        result = dict(data) if isinstance(data, dict) else {}
        result.update(
            {
                "id": int(row["id"]),
                "scan_id": int(row["scan_id"]),
                "model": str(row["model"]),
                "status": str(row["status"]),
                "summary": str(row["summary"] or ""),
                "error": str(row["error"] or ""),
                "source_count": int(row["source_count"] or 0),
                "item_count": int(row["item_count"] or 0),
                "created_at": str(row["created_at"]),
                "completed_at": str(row["completed_at"] or ""),
                "findings": self.ai_findings_for(analysis_id=analysis_id),
                "notes": self.ai_notes_for(analysis_id=analysis_id),
            }
        )
        return result

    def ai_findings_for(
        self, *, analysis_id: int | None = None, scan_id: int | None = None
    ) -> list[dict[str, Any]]:
        if analysis_id is not None:
            rows = self.query(
                "SELECT * FROM ai_findings WHERE analysis_id = ? ORDER BY id",
                (analysis_id,),
            )
        elif scan_id is not None:
            rows = self.query(
                """SELECT * FROM ai_findings WHERE scan_id = ?
                   AND analysis_id = (SELECT MAX(id) FROM ai_analyses WHERE scan_id = ?)
                   ORDER BY id""",
                (scan_id, scan_id),
            )
        else:
            return []
        items = []
        for row in rows:
            item = dict(row)
            item["false_positive"] = bool(item.get("false_positive"))
            item["confidence"] = float(item.get("confidence") or 0.0)
            items.append(item)
        return items

    def ai_finding_map(self, scan_id: int) -> dict[int, dict[str, Any]]:
        """Latest AI verdicts keyed by base URL id (for the results table)."""
        return {
            int(item["url_id"]): item
            for item in self.ai_findings_for(scan_id=scan_id)
            if item.get("url_id") is not None
        }

    def ai_notes_for(self, *, analysis_id: int | None = None, scan_id: int | None = None) -> list[dict[str, Any]]:
        if analysis_id is not None:
            rows = self.query(
                "SELECT * FROM ai_notes WHERE analysis_id = ? ORDER BY id",
                (analysis_id,),
            )
        elif scan_id is not None:
            rows = self.query(
                """SELECT * FROM ai_notes WHERE scan_id = ?
                   AND analysis_id = (SELECT MAX(id) FROM ai_analyses WHERE scan_id = ?)
                   ORDER BY id""",
                (scan_id, scan_id),
            )
        else:
            return []
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["source_urls"] = self._decode_json(item.get("source_urls"), [])
            items.append(item)
        return items

    def save_ai_query(
        self,
        scan_id: int,
        *,
        question: str,
        answer: str,
        model: str,
        source_urls: Sequence[str],
        confidence: str = "",
        error: str = "",
    ) -> int:
        cursor = self.execute(
            """
            INSERT INTO ai_queries
                (scan_id, question, answer, model, source_urls, confidence, error, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                scan_id,
                question[:1000],
                answer,
                model,
                json.dumps(list(source_urls), ensure_ascii=False),
                confidence,
                error,
                isoformat(utcnow()),
            ),
        )
        return int(cursor.lastrowid or 0)

    def ai_queries_for(self, scan_id: int) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM ai_queries WHERE scan_id = ? ORDER BY id DESC LIMIT 30",
            (scan_id,),
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["source_urls"] = self._decode_json(item.get("source_urls"), [])
            items.append(item)
        return items

    def save_ai_dork_suggestions(
        self, username: str, *, items: Sequence[dict[str, Any]], model: str
    ) -> int:
        saved = 0
        now = isoformat(utcnow())
        with self.transaction() as conn:
            for item in items:
                query = str(item.get("query") or "").strip()
                if not query:
                    continue
                cursor = conn.execute(
                    """
                    INSERT INTO ai_dork_suggestions
                        (username_lower, query, rationale, model, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(username_lower, query) DO UPDATE SET
                        rationale = excluded.rationale,
                        model = excluded.model,
                        created_at = excluded.created_at
                    """,
                    (
                        username.lower(),
                        query[:400],
                        str(item.get("rationale") or "")[:500],
                        model,
                        now,
                    ),
                )
                saved += 1 if cursor.rowcount else 0
        return saved

    def latest_ai_dork_suggestions(self, username: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM ai_dork_suggestions WHERE username_lower = ? ORDER BY id DESC LIMIT ?",
            (username.lower(), limit),
        )
        return [dict(row) for row in rows]

    # ------------------------------------------------------------ summaries
    def scan_summary(self, scan_id: int) -> ScanSummary:
        row = self.get_scan(scan_id)
        if row is None:
            raise KeyError(f"Scan {scan_id} not found")
        username = str(row["username"])
        category_counts = self.count_urls(scan_id, username)
        verification = self.verification_counts(scan_id, username)
        modules = self.module_counts(scan_id, username)
        query_stats = self.scan_query_stats(scan_id)
        summary = ScanSummary(
            scan_id=scan_id,
            username=username,
            status=str(row["status"]),
            engine=str(row["engine"] or ""),
            depth=str(row["depth"] or "standard"),
            modules=[part for part in str(row["modules"] or "").split(",") if part],
            queries=query_stats.get("total", 0),
            queries_failed=query_stats.get("error", 0) + query_stats.get("blocked", 0),
            urls_total=category_counts.get("total", 0),
            profiles=category_counts.get("profile", 0),
            posts=category_counts.get("post", 0),
            reels=category_counts.get("reel", 0),
            igtv=category_counts.get("igtv", 0),
            mentions=modules.get("mentions", 0),
            comments=self.count_imported_comments(username),
            liked=len(self.imported_urls(username, "import:liked")),
            external=category_counts.get("external", 0),
            confirmed=verification.get("confirmed", 0),
            probable=verification.get("probable", 0),
            unverified=verification.get("unverified", 0),
            results_dir=str(row["results_dir"] or ""),
            report_path=str(row["report_path"] or ""),
            notes=[part for part in str(row["notes"] or "").split("; ") if part],
        )
        from .models import parse_timestamp

        summary.started_at = parse_timestamp(row["started_at"])
        summary.finished_at = parse_timestamp(row["finished_at"])
        return summary

    def aggregate_stats(self) -> dict[str, Any]:
        scans = self.query_one(
            """
            SELECT COUNT(*) AS total,
                   COUNT(DISTINCT username_lower) AS users,
                   SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed
            FROM scans
            """
        )
        urls = self.query_one("SELECT COUNT(*) AS total FROM urls")
        imports = self.query_one("SELECT COUNT(*) AS total FROM imports")
        return {
            "scans": int(scans["total"]) if scans else 0,
            "users": int(scans["users"] or 0) if scans else 0,
            "completed": int(scans["completed"] or 0) if scans else 0,
            "urls": int(urls["total"]) if urls else 0,
            "imports": int(imports["total"]) if imports else 0,
        }

    def iter_scan_urls(self, scan_id: int) -> Iterable[dict[str, Any]]:
        rows = self.query(
            "SELECT url_id FROM scan_urls WHERE scan_id = ? ORDER BY url_id", (scan_id,)
        )
        for row in rows:
            item = self.get_url(int(row["url_id"]))
            if item:
                yield item


__all__ = ["Database", "SCHEMA_VERSION", "VERIFICATION_RANK"]
