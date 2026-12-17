"""Scan orchestrator.  Run manually:  .venv\\Scripts\\python -m app.scan [--sources linkedin,youthall] [--no-llm]"""
import argparse
import logging
import threading
import time
import traceback

from . import db, filters
from .config import LOG_DIR, load_profile, load_settings
from .sources import Ctx, registry

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[logging.FileHandler(LOG_DIR / "scan.log", encoding="utf-8"), logging.StreamHandler()],
)
log = logging.getLogger("scan")

STATE = {"running": False, "phase": "idle", "message": "", "started_at": None, "finished_at": None,
         "found": 0, "new": 0, "scored": 0, "log": []}
_lock = threading.Lock()


def _say(msg: str):
    log.info(msg)
    STATE["message"] = msg
    STATE["log"] = (STATE["log"] + [time.strftime("%H:%M:%S ") + msg])[-200:]


def refilter_existing(settings, vocab) -> int:
    """Re-apply the current rules (location, seniority, relevance) to postings Qwen has not scored yet."""
    import json
    changed = 0
    with db.db() as c:
        rows = c.execute("SELECT * FROM jobs WHERE llm_done=0 AND status='new' "
                         "AND coalesce(exclude_reason,'') NOT LIKE 'Tekrar%'").fetchall()
        for r in rows:
            p = dict(r)
            p["extra"] = json.loads(p.get("extra") or "{}")
            p["category"] = r["category"]
            p = filters.prepare(p, settings, vocab)
            new_ex = 1 if p["excluded"] else 0
            if new_ex != r["excluded"] or (p["exclude_reason"] or None) != r["exclude_reason"] or json.dumps(p["tags"], ensure_ascii=False) != r["tags"]:
                c.execute("UPDATE jobs SET excluded=?, exclude_reason=?, tags=?, heuristic_score=? WHERE id=?",
                          (new_ex, p["exclude_reason"], json.dumps(p["tags"], ensure_ascii=False), p["heuristic_score"], r["id"]))
                changed += 1
    return changed


def run_scan(only_sources=None, use_llm=True) -> dict:
    if not _lock.acquire(blocking=False):
        return {"error": "Tarama zaten çalışıyor"}
    try:
        STATE.update(running=True, phase="collect", started_at=db.now_iso(), finished_at=None, found=0, new=0, scored=0, log=[])
        db.init_db()
        settings = load_settings()
        profile = load_profile()
        vocab = filters.profile_vocab(profile)
        n = refilter_existing(settings, vocab)
        if n:
            _say(f"{n} eski ilan güncel kurallarla yeniden değerlendirildi")
        enabled = {k for k, v in settings["sources"].items() if v}
        for name, fetch in registry().items():
            if only_sources and name not in only_sources:
                continue
            if not only_sources and name not in enabled:
                continue
            _say(f"Kaynak taranıyor: {name}")
            n_found = n_new = 0
            try:
                with db.db() as c:
                    known = {r[0] for r in c.execute("SELECT id FROM jobs")}
                    need = {r[0] for r in c.execute(
                        "SELECT id FROM jobs WHERE (description IS NULL OR description='') AND excluded=0 AND status='new'")}
                ctx = Ctx(settings=settings, known=known, log=_say, need_detail=need)
                for raw in fetch(ctx):
                    if not raw.get("title") or not raw.get("url"):
                        continue
                    n_found += 1
                    if raw["id"] in known and not raw.get("description"):
                        continue
                    p = filters.prepare(raw, settings, vocab)
                    with db.db() as c:
                        if db.upsert_posting(c, p):
                            n_new += 1
                        elif raw["id"] in ctx.need_detail and raw.get("description"):
                            # detail arrived later: refresh scores/tags/apply link too
                            c.execute("UPDATE jobs SET apply_url=COALESCE(?, apply_url), heuristic_score=?, tags=?, excluded=?, "
                                      "exclude_reason=? WHERE id=?",
                                      (raw.get("apply_url"), p["heuristic_score"], __import__("json").dumps(p["tags"], ensure_ascii=False),
                                       1 if p["excluded"] else 0, p["exclude_reason"], raw["id"]))
                    known.add(raw["id"])
            except Exception as e:
                _say(f"  {name} HATA: {e}")
                log.error(traceback.format_exc())
            STATE["found"] += n_found
            STATE["new"] += n_new
            _say(f"  {name}: {n_found} ilan bulundu, {n_new} yeni")
        with db.db() as c:
            dup = c.execute(
                "UPDATE jobs SET excluded=1, exclude_reason='Tekrar eden ilan (aynı başlık ve şirket)' WHERE excluded=0 AND rowid NOT IN "
                "(SELECT MIN(rowid) FROM jobs WHERE excluded=0 GROUP BY source, lower(trim(title)), coalesce(company,''))").rowcount
            if dup:
                _say(f"{dup} tekrar eden ilan gizlendi")
            removed = db.cleanup_old(c, int(settings["scan"].get("keep_days", 45)))
        if removed:
            _say(f"{removed} eski ilan silindi")
        if use_llm and settings["llm"].get("enabled", True):
            STATE["phase"] = "score"
            from .scoring import score_pending
            STATE["scored"] = score_pending(settings, profile, limit=int(settings["scan"].get("max_llm_per_scan", 120)), say=_say)
        _say(f"Tarama bitti: {STATE['found']} bulundu, {STATE['new']} yeni, {STATE['scored']} Qwen ile puanlandı")
        with db.db() as c:
            c.execute("INSERT INTO scans (started_at, finished_at, found, new, scored, log) VALUES (?,?,?,?,?,?)",
                      (STATE["started_at"], db.now_iso(), STATE["found"], STATE["new"], STATE["scored"], "\n".join(STATE["log"])))
        return dict(STATE)
    finally:
        STATE.update(running=False, phase="idle", finished_at=db.now_iso())
        _lock.release()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", help="comma separated, e.g. linkedin,youthall")
    ap.add_argument("--no-llm", action="store_true")
    a = ap.parse_args()
    run_scan(set(a.sources.split(",")) if a.sources else None, use_llm=not a.no_llm)


if __name__ == "__main__":
    main()
