"""SQLite storage for postings."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,            -- source:external_id
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    apply_url TEXT,
    title TEXT NOT NULL,
    company TEXT,
    location TEXT,
    work_mode TEXT,                 -- remote | onsite | hybrid | unknown
    description TEXT,
    posted_at TEXT,
    found_at TEXT NOT NULL,
    updated_at TEXT,
    category TEXT NOT NULL,         -- job | internship | scholarship
    lang TEXT DEFAULT 'en',         -- language of the posting (en|tr)
    heuristic_score REAL DEFAULT 0,
    llm_score INTEGER,
    llm_json TEXT,
    llm_done INTEGER DEFAULT 0,
    tags TEXT DEFAULT '[]',
    excluded INTEGER DEFAULT 0,
    exclude_reason TEXT,
    status TEXT DEFAULT 'new',      -- new | applied | hidden
    extra TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_jobs_cat ON jobs(category, excluded, status);
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT, finished_at TEXT, found INTEGER, new INTEGER, scored INTEGER, log TEXT
);
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT UNIQUE,             -- NULL when added by hand
    company TEXT NOT NULL, title TEXT NOT NULL, url TEXT, category TEXT DEFAULT 'job',
    applied_at TEXT NOT NULL,
    stage TEXT NOT NULL,            -- see applications.LABELS_TR
    interview_round INTEGER,
    closed INTEGER DEFAULT 0,
    last_event_at TEXT NOT NULL,
    unread INTEGER DEFAULT 0,
    notes TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS application_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL, at TEXT NOT NULL,
    stage TEXT, round INTEGER,      -- stage NULL: mail that did not change the stage
    source TEXT NOT NULL,           -- manual | mail
    mail_msgid TEXT, mail_from TEXT, mail_subject TEXT, summary_tr TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_app ON application_events(application_id, at);
CREATE TABLE IF NOT EXISTS mail_seen (
    msgid TEXT PRIMARY KEY, uid INTEGER, received_at TEXT, seen_at TEXT NOT NULL,
    result TEXT NOT NULL,           -- ignored | matched | suggested | unmatched | accepted_suggestion | dismissed
    application_id INTEGER, stage TEXT, round INTEGER, confidence INTEGER, summary_tr TEXT,
    mail_from TEXT, mail_subject TEXT, company TEXT, title TEXT
);
CREATE INDEX IF NOT EXISTS ix_mail_result ON mail_seen(result, application_id);
CREATE TABLE IF NOT EXISTS mail_state (account TEXT PRIMARY KEY, folder TEXT, uidvalidity INTEGER, last_uid INTEGER);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    from .applications import migrate_applied_jobs
    with db() as c:
        c.executescript(SCHEMA)
        migrate_applied_jobs(c)


def upsert_posting(c: sqlite3.Connection, p: dict) -> bool:
    """Insert a posting; returns True if it is new. Existing rows keep LLM results/status."""
    row = c.execute("SELECT id, description FROM jobs WHERE id=?", (p["id"],)).fetchone()
    ts = now_iso()
    if row:
        # refresh description if we now have a longer one
        if p.get("description") and len(p["description"]) > len(row["description"] or ""):
            c.execute("UPDATE jobs SET description=?, updated_at=? WHERE id=?", (p["description"], ts, p["id"]))
        return False
    c.execute(
        """INSERT INTO jobs (id, source, url, apply_url, title, company, location, work_mode, description,
           posted_at, found_at, updated_at, category, lang, heuristic_score, tags, excluded, exclude_reason, extra)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            p["id"], p["source"], p["url"], p.get("apply_url"), p["title"], p.get("company"), p.get("location"),
            p.get("work_mode", "unknown"), p.get("description"), p.get("posted_at"), ts, ts, p["category"],
            p.get("lang", "en"), p.get("heuristic_score", 0), json.dumps(p.get("tags", []), ensure_ascii=False),
            1 if p.get("excluded") else 0, p.get("exclude_reason"), json.dumps(p.get("extra", {}), ensure_ascii=False),
        ),
    )
    return True


def known_ids(c: sqlite3.Connection, source: str) -> set:
    return {r[0] for r in c.execute("SELECT id FROM jobs WHERE source=?", (source,))}


def cleanup_old(c: sqlite3.Connection, keep_days: int) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat()
    cur = c.execute("DELETE FROM jobs WHERE found_at < ? AND status='new'", (cutoff,))
    return cur.rowcount


def row_to_dict(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in ("tags", "extra"):
        try:
            d[k] = json.loads(d.get(k) or ("[]" if k == "tags" else "{}"))
        except json.JSONDecodeError:
            d[k] = [] if k == "tags" else {}
    d["llm"] = json.loads(d["llm_json"]) if d.get("llm_json") else None
    d.pop("llm_json", None)
    d["score"] = d["llm_score"] if d.get("llm_score") is not None else round(d.get("heuristic_score") or 0)
    return d
