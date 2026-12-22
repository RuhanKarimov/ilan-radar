from datetime import datetime, timedelta, timezone

import pytest

from app import applications as A
from job_factory import insert_job

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
MAIL = {"msgid": "m1", "from_name": "Bosch HR", "from_addr": "hr@bosch.com", "subject": "Başvurunuz", "date": "2026-12-20T10:00:00+00:00"}


def age(c, app_id, days):
    c.execute("UPDATE applications SET last_event_at=? WHERE id=?", ((NOW - timedelta(days=days)).isoformat(), app_id))


def test_forward_rules():
    assert A.is_forward("applied", None, "interview", 1)
    assert not A.is_forward("interview", 1, "received", None)
    assert A.is_forward("interview", 1, "interview", 2)
    assert not A.is_forward("interview", 2, "interview", 2)
    assert not A.is_forward("interview", 1, "interview", None)
    assert not A.is_forward("rejected", None, "offer", None)


def test_create_from_job_copies_and_is_unique(conn):
    jid = insert_job(conn)
    a = A.get(conn, A.create_from_job(conn, jid))
    assert (a["company"], a["title"], a["url"], a["stage"]) == ("Bosch", "Image Processing Engineer", "https://jobs.example/1", "applied")
    assert conn.execute("SELECT status FROM jobs").fetchone()[0] == "applied"
    with pytest.raises(ValueError, match="exists"):
        A.create_from_job(conn, jid)


def test_set_stage_records_event_and_unread(conn):
    i = A.create_manual(conn, "Bosch", "Dev", "")
    A.set_stage(conn, i, "interview", 2, source="mail", summary_tr="Davet", mail=MAIL)
    a = A.get(conn, i)
    assert (a["stage"], a["interview_round"], a["unread"], a["closed"]) == ("interview", 2, 1, 0)
    ev = next(e for e in a["events"] if e["mail_msgid"] == "m1")
    assert (ev["stage"], ev["round"], ev["at"]) == ("interview", 2, MAIL["date"])
    assert A.list_apps(conn, "all", "", 1, 9, NOW, 30)["items"][0]["last_summary"] == "Davet"
    A.set_stage(conn, i, "rejected")
    assert A.get(conn, i)["closed"] == 1


def test_old_mail_does_not_move_last_event_back(conn):
    i = A.create_manual(conn, "Bosch", "Dev", "")
    before = A.get(conn, i)["last_event_at"]
    A.set_stage(conn, i, "received", source="mail", mail={**MAIL, "date": "2020-01-01T00:00:00+00:00"})
    assert A.get(conn, i)["last_event_at"] == before


def test_silent_is_computed(conn):
    i = A.create_manual(conn, "Bosch", "Dev", "")
    age(conn, i, 31)
    a = A.get(conn, i)
    assert A.is_silent(a, NOW, 30)
    assert not A.is_silent({**a, "closed": 1}, NOW, 30)
    assert not A.is_silent(a, NOW, 40)


def test_list_filters(conn):
    A.create_manual(conn, "Bosch", "Dev", "")
    silent = A.create_manual(conn, "Ford", "Dev", "")
    age(conn, silent, 45)
    done = A.create_manual(conn, "Togg", "Dev", "")
    A.set_stage(conn, done, "rejected")
    n = lambda s, q="": [x["company"] for x in A.list_apps(conn, s, q, 1, 20, datetime.now(timezone.utc), 30)["items"]]
    assert n("ongoing") == ["Bosch"] and n("silent") == ["Ford"] and n("done") == ["Togg"]
    assert len(n("all")) == 3 and n("all", "for") == ["Ford"]
    p = A.list_apps(conn, "all", "", 2, 2, datetime.now(timezone.utc), 30)
    assert (p["total"], p["pages"], len(p["items"])) == (3, 2, 1)


def test_migrate_applied_jobs(conn):
    insert_job(conn, id="x:1", status="applied")
    insert_job(conn, id="x:2", status="applied", url="https://jobs.example/2")
    insert_job(conn, id="x:3")
    assert A.migrate_applied_jobs(conn) == 2
    assert A.migrate_applied_jobs(conn) == 0


def test_delete_if_untouched(conn):
    a = A.create_from_job(conn, insert_job(conn))
    A.add_note_event(conn, a, "Not", MAIL)
    assert not A.delete_if_untouched(conn, a)
    b = A.create_manual(conn, "Ford", "Dev", "")
    assert A.delete_if_untouched(conn, b) and A.get(conn, b) is None


def test_new_application_adopts_earlier_unmatched_mail(conn):
    # the confirmation mail often arrives before the user presses "Başvurdum"
    for mid, company in (("m1", "Robert Bosch GmbH"), ("m2", "Ford")):
        conn.execute("INSERT INTO mail_seen (msgid, result, company, stage, seen_at) VALUES (?, 'unmatched', ?, 'received', ?)", (mid, company, A.now_iso()))
    i = A.create_manual(conn, "Bosch", "Dev", "")
    rows = {r["msgid"]: (r["result"], r["application_id"]) for r in conn.execute("SELECT * FROM mail_seen")}
    assert rows == {"m1": ("suggested", i), "m2": ("unmatched", None)}


@pytest.mark.parametrize("company,text,ok", [
    ("Bosch", "no-reply@boschgroup.com", True), ("Türk Telekom A.Ş.", "TURK TELEKOM kariyer", True),
    ("İş Bankası", "iş bankası başvurunuz", True), ("EY", "they replied", False), ("EY", "EY Careers", True), ("", "x", False), (None, "x", False)])
def test_company_in(company, text, ok):
    assert A.company_in(company, text) is ok


@pytest.mark.parametrize("legal,text", [("Bosch Sanayi ve Ticaret A.Ş.", "Bosch İK"), ("Siemens San. ve Tic. A.Ş.", "Siemens"), ("ZF Lastik Ltd. Şti.", "ZF Lastik")])
def test_turkish_legal_names(legal, text):
    assert A.company_in(legal, text)


def test_undo_keeps_application_with_notes(conn):
    i = A.create_from_job(conn, insert_job(conn))
    conn.execute("UPDATE applications SET notes='ara'")
    assert not A.delete_if_untouched(conn, i)
