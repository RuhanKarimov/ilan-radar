"""Local web app.  Run:  .venv\\Scripts\\python -m app.server   →  http://127.0.0.1:8765"""
import sys

if sys.stdout is None or sys.stderr is None:  # started with pythonw (no console): send output to a log file
    from .config import LOG_DIR as _LOG_DIR
    _f = open(_LOG_DIR / "server.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _f
    sys.stderr = sys.stderr or _f

import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timezone

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import applications, db
from .api_apps import router as apps_router
from .api_mail import router as mail_router
from .config import CV_DIR, WEB_DIR, load_mail_secret, load_profile, load_settings, reset_settings, save_settings
from .cv import builder, render
from .llm import available
from .mail.runner import MAIL_STATE, mail_loop
from .scan import STATE, run_scan
from .scoring import score_pending

log = logging.getLogger("server")
app = FastAPI(title="İlan Radar")
db.init_db()
app.include_router(apps_router)
app.include_router(mail_router)

LIST_FIELDS = ("id", "source", "title", "company", "location", "work_mode", "category", "posted_at", "found_at",
               "score", "tags", "status", "excluded", "exclude_reason", "llm_done")


# ---------------------------------------------------------------- jobs
@app.get("/api/jobs")
def list_jobs(category: str = "job", page: int = 1, page_size: int = 0, q: str = "", source: str = "", tag: str = "",
              min_score: int = 0, sort: str = "score", show: str = "active"):
    settings = load_settings()
    page_size = page_size or int(settings["ui"].get("page_size", 20))
    where, args = ["category=?"], [category]
    if show == "active":
        where.append("excluded=0 AND status='new'")
    elif show == "applied":
        where.append("status='applied'")
    elif show == "hidden":
        where.append("status='hidden'")
    elif show == "excluded":
        where.append("excluded=1 AND status!='hidden'")
    if q:
        where.append("(title LIKE ? OR company LIKE ? OR description LIKE ?)")
        args += [f"%{q}%"] * 3
    if source:
        where.append("source=?")
        args.append(source)
    if tag:
        where.append("tags LIKE ?")
        args.append(f'%"{tag}"%')
    score_expr = "COALESCE(llm_score, heuristic_score)"
    if min_score:
        where.append(f"{score_expr} >= ?")
        args.append(min_score)
    order = {"score": f"{score_expr} DESC, found_at DESC", "date": "COALESCE(posted_at, found_at) DESC",
             "new": "found_at DESC"}.get(sort, f"{score_expr} DESC")
    w = " AND ".join(where)
    with db.db() as c:
        total = c.execute(f"SELECT COUNT(*) FROM jobs WHERE {w}", args).fetchone()[0]
        rows = c.execute(f"SELECT * FROM jobs WHERE {w} ORDER BY {order} LIMIT ? OFFSET ?",
                         args + [page_size, (max(page, 1) - 1) * page_size]).fetchall()
        sources = [r[0] for r in c.execute("SELECT DISTINCT source FROM jobs WHERE category=? ORDER BY 1", (category,))]
        tag_rows = c.execute("SELECT tags FROM jobs WHERE category=? AND excluded=0", (category,)).fetchall()
        counts = {r[0]: r[1] for r in c.execute(
            "SELECT category, COUNT(*) FROM jobs WHERE excluded=0 AND status='new' GROUP BY category")}
    tags = sorted({t for r in tag_rows for t in json.loads(r[0] or "[]")})
    items = []
    for r in rows:
        d = db.row_to_dict(r)
        items.append({k: d.get(k) for k in LIST_FIELDS})
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "pages": max(1, -(-total // page_size)), "sources": sources, "tags": tags, "counts": counts}


def _get(job_id: str) -> dict:
    with db.db() as c:
        r = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not r:
        raise HTTPException(404, "İlan bulunamadı")
    return db.row_to_dict(r)


@app.get("/api/job")
def job_detail(id: str):
    d = _get(id)
    if not d.get("description") and d["source"] == "linkedin":
        # description not fetched during the scan (budget/rate limit): get it now
        from .sources import linkedin
        det = linkedin.fetch_detail(id.split(":", 1)[1])
        if det and det.get("description"):
            with db.db() as c:
                c.execute("UPDATE jobs SET description=?, apply_url=COALESCE(?, apply_url), updated_at=? WHERE id=?",
                          (det["description"], det.get("apply_url"), db.now_iso(), id))
            d = _get(id)
    d["ats"] = __import__("app.cv.ats", fromlist=["detect"]).detect(d)
    d["cv_files"] = _existing_cv(id)
    return d


@app.post("/api/job/status")
def job_status(id: str, status: str = Body(..., embed=True)):
    if status not in ("new", "applied", "hidden"):
        raise HTTPException(400, "Geçersiz durum")
    _get(id)
    with db.db() as c:
        if status == "applied":
            try:
                applications.create_from_job(c, id)
            except ValueError:
                raise HTTPException(409, "Bu ilan zaten Başvurularım listesinde")
            return {"ok": True}
        r = c.execute("SELECT id FROM applications WHERE job_id=?", (id,)).fetchone()
        if r and not applications.delete_if_untouched(c, r["id"]):
            raise HTTPException(409, "Bu başvurunun süreç geçmişi var, geri alınamaz. Başvurularım sekmesinde “Geri çekildi” olarak işaretleyebilirsin.")
        c.execute("UPDATE jobs SET status=?, updated_at=? WHERE id=?", (status, db.now_iso(), id))
    return {"ok": True}


@app.post("/api/job/score")
def job_score(id: str):
    n = score_pending(load_settings(), load_profile(), ids=[id], say=log.info)
    if not n:
        raise HTTPException(503, "Qwen şu anda çalışmıyor (Ollama açık mı?)")
    return _get(id)


# ---------------------------------------------------------------- CV
def _cv_dir(job_id: str):
    d = CV_DIR / hashlib.sha1(job_id.encode()).hexdigest()[:14]
    d.mkdir(parents=True, exist_ok=True)
    return d


def _existing_cv(job_id: str):
    d = CV_DIR / hashlib.sha1(job_id.encode()).hexdigest()[:14]
    meta = d / "cv.json"
    if meta.exists():
        return json.loads(meta.read_text(encoding="utf-8"))
    return None


@app.post("/api/job/cv")
def make_cv(id: str, lang: str | None = Body(None, embed=True)):
    job = _get(id)
    settings = load_settings()
    cv = builder.build(job, load_profile(), settings, lang=lang if lang in ("en", "tr") else None)
    d = _cv_dir(id)
    for old in list(d.glob("*.pdf")) + list(d.glob("*.docx")):
        old.unlink()
    stem = render.file_stem(cv, job)
    render.to_pdf_fit(cv, d / f"{stem}.pdf")
    render.to_docx(cv, d / f"{stem}.docx")
    meta = {k: cv[k] for k in ("lang", "ats", "ats_name", "recommended_format", "tips_tr", "track", "used_llm",
                               "headline", "matched_keywords", "missing_tr")}
    meta.update(stem=stem, preview=render.to_text(cv), created_at=db.now_iso())
    (d / "cv.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


@app.get("/api/cv/download")
def cv_download(id: str, fmt: str = Query("pdf", pattern="^(pdf|docx)$")):
    meta = _existing_cv(id)
    if not meta:
        raise HTTPException(404, "Önce CV oluştur")
    f = _cv_dir(id) / f"{meta['stem']}.{fmt}"
    if not f.exists():
        raise HTTPException(404, "Dosya yok")
    media = "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return FileResponse(f, media_type=media, filename=f.name)


# ---------------------------------------------------------------- settings / profile / scan
@app.get("/api/settings")
def get_settings():
    return load_settings()


@app.put("/api/settings")
def put_settings(s: dict = Body(...)):
    for key in ("location", "search", "sources", "scan", "llm", "ui"):
        if key not in s:
            raise HTTPException(400, f"Eksik bölüm: {key}")
    save_settings(s)
    return load_settings()


@app.post("/api/settings/reset")
def settings_reset():
    reset_settings()
    s = load_settings()
    if load_mail_secret():  # Gmail stays connected, so the automatic check stays on
        s["mail"]["enabled"] = True
        save_settings(s)
    return s


@app.get("/api/profile")
def get_profile():
    return load_profile()


@app.post("/api/scan")
def start_scan():
    if STATE["running"]:
        return {"started": False, "message": "Tarama zaten çalışıyor"}
    threading.Thread(target=run_scan, daemon=True).start()
    return {"started": True}


@app.get("/api/status")
def status():
    s = load_settings()
    with db.db() as c:
        last = c.execute("SELECT finished_at, found, new, scored FROM scans ORDER BY id DESC LIMIT 1").fetchone()
        pending = c.execute("SELECT COUNT(*) FROM jobs WHERE llm_done=0 AND excluded=0 AND status!='hidden'").fetchone()[0]
        unread = c.execute("SELECT COUNT(*) FROM applications a WHERE unread=1 OR EXISTS "
                           "(SELECT 1 FROM mail_seen m WHERE m.application_id=a.id AND m.result='suggested')").fetchone()[0]
    return {"scan": {k: STATE[k] for k in ("running", "phase", "message", "found", "new", "scored")},
            "log": STATE["log"][-30:], "last_scan": dict(last) if last else None,
            "next_scan_hours": s["scan"]["interval_hours"], "llm_ok": available(s), "model": s["llm"]["model"],
            "unscored": pending, "apps_unread": unread,
            "mail": {"enabled": s["mail"]["enabled"], **MAIL_STATE}}


# ---------------------------------------------------------------- scheduler
def _scheduler():
    time.sleep(90)  # let Ollama/network come up after boot
    while True:
        try:
            s = load_settings()
            hours = float(s["scan"].get("interval_hours", 12))
            with db.db() as c:
                last = c.execute("SELECT finished_at FROM scans ORDER BY id DESC LIMIT 1").fetchone()
            due = True
            if last and last[0]:
                age = (datetime.now(timezone.utc) - datetime.fromisoformat(last[0])).total_seconds() / 3600
                due = age >= hours
            if due and not STATE["running"]:
                log.info("Scheduled scan starting")
                run_scan()
        except Exception as e:  # keep the scheduler alive
            log.error("scheduler error: %s", e)
        time.sleep(300)


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


def main():
    threading.Thread(target=_scheduler, daemon=True).start()
    threading.Thread(target=mail_loop, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")


if __name__ == "__main__":
    main()
