"""Local Scout data and bounded, read-only SQL for agent queries."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path

from scout.facts import extract_facts
from tools.builddb import SCHEMA

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "local/scout.db"
if not DEFAULT_DB.exists() and (ROOT / "scout.db").exists():
    DEFAULT_DB = ROOT / "scout.db"
MAX_ROWS = 100
MAX_BYTES = 48_000
QUERY_SECONDS = 1.0


def _entity_db() -> sqlite3.Connection:
    """Use the builder's exact schema, without leaving an empty ladder installed."""
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA + "DROP TABLE build_piece; DROP TABLE build;")
    entities = json.loads((ROOT / "data/entities.json").read_text(encoding="utf-8"))
    with db:
        for e in entities:
            uid, name = e["uid"], e["name"]
            db.execute("INSERT INTO entity VALUES(?,?,?,?,?)", (
                uid, e["kind"], name, json.dumps(e["text"], ensure_ascii=False),
                json.dumps(e, ensure_ascii=False),
            ))
            db.execute("INSERT INTO search VALUES(?,?,?)", (uid, name, "\n".join(e["text"])))
            db.executemany("INSERT INTO fact VALUES(?,?,?,?,?)", (
                (uid, f.actor, f.op, f.resource, f.quote) for f in extract_facts(e)
            ))
    return db


def _installed(path: Path) -> sqlite3.Connection | None:
    if not path.is_file():
        return None
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.25)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if {"entity", "fact", "search", "build", "build_piece"} <= tables:
        return db
    db.close()
    return None


def open_database(path: Path, no_ladder: bool) -> tuple[sqlite3.Connection, bool]:
    db = _installed(path)
    ladder = db is not None and not no_ladder and bool(db.execute("SELECT 1 FROM build LIMIT 1").fetchone())
    if db is None:
        db = _entity_db()

    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA temp_store=MEMORY")
    # Connect the virtual table before restricting schema access.
    db.execute("SELECT uid FROM search LIMIT 0")
    readable = {"entity", "fact", "search", "search_idx", "search_data",
                "search_config", "search_content", "search_docsize"}
    if ladder:
        readable.update(("build", "build_piece"))

    def authorize(action, first, second, database, source):
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and first in readable:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and second not in {
            "load_extension", "readfile", "writefile", "fts3_tokenizer",
        }:
            return sqlite3.SQLITE_OK
        # FTS5 checks this read-only pragma internally when starting a search.
        if action == sqlite3.SQLITE_PRAGMA and first == "data_version" and second is None:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    db.set_authorizer(authorize)
    db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 16_384)
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 256_000)
    db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 100)
    db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100)
    db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 20)
    return db, ladder


def select(db: sqlite3.Connection, query: str) -> dict:
    """Let execute enforce one statement, and stop before returning a partial row."""
    if not re.match(r"\s*select\b", query, re.I):
        raise ValueError("Expected one SELECT statement.")
    deadline = time.monotonic() + QUERY_SECONDS
    db.set_progress_handler(lambda: time.monotonic() >= deadline, 1000)
    try:
        cursor = db.execute(query)
        columns = [c[0] for c in cursor.description]
        rows = []
        size = len(json.dumps(columns).encode()) + 64
        if size > MAX_BYTES:
            raise ValueError("Column names exceed the SQL output limit.")
        truncated = False
        for row in cursor:
            if time.monotonic() >= deadline:
                raise TimeoutError("SQL time limit exceeded.")
            values = [v.hex() if isinstance(v, bytes) else v for v in row]
            size += len(json.dumps(values, allow_nan=False).encode()) + 1
            if len(rows) >= MAX_ROWS or size > MAX_BYTES:
                truncated = True
                break
            rows.append(values)
        return {"columns": columns, "rows": rows, "truncated": truncated}
    finally:
        db.set_progress_handler(None, 0)


def reference_builds(db, ascendancy=None, skill=None, limit=10):
    """These are the index's exported PoB stats, before strict normalization."""
    rows = db.execute("""
        SELECT id, ascendancy, level, main_skill, dps, ehp, snapshot FROM build
        WHERE (? IS NULL OR ascendancy = ? COLLATE NOCASE)
          AND (? IS NULL OR main_skill = ? COLLATE NOCASE)
        ORDER BY level DESC, snapshot DESC, id
    """, (ascendancy, ascendancy, skill, skill))
    directory = os.getenv("SCOUT_BUILDS")
    result = []
    for build, asc, level, name, dps, ehp, date in rows:
        if directory and (not re.fullmatch(r"[a-zA-Z0-9_-]+", build)
                          or not (Path(directory) / (build + ".xml")).is_file()):
            continue
        result.append(dict(id=build, ascendancy=asc, level=level, skill=name, dps=dps, ehp=ehp,
                           snapshot=date))
        if len(result) == limit:
            break
    return result
