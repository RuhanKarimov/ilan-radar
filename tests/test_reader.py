import imaplib
from pathlib import Path

import pytest

from app.mail import reader as R

FX = Path(__file__).parent / "fixtures" / "mail"
raw = lambda n: (FX / f"{n}.eml").read_bytes()


def test_parse_plain():
    m = R.parse_message(raw("ack"), 7)
    assert (m["uid"], m["msgid"], m["from_name"], m["from_addr"]) == (7, "ack@fixture.example", "Acme Careers", "careers@acme.example")
    assert m["date"] == "2026-12-18T09:00:00+00:00" and "received your application" in m["text"]


def test_parse_html_only():
    m = R.parse_message(raw("rejection"), 1)
    assert "Image Processing Engineer role at Bosch" in m["text"]
    assert "<" not in m["text"] and "color:red" not in m["text"]
    assert m["date"] == "2026-12-19T09:30:00+00:00"


def test_parse_encoded_headers():
    m = R.parse_message(raw("encoded"), 1)
    assert (m["from_name"], m["subject"]) == ("İnsan Kaynakları", "Başvurunuz değerlendiriliyor")


def test_parse_quoted_printable_turkish():
    m = R.parse_message(raw("interview"), 1)
    assert "ikinci mülakat görüşmesine" in m["text"] and "mülakat daveti" in m["subject"]


def test_parse_survives_broken_mail():
    m = R.parse_message(b"From: x\r\nSubject: hi\r\nDate: nonsense\r\nContent-Type: text/plain; charset=bogus-1\r\n\r\nabc\xff", 9)
    assert m["msgid"] == "uid:9" and "abc" in m["text"] and m["date"].startswith("20")


class FakeImap:
    """Records every command; anything not defined here (store, select, append...) raises AttributeError."""
    def __init__(self, mails, validity=5, login_error=None):
        self.mails, self.validity, self.login_error, self.log = mails, validity, login_error, []

    def __call__(self, host, port, **kw):
        self.log.append(("connect", host, port))
        return self

    def login(self, user, pw):
        if self.login_error:
            raise imaplib.IMAP4.error(self.login_error)
        self.log.append(("login", user, pw))

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasChildren \\Noselect) "/" "[Gmail]"',
                      b'(\\All \\HasNoChildren) "/" "[Gmail]/T&APw-m Postalar"']

    def select(self, mailbox, readonly=False):
        assert readonly, "mailbox must be opened read-only"
        self.log.append(("examine", mailbox))
        return "OK", [b"3"]

    def response(self, code):
        return code, [str(self.validity).encode()]

    def uid(self, cmd, *args):
        self.log.append((cmd, *args))
        if cmd == "SEARCH":
            uids = sorted(self.mails)
            if args[-2] == "UID":  # like a real server, "n:*" always returns at least the newest mail
                lo = int(args[-1].split(":")[0])
                uids = [u for u in uids if u >= lo] or uids[-1:]
            return "OK", [" ".join(map(str, uids)).encode()]
        assert cmd == "FETCH" and "BODY.PEEK[]" in args[1]
        out = []
        for u in map(int, args[0].split(",")):
            out += [(f"1 (UID {u} BODY[]<0> {{9}}".encode(), self.mails[u]), b")"]
        return "OK", out

    def logout(self):
        self.log.append(("logout",))


def fetch(imap, state=None):
    return R.fetch_since("jane@example.com", "abcd efgh", state, 60, imap_factory=imap)


def test_find_all_mail_by_flag():
    assert R.find_all_mail(FakeImap({})) == '"[Gmail]/T&APw-m Postalar"'


def test_first_run_reads_by_date():
    imap = FakeImap({3: raw("ack"), 4: raw("rejection")})
    mails, state = fetch(imap)
    assert [m["uid"] for m in mails] == [3, 4]
    assert state == {"folder": '"[Gmail]/T&APw-m Postalar"', "uidvalidity": 5, "last_uid": 4}
    assert any(c[0] == "SEARCH" and "SINCE" in c for c in imap.log)
    assert ("connect", "imap.gmail.com", 993) in imap.log and imap.log[-1] == ("logout",)


def test_next_run_reads_only_new_uids():
    state = {"folder": "x", "uidvalidity": 5, "last_uid": 4}
    mails, new = fetch(FakeImap({3: raw("ack"), 4: raw("rejection")}), state)
    assert mails == [] and new["last_uid"] == 4
    mails, new = fetch(FakeImap({4: raw("rejection"), 9: raw("ack")}), state)
    assert [m["uid"] for m in mails] == [9] and new["last_uid"] == 9


def test_uidvalidity_change_falls_back_to_since():
    imap = FakeImap({1: raw("ack")}, validity=6)
    mails, state = fetch(imap, {"folder": "x", "uidvalidity": 5, "last_uid": 400})
    assert [m["uid"] for m in mails] == [1] and state["uidvalidity"] == 6 and state["last_uid"] == 1


def test_own_mail_is_skipped_but_cursor_moves():
    mails, state = fetch(FakeImap({5: raw("ack").replace(b"careers@acme.example", b"Jane@example.com")}))
    assert mails == [] and state["last_uid"] == 5


def test_empty_mailbox():
    mails, state = fetch(FakeImap({}))
    assert mails == [] and state["last_uid"] == 0


def test_auth_error_has_no_password():
    with pytest.raises(R.AuthError) as e:
        fetch(FakeImap({}, login_error="bad password abcdefgh"))
    assert "abcd" not in str(e.value) and e.value.__cause__ is None and e.value.__suppress_context__


def test_bad_header_does_not_block_other_mails():
    bad = b"From: x@y.example\r\nSubject: =?utf-8?B?abcde?=\r\nMessage-ID: <bad@x>\r\n\r\nhello"
    mails, state = fetch(FakeImap({1: bad, 2: raw("ack")}))
    assert [m["msgid"] for m in mails] == ["bad@x", "ack@fixture.example"] and state["last_uid"] == 2


def test_unparseable_mail_becomes_minimal_record(monkeypatch):
    real = R._body
    monkeypatch.setattr(R, "_body", lambda msg: 1 / 0 if "bad" in str(msg["Subject"]) else real(msg))
    mails, _ = fetch(FakeImap({1: b"From: x@y.example\r\nSubject: bad\r\n\r\nz", 2: raw("ack")}))
    assert [m["uid"] for m in mails] == [1, 2] and mails[0]["text"] == ""


def test_empty_first_run_keeps_using_the_date_window():
    imap = FakeImap({3: raw("ack")})
    fetch(imap, {"folder": "x", "uidvalidity": 5, "last_uid": 0})
    assert any(c[0] == "SEARCH" and "SINCE" in c for c in imap.log)
