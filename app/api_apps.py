"""HTTP routes for the "Başvurularım" tab."""
import hashlib
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException

from . import applications as A
from . import db
from .config import CV_DIR, load_settings

router = APIRouter()


def _app(c, app_id: int) -> dict:
    a = A.get(c, app_id)
    if not a:
        raise HTTPException(404, "Başvuru bulunamadı")
    return a


def _mail_row(c, msgid: str, result: str) -> dict:
    r = c.execute("SELECT * FROM mail_seen WHERE msgid=? AND result=?", (msgid, result)).fetchone()
    if not r:
        raise HTTPException(404, "Mail kaydı bulunamadı")
    return dict(r)


def _as_mail(row: dict) -> dict:
    # mail_from is already "Name <address>"
    return {"msgid": row["msgid"], "from_name": row["mail_from"], "subject": row["mail_subject"], "date": row["received_at"]}


def _apply_mail_row(c, app: dict, row: dict) -> None:
    """The user confirmed this mail. Newer mail may reopen a closed application; open ones never move back."""
    if app["closed"]:
        moves = (row["received_at"] or "") > A.closed_at(c, app["id"])
    else:
        moves = row["stage"] in A.CLOSED or A.is_forward(app["stage"], app["interview_round"], row["stage"], row["round"])
    if moves:
        A.set_stage(c, app["id"], row["stage"], row["round"], source="mail", summary_tr=row["summary_tr"] or "", mail=_as_mail(row))
    else:
        A.add_note_event(c, app["id"], row["summary_tr"] or "", _as_mail(row))
    c.execute("UPDATE applications SET unread=0 WHERE id=?", (app["id"],))
    c.execute("UPDATE mail_seen SET result='accepted_suggestion', application_id=? WHERE msgid=?", (app["id"], row["msgid"]))


@router.get("/api/apps")
def list_apps(status: str = "ongoing", q: str = "", page: int = 1):
    s = load_settings()
    with db.db() as c:
        return A.list_apps(c, status, q, page, int(s["ui"].get("page_size", 20)), datetime.now(timezone.utc), int(s["mail"]["silent_days"]))


@router.get("/api/apps/unmatched")
def unmatched():
    with db.db() as c:
        rows = c.execute("SELECT * FROM mail_seen WHERE result='unmatched' ORDER BY received_at DESC LIMIT 100").fetchall()
    return {"items": [{**dict(r), "stage_label": A.LABELS_TR.get(r["stage"], "")} for r in rows]}


@router.post("/api/apps/unmatched/dismiss")
def unmatched_dismiss(msgid: str = Body(..., embed=True)):
    with db.db() as c:
        _mail_row(c, msgid, "unmatched")
        c.execute("UPDATE mail_seen SET result='dismissed' WHERE msgid=?", (msgid,))
    return {"ok": True}


@router.post("/api/apps/unmatched/add")
def unmatched_add(msgid: str = Body(..., embed=True)):
    with db.db() as c:
        row = _mail_row(c, msgid, "unmatched")
        company = row["company"] or (row["mail_from"] or "").split("<")[0].strip() or "Bilinmeyen şirket"
        app_id = A.create_manual(c, company, row["title"] or row["mail_subject"] or "(pozisyon belirtilmemiş)", "", applied_at=row["received_at"])
        _apply_mail_row(c, A.get(c, app_id), row)
    return {"id": app_id}


@router.get("/api/app")
def app_detail(id: int):
    with db.db() as c:
        a = _app(c, id)
        c.execute("UPDATE applications SET unread=0 WHERE id=?", (id,))
        a["unread"] = 0
        a["silent"] = A.is_silent(a, datetime.now(timezone.utc), int(load_settings()["mail"]["silent_days"]))
        a["pending_suggestion"] = A.pending_suggestion(c, id)
        a["job_exists"] = bool(a["job_id"] and c.execute("SELECT 1 FROM jobs WHERE id=?", (a["job_id"],)).fetchone())
    a["has_cv"] = a["job_exists"] and (CV_DIR / hashlib.sha1(a["job_id"].encode()).hexdigest()[:14] / "cv.json").exists()
    return a


@router.post("/api/app")
def app_create(company: str = Body(...), title: str = Body(...), url: str = Body(""), category: str = Body("job"),
               applied_at: str | None = Body(None)):
    company, title, url = company.strip(), title.strip(), url.strip()
    if not company or not title:
        raise HTTPException(400, "Şirket ve pozisyon gerekli")
    if category not in ("job", "internship", "scholarship"):
        raise HTTPException(400, "Geçersiz kategori")
    if applied_at:
        try:
            applied_at = datetime.strptime(applied_at, "%Y-%m-%d").replace(tzinfo=timezone.utc).isoformat()
        except ValueError:
            raise HTTPException(400, "Geçersiz tarih")
    with db.db() as c:
        if url and c.execute("SELECT 1 FROM applications WHERE url=?", (url,)).fetchone():
            raise HTTPException(409, "Bu link için zaten bir başvuru var")
        return {"id": A.create_manual(c, company, title, url, category, applied_at)}


@router.put("/api/app")
def app_edit(id: int = Body(...), company: str = Body(...), title: str = Body(...), url: str = Body("")):
    company, title = company.strip(), title.strip()
    if not company or not title:
        raise HTTPException(400, "Şirket ve pozisyon gerekli")
    with db.db() as c:
        _app(c, id)
        c.execute("UPDATE applications SET company=?, title=?, url=? WHERE id=?", (company, title, url.strip(), id))
        A.adopt_unmatched(c, id, company)
    return {"ok": True}


@router.delete("/api/app")
def app_delete(id: int):
    with db.db() as c:
        _app(c, id)
        A.delete(c, id)
    return {"ok": True}


@router.post("/api/app/stage")
def app_stage(id: int = Body(...), stage: str = Body(...), round: int | None = Body(None)):
    if stage not in A.LABELS_TR:
        raise HTTPException(400, "Geçersiz aşama")
    with db.db() as c:
        _app(c, id)
        A.set_stage(c, id, stage, round)
    return {"ok": True}


@router.post("/api/app/notes")
def app_notes(id: int = Body(...), notes: str = Body(...)):
    with db.db() as c:
        _app(c, id)
        c.execute("UPDATE applications SET notes=? WHERE id=?", (notes, id))
    return {"ok": True}


@router.post("/api/app/suggestion")
def app_suggestion(msgid: str = Body(...), accept: bool = Body(...)):
    with db.db() as c:
        row = _mail_row(c, msgid, "suggested")
        if accept:
            _apply_mail_row(c, _app(c, row["application_id"]), row)
        else:
            c.execute("UPDATE mail_seen SET result='dismissed' WHERE msgid=?", (msgid,))
    return {"ok": True}
