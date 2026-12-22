"""HTTP routes for the Gmail connection. The app password goes in and never comes back out."""
from fastapi import APIRouter, Body, HTTPException

from . import db
from .config import delete_mail_secret, load_mail_secret, load_settings, save_mail_secret, save_settings
from .mail import reader
from .mail.runner import MAIL_STATE

router = APIRouter()


@router.get("/api/mail")
def mail_info():
    s = load_mail_secret()
    return {"email": s["email"] if s else "", "has_password": bool(s), **MAIL_STATE}


@router.put("/api/mail/secret")
def mail_secret(email: str = Body(...), app_password: str = Body(...)):
    email, app_password = email.strip(), "".join(app_password.split())
    if "@" not in email or not app_password:
        raise HTTPException(400, "E-posta adresi ve uygulama şifresi gerekli")
    old = load_mail_secret()
    save_mail_secret(email, app_password)
    if old and old["email"].lower() != email.lower():
        with db.db() as c:
            c.execute("DELETE FROM mail_state")  # the cursor belongs to the previous mailbox
    settings = load_settings()
    settings["mail"]["enabled"] = True
    save_settings(settings)
    MAIL_STATE["error"] = None
    return {"ok": True}


@router.delete("/api/mail/secret")
def mail_secret_delete():
    delete_mail_secret()
    MAIL_STATE.update(error=None, queued=False)
    return {"ok": True}


@router.post("/api/mail/test")
def mail_test():
    s = load_mail_secret()
    if not s:
        raise HTTPException(400, "Önce Gmail bilgilerini kaydet")
    try:
        imap = reader.login(s["email"], s["app_password"])
        try:
            reader.open_all_mail(imap)
        finally:
            imap.logout()
    except reader.AuthError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        return {"ok": False, "error": f"Gmail'e bağlanılamadı ({type(e).__name__})"}
    return {"ok": True, "error": None}


@router.post("/api/mail/check")
def mail_check():
    if not load_mail_secret():
        raise HTTPException(400, "Önce Ayarlar bölümünden Gmail'i bağla")
    MAIL_STATE["queued"] = True
    return {"queued": True}
