"""Local Scout data and sampled build lookup."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

from tools.builddb import SCHEMA, insert_entity

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "local/scout.db"
if not DEFAULT_DB.exists() and (ROOT / "scout.db").exists():
    DEFAULT_DB = ROOT / "scout.db"


def data_paths(db=None):
    if directory := os.getenv("SCOUT_DATA"):
        root = Path(directory)
        return db or root / "scout.db", root / "entities.json"
    return db or DEFAULT_DB, ROOT / "data/entities.json"


def _entity_db(path) -> sqlite3.Connection:
    """Use the builder's exact schema, without leaving an empty ladder installed."""
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA + "DROP TABLE build_piece; DROP TABLE build;")
    entities = json.loads(path.read_text(encoding="utf-8"))
    with db:
        for e in entities:
            insert_entity(db, e)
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


def open_database(path: Path, no_ladder: bool, entities=None) -> tuple[sqlite3.Connection, bool]:
    db = _installed(path)
    ladder = db is not None and not no_ladder and bool(db.execute("SELECT 1 FROM build LIMIT 1").fetchone())
    if db is None:
        db = _entity_db(entities or data_paths()[1])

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
    return db, ladder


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
