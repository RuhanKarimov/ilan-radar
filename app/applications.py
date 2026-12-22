"""Applications the user made by hand: stage model, timeline and storage."""
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta

from .db import now_iso

STAGES = ["applied", "received", "review", "assessment", "interview", "offer"]
CLOSED = {"rejected", "withdrawn", "accepted"}
LABELS_TR = {
    "applied": "Başvurdum", "received": "Başvuru alındı", "review": "İnceleniyor / İK'da", "assessment": "Test / ödev",
    "interview": "Mülakat", "offer": "Teklif", "rejected": "Reddedildi", "withdrawn": "Geri çekildi",
    "accepted": "Teklif kabul edildi",
}
_LEGAL_SUFFIX = {"gmbh", "ag", "inc", "llc", "ltd", "corp", "corporation", "co", "group", "holding", "a.s", "as", "san", "tic",
                 "sti", "ve", "sanayi", "ticaret", "anonim", "limited", "sirketi", "robert", "turkiye", "turkey"}


# ---------------------------------------------------------------- rules
def stage_rank(stage: str) -> int:
    return 99 if stage in CLOSED else STAGES.index(stage)


def is_forward(cur_stage, cur_round, new_stage, new_round) -> bool:
    if cur_stage in CLOSED:
        return False
    if cur_stage == new_stage == "interview":
        return (new_round or 1) > (cur_round or 1)
    return stage_rank(new_stage) > stage_rank(cur_stage)


def is_silent(app: dict, now: datetime, silent_days: int) -> bool:
    return not app["closed"] and app["last_event_at"] <= (now - timedelta(days=silent_days)).isoformat()


def fold(s) -> str:
    """Lower-case without accents, so 'İş Bankası' and 'IS BANKASI' compare equal."""
    s = unicodedata.normalize("NFKD", (s or "").replace("ı", "i").lower())
    return re.sub(r"\s+", " ", "".join(ch for ch in s if not unicodedata.combining(ch))).strip()


def company_in(company, text) -> bool:
    """True if the company's distinctive name occurs in the text."""
    words = [w.strip(".,()") for w in fold(company).split()]
    core = " ".join(w for w in words if w and w not in _LEGAL_SUFFIX) or " ".join(words)
    if not core:
        return False
    # short names (EY, ING, ZF) must be whole words; longer ones may be part of a domain name
    pat = re.escape(core) if len(core) >= 5 else rf"(?<!\w){re.escape(core)}(?!\w)"
    hay = fold(text)
    return bool(re.search(pat, hay)) or (len(core) >= 5 and " " in core and core.replace(" ", "") in hay)


def same_company(a, b) -> bool:
    return company_in(a, b) or company_in(b, a)


# ---------------------------------------------------------------- storage
def _create(c, job_id, company, title, url, category, applied_at) -> int:
    cur = c.execute("INSERT INTO applications (job_id, company, title, url, category, applied_at, stage, last_event_at) "
                    "VALUES (?,?,?,?,?,?,'applied',?)", (job_id, company, title, url, category, applied_at, applied_at))
    app_id = cur.lastrowid
    c.execute("INSERT INTO application_events (application_id, at, stage, source) VALUES (?,?,'applied','manual')", (app_id, applied_at))
    adopt_unmatched(c, app_id, company)
    return app_id


def adopt_unmatched(c, app_id: int, company: str) -> None:
    """Mail may arrive before the user records the application: offer it as a suggestion then."""
    for r in c.execute("SELECT msgid, company FROM mail_seen WHERE result='unmatched'").fetchall():
        if company and r["company"] and same_company(company, r["company"]):
            c.execute("UPDATE mail_seen SET result='suggested', application_id=? WHERE msgid=?", (app_id, r["msgid"]))


def create_from_job(c: sqlite3.Connection, job_id: str, applied_at: str | None = None) -> int:
    if c.execute("SELECT 1 FROM applications WHERE job_id=?", (job_id,)).fetchone():
        raise ValueError("exists")
    j = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not j:
        raise KeyError(job_id)
    app_id = _create(c, job_id, j["company"] or "", j["title"], j["url"], j["category"], applied_at or now_iso())
    c.execute("UPDATE jobs SET status='applied', updated_at=? WHERE id=?", (now_iso(), job_id))
    return app_id


def create_manual(c, company: str, title: str, url: str, category: str = "job", applied_at: str | None = None) -> int:
    return _create(c, None, company, title, url, category, applied_at or now_iso())


def _event(c, app_id, stage, round_, source, summary_tr, mail) -> str:
    mail = mail or {}
    at = mail.get("date") or now_iso()
    sender = " ".join(x for x in (mail.get("from_name"), f"<{mail['from_addr']}>" if mail.get("from_addr") else "") if x)
    c.execute("INSERT INTO application_events (application_id, at, stage, round, source, mail_msgid, mail_from, mail_subject, summary_tr) "
              "VALUES (?,?,?,?,?,?,?,?,?)",
              (app_id, at, stage, round_, source, mail.get("msgid"), sender or None, mail.get("subject"), summary_tr))
    return at


def set_stage(c, app_id: int, stage: str, round: int | None = None, source: str = "manual", summary_tr: str = "", mail=None) -> None:
    if stage not in LABELS_TR:
        raise ValueError(f"unknown stage: {stage}")
    round = (round or 1) if stage == "interview" else None
    at = _event(c, app_id, stage, round, source, summary_tr, mail)
    c.execute("UPDATE applications SET stage=?, interview_round=?, closed=?, last_event_at=MAX(last_event_at, ?), unread=? WHERE id=?",
              (stage, round, int(stage in CLOSED), at, int(source != "manual"), app_id))


def add_note_event(c, app_id: int, summary_tr: str, mail) -> None:
    at = _event(c, app_id, None, None, "mail", summary_tr, mail)
    c.execute("UPDATE applications SET last_event_at=MAX(last_event_at, ?), unread=1 WHERE id=?", (at, app_id))


def get(c, app_id: int) -> dict | None:
    r = c.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["stage_label"] = LABELS_TR[d["stage"]]
    d["events"] = [dict(e) for e in c.execute(
        "SELECT * FROM application_events WHERE application_id=? ORDER BY at DESC, id DESC", (app_id,))]
    return d


def list_apps(c, status: str, q: str, page: int, page_size: int, now: datetime, silent_days: int) -> dict:
    cutoff = (now - timedelta(days=silent_days)).isoformat()
    where, args = {"ongoing": ("closed=0 AND last_event_at>?", [cutoff]), "silent": ("closed=0 AND last_event_at<=?", [cutoff]),
                   "done": ("closed=1", [])}.get(status, ("1=1", []))
    if q:
        where += " AND (company LIKE ? OR title LIKE ?)"
        args = args + [f"%{q}%"] * 2
    total = c.execute(f"SELECT COUNT(*) FROM applications WHERE {where}", args).fetchone()[0]
    rows = c.execute(f"SELECT * FROM applications WHERE {where} ORDER BY unread DESC, last_event_at DESC, id DESC LIMIT ? OFFSET ?",
                     args + [page_size, (max(page, 1) - 1) * page_size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["stage_label"] = LABELS_TR[d["stage"]]
        d["silent"] = is_silent(d, now, silent_days)
        ev = c.execute("SELECT summary_tr FROM application_events WHERE application_id=? AND summary_tr!='' ORDER BY at DESC, id DESC LIMIT 1", (d["id"],)).fetchone()
        d["last_summary"] = (ev["summary_tr"] if ev else "") or ""
        d["pending_suggestion"] = pending_suggestion(c, d["id"])
        items.append(d)
    return {"items": items, "total": total, "page": page, "page_size": page_size, "pages": max(1, -(-total // page_size))}


def pending_suggestion(c, app_id: int) -> dict | None:
    r = c.execute("SELECT * FROM mail_seen WHERE application_id=? AND result='suggested' ORDER BY received_at LIMIT 1", (app_id,)).fetchone()
    return {**dict(r), "stage_label": LABELS_TR.get(r["stage"], "")} if r else None


def closed_at(c, app_id: int) -> str:
    marks = ",".join("?" * len(CLOSED))
    return c.execute(f"SELECT MAX(at) FROM application_events WHERE application_id=? AND stage IN ({marks})", (app_id, *CLOSED)).fetchone()[0] or ""


def delete_if_untouched(c, app_id: int) -> bool:
    """Undo of "Başvurdum": only while nothing would be lost."""
    events = c.execute("SELECT COUNT(*) FROM application_events WHERE application_id=?", (app_id,)).fetchone()[0]
    if events > 1 or c.execute("SELECT notes FROM applications WHERE id=?", (app_id,)).fetchone()[0]:
        return False
    delete(c, app_id)
    return True


def delete(c, app_id: int) -> None:
    c.execute("UPDATE jobs SET status='new', updated_at=? WHERE id=(SELECT job_id FROM applications WHERE id=?)", (now_iso(), app_id))
    c.execute("UPDATE mail_seen SET result='unmatched', application_id=NULL WHERE application_id=? AND result='suggested'", (app_id,))
    c.execute("DELETE FROM application_events WHERE application_id=?", (app_id,))
    c.execute("DELETE FROM applications WHERE id=?", (app_id,))


def migrate_applied_jobs(c) -> int:
    rows = c.execute("SELECT id, updated_at, found_at FROM jobs WHERE status='applied' AND id NOT IN "
                     "(SELECT job_id FROM applications WHERE job_id IS NOT NULL)").fetchall()
    for r in rows:
        create_from_job(c, r["id"], applied_at=r["updated_at"] or r["found_at"])
    return len(rows)
