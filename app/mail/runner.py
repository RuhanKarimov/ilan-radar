"""One mail check: read new mails, classify them, update applications, notify."""
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from .. import applications as A
from .. import db, notify
from ..config import load_mail_secret, load_settings
from ..llm import LLMUnavailable, available
from . import classify, reader

log = logging.getLogger("mail")
MAIL_STATE = {"running": False, "last_check": None, "error": None, "queued": False}
_run_lock = threading.Lock()
MAX_TRIES = 3
_failures: dict[str, int] = {}  # msgid -> failed Qwen calls while Ollama itself was up
_RESULT = {"auto": "matched", "note": "matched", "suggest": "suggested", "unmatched": "unmatched", "ignore": "ignored"}


def _open_apps(c) -> list[dict]:
    """Open applications, plus recently closed ones (mail about those only becomes a suggestion)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=180)).isoformat()
    return [dict(r) for r in c.execute("SELECT * FROM applications WHERE closed=0 OR last_event_at>?", (cutoff,))]


def _record(c, mail: dict, result: str, d: dict | None = None, res: dict | None = None) -> None:
    d, res = d or {}, res or {}
    sender = f"{mail['from_name']} <{mail['from_addr']}>".strip()
    c.execute("INSERT OR REPLACE INTO mail_seen (msgid, uid, received_at, seen_at, result, application_id, stage, round, confidence, summary_tr, "
              "mail_from, mail_subject, company, title) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (mail["msgid"], mail["uid"], mail["date"], db.now_iso(), result, d.get("application_id"), d.get("stage"), d.get("round"),
               res.get("confidence"), res.get("summary_tr"), sender, mail["subject"], res.get("company"), res.get("title")))


def _process(settings, mail, classify_fn) -> tuple[str, str | None]:
    """Returns (action, line for the notification). LLMUnavailable passes through: the mail is retried later."""
    with db.db() as c:
        if c.execute("SELECT 1 FROM mail_seen WHERE msgid=?", (mail["msgid"],)).fetchone():
            return "seen", None
        apps = _open_apps(c)
    if not classify.prefilter(mail, apps):
        with db.db() as c:
            _record(c, mail, "ignored")
        return "ignore", None
    try:
        res = classify_fn(settings, mail, apps)
    except LLMUnavailable:
        if available(settings):  # Ollama is up, so the problem may be this mail
            _failures[mail["msgid"]] = _failures.get(mail["msgid"], 0) + 1
        if _failures.get(mail["msgid"], 0) < MAX_TRIES:
            raise
        del _failures[mail["msgid"]]
        res = None
    except Exception as e:  # unusable model answer: show the mail to the user instead of losing it
        log.warning("classification failed: %s", type(e).__name__)
        res = None
    with db.db() as c:
        apps = _open_apps(c)  # the user may have changed something while Qwen was working
        try:
            d = classify.decide(res, mail, apps) if res is not None else None
        except (KeyError, TypeError, ValueError):
            d = None
        if d is None:
            _record(c, mail, "unmatched", {"stage": "received"}, {"title": mail["subject"], "summary_tr": "Qwen bu maili yorumlayamadı."})
            return "unmatched", None
        app = next((a for a in apps if a["id"] == d["application_id"]), None)
        if d["action"] == "auto":
            A.set_stage(c, app["id"], d["stage"], d["round"], source="mail", summary_tr=res["summary_tr"], mail=mail)
        elif d["action"] == "note":
            A.add_note_event(c, app["id"], res["summary_tr"], mail)
        _record(c, mail, _RESULT[d["action"]], d, res)
    line = None
    if d["action"] in ("auto", "suggest"):
        line = f"{app['company']}: {A.LABELS_TR[d['stage']]}" + (" (onayını bekliyor)" if d["action"] == "suggest" else "")
    return d["action"], line


def _save_state(account: str, state: dict) -> None:
    with db.db() as c:
        c.execute("INSERT OR REPLACE INTO mail_state (account, folder, uidvalidity, last_uid) VALUES (?,?,?,?)",
                  (account, state["folder"], state["uidvalidity"], state["last_uid"]))


def check_mail(settings: dict, fetch=reader.fetch_since, classify_fn=classify.classify, notify_fn=notify.toast) -> dict:
    counts = {"auto": 0, "note": 0, "suggest": 0, "unmatched": 0, "ignore": 0, "seen": 0}
    secret = load_mail_secret()
    if not secret or not _run_lock.acquire(blocking=False):
        return counts
    MAIL_STATE["running"] = True
    error, lines = None, []
    account = secret["email"].lower()
    try:
        with db.db() as c:
            r = c.execute("SELECT folder, uidvalidity, last_uid FROM mail_state WHERE account=?", (account,)).fetchone()
        state = dict(r) if r else None
        mails, new_state = fetch(secret["email"], secret["app_password"], state, int(settings["mail"]["first_run_days"]))
        done_uid = None
        for m in mails:
            try:
                action, line = _process(settings, m, classify_fn)
            except LLMUnavailable:
                error = "Qwen'e ulaşılamadı (Ollama açık mı?). Kalan mailler bir sonraki kontrolde okunacak."
                break
            counts[action] += 1
            done_uid = m["uid"]
            if line:
                lines.append(line)
        if error is None:
            _save_state(account, new_state)
        elif done_uid is not None:
            _save_state(account, {**new_state, "last_uid": done_uid})
        with db.db() as c:
            c.execute("DELETE FROM mail_seen WHERE result='ignored' AND seen_at<?",
                      ((datetime.now(timezone.utc) - timedelta(days=180)).isoformat(),))
    except reader.AuthError as e:
        error = str(e)
    except OSError as e:
        log.warning("mail connection failed: %s", type(e).__name__)
        error = "Gmail'e bağlanılamadı. İnternet bağlantını kontrol et; bir sonraki kontrolde yeniden denenecek."
    except Exception as e:
        log.warning("mail check failed: %s", type(e).__name__)
        error = f"Mail kontrolü beklenmedik bir hatayla durdu ({type(e).__name__})."
    finally:
        MAIL_STATE.update(running=False, last_check=db.now_iso(), error=error)
        _run_lock.release()
    if lines and settings["mail"].get("toast", True):
        more = f" ve {len(lines) - 3} güncelleme daha" if len(lines) > 3 else ""
        notify_fn("İlan Radar – başvuru güncellemesi", " · ".join(lines[:3]) + more)
    return counts


def mail_loop() -> None:
    time.sleep(60)  # let the network and Ollama come up after boot
    last = 0.0
    while True:
        try:
            s = load_settings()
            due = s["mail"]["enabled"] and time.monotonic() - last >= max(5, float(s["mail"]["interval_minutes"])) * 60
            if load_mail_secret() and (MAIL_STATE["queued"] or due or (last == 0.0 and s["mail"]["enabled"])):
                MAIL_STATE["queued"] = False
                last = time.monotonic()
                log.info("Mail check: %s", check_mail(s))
        except Exception as e:  # keep the loop alive
            log.error("mail loop error: %s", type(e).__name__)
        time.sleep(2)
