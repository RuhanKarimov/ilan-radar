"""Read-only Gmail access over IMAP: EXAMINE + BODY.PEEK only, so nothing in the mailbox ever changes."""
import email
import imaplib
import logging
import re
from datetime import datetime, timedelta, timezone
from email.errors import MessageError
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime

from bs4 import BeautifulSoup

log = logging.getLogger("mail")
HOST, PORT = "imap.gmail.com", 993
MAX_BYTES = 200_000  # per mail; enough for the text, skips large attachments
BATCH = 25
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class AuthError(Exception):
    pass


# ---------------------------------------------------------------- parsing
def _header(value) -> str:
    try:
        return re.sub(r"\s+", " ", str(make_header(decode_header(str(value or ""))))).strip()
    except (LookupError, ValueError, MessageError):
        return str(value or "")


def _part_text(part) -> str:
    data = part.get_payload(decode=True) or b""
    try:
        return data.decode(part.get_content_charset() or "utf-8", errors="replace")
    except (LookupError, ValueError):  # unknown or broken charset name
        return data.decode("utf-8", errors="replace")


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["style", "script", "head", "title"]):
        t.decompose()
    return soup.get_text(" ")


def _body(msg) -> str:
    plain, html = "", ""
    for part in msg.walk():
        if part.is_multipart() or part.get_filename():
            continue
        if part.get_content_type() == "text/plain" and not plain.strip():
            plain = _part_text(part)
        elif part.get_content_type() == "text/html" and not html.strip():
            html = _html_to_text(_part_text(part))
    # some senders put only "view in browser" in the plain part
    text = html if len(plain.strip()) < 80 and len(html.strip()) > len(plain.strip()) else plain
    return re.sub(r"\s+", " ", text).strip()


def _date(msg) -> str:
    try:
        d = parsedate_to_datetime(str(msg["Date"]))
        d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        d = datetime.now(timezone.utc)
    # a wrong clock at the sender must not put an event in the future
    return min(d, datetime.now(timezone.utc)).replace(microsecond=0).isoformat()


def parse_message(raw: bytes, uid: int) -> dict:
    msg = email.message_from_bytes(raw)
    name, addr = parseaddr(str(msg["From"] or ""))
    return {"msgid": str(msg["Message-ID"] or "").strip().strip("<>") or f"uid:{uid}", "uid": uid, "from_name": _header(name),
            "from_addr": addr, "subject": _header(msg["Subject"]), "date": _date(msg), "text": _body(msg)}


def _parse_or_stub(raw: bytes, uid: int) -> dict:
    """One broken mail must never stop the others from being read."""
    try:
        return parse_message(raw, uid)
    except Exception as e:
        log.warning("mail uid %s could not be parsed: %s", uid, type(e).__name__)
        return {"msgid": f"uid:{uid}", "uid": uid, "from_name": "", "from_addr": "", "subject": "(okunamayan mail)",
                "date": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "text": ""}


# ---------------------------------------------------------------- IMAP
def find_all_mail(imap) -> str:
    """The All Mail folder has a translated name; its \\All flag is always the same."""
    _, rows = imap.list()
    for row in rows or []:
        m = re.match(rb'\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$', row or b"")
        if m and b"\\all" in m["flags"].lower().split():
            name = m["name"].decode("ascii", "replace").strip()
            return name if name.startswith('"') else f'"{name}"'
    return '"INBOX"'


def _search(imap, *criteria) -> list[int]:
    typ, data = imap.uid("SEARCH", *criteria)
    if typ != "OK":
        raise OSError("IMAP search failed")
    return sorted(int(x) for x in (data[0] or b"").split())


def _fetch(imap, uids: list[int]):
    for i in range(0, len(uids), BATCH):
        typ, data = imap.uid("FETCH", ",".join(map(str, uids[i:i + BATCH])), f"(UID BODY.PEEK[]<0.{MAX_BYTES}>)")
        if typ != "OK":
            raise OSError("IMAP fetch failed")
        for item in data:
            if isinstance(item, tuple):
                m = re.search(rb"UID (\d+)", item[0])
                if m:
                    yield int(m[1]), item[1]


def login(email_addr: str, password: str, imap_factory=imaplib.IMAP4_SSL):
    imap = imap_factory(HOST, PORT, timeout=60)
    try:
        imap.login(email_addr, password.replace(" ", ""))
    except imaplib.IMAP4.abort:
        raise OSError("connection lost during login") from None
    except imaplib.IMAP4.error:
        raise AuthError("Gmail girişi reddedildi: e-posta adresini ve uygulama şifresini kontrol et") from None
    return imap


def open_all_mail(imap) -> tuple[str, int]:
    folder = find_all_mail(imap)
    typ, _ = imap.select(folder, readonly=True)
    if typ != "OK":
        raise OSError("mailbox could not be opened")
    _, val = imap.response("UIDVALIDITY")
    return folder, int((val or [b"0"])[0] or 0)


def fetch_since(email_addr: str, password: str, state: dict | None, first_run_days: int, imap_factory=imaplib.IMAP4_SSL):
    """New mails (oldest first) and the cursor to store once they are processed."""
    imap = login(email_addr, password, imap_factory)
    try:
        folder, validity = open_all_mail(imap)
        if state and state["last_uid"] and state["uidvalidity"] == validity:
            last = state["last_uid"]
            uids = [u for u in _search(imap, "UID", f"{last + 1}:*") if u > last]
        else:
            last = 0
            d = datetime.now(timezone.utc) - timedelta(days=first_run_days)
            uids = _search(imap, "SINCE", f"{d.day:02d}-{_MONTHS[d.month - 1]}-{d.year}")
        mails = [_parse_or_stub(raw, uid) for uid, raw in _fetch(imap, uids)]
    except imaplib.IMAP4.error as e:
        raise OSError(f"IMAP error: {type(e).__name__}") from None
    finally:
        try:
            imap.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
    mails = sorted((m for m in mails if m["from_addr"].lower() != email_addr.strip().lower()), key=lambda m: m["uid"])
    return mails, {"folder": folder, "uidvalidity": validity, "last_uid": max([last, *uids])}
