import pytest
from fastapi.testclient import TestClient

from app import applications as A
from app import db, server
from job_factory import insert_job


@pytest.fixture
def client(tmpdb):
    return TestClient(server.app)


def add_mail(msgid="m1", result="suggested", app_id=None, stage="rejected", **kw):
    row = {"msgid": msgid, "result": result, "application_id": app_id, "stage": stage, "summary_tr": "Olumsuz dönüş",
           "mail_from": "Bosch HR <hr@bosch.com>", "mail_subject": "Başvurunuz", "received_at": "2026-12-20T10:00:00+00:00",
           "seen_at": db.now_iso(), **kw}
    with db.db() as c:
        c.execute(f"INSERT INTO mail_seen ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))


def manual(client, company="Bosch", url="https://b.example/1"):
    return client.post("/api/app", json={"company": company, "title": "Dev", "url": url, "category": "job"}).json()["id"]


def job(client, status):
    return client.post("/api/job/status?id=x:1", json={"status": status})


def test_apply_button_creates_app(client):
    with db.db() as c:
        insert_job(c)
    assert job(client, "applied").status_code == 200
    items = client.get("/api/apps").json()["items"]
    assert [(i["company"], i["stage_label"]) for i in items] == [("Bosch", "Başvurdum")]
    assert job(client, "applied").status_code == 409


def test_unapply_removes_untouched_app(client):
    with db.db() as c:
        insert_job(c)
    job(client, "applied")
    assert job(client, "new").status_code == 200
    assert client.get("/api/apps?status=all").json()["total"] == 0
    assert client.get("/api/job?id=x:1").json()["status"] == "new"


@pytest.mark.parametrize("target", ["new", "hidden"])
def test_unapply_blocked_after_mail_event(client, target):
    with db.db() as c:
        insert_job(c)
        A.set_stage(c, A.create_from_job(c, "x:1"), "received", source="mail")
    assert job(client, target).status_code == 409
    assert client.get("/api/job?id=x:1").json()["status"] == "applied"


def test_unknown_job_404(client):
    assert client.post("/api/job/status?id=nope", json={"status": "applied"}).status_code == 404


def test_manual_add_duplicate_url_409(client):
    manual(client)
    r = client.post("/api/app", json={"company": "B", "title": "D", "url": "https://b.example/1"})
    assert r.status_code == 409
    assert client.post("/api/app", json={"company": " ", "title": "D"}).status_code == 400


def test_suggestion_accept(client):
    i = manual(client)
    add_mail(app_id=i)
    assert client.get("/api/apps").json()["items"][0]["pending_suggestion"]["stage_label"] == "Reddedildi"
    assert client.post("/api/app/suggestion", json={"msgid": "m1", "accept": True}).status_code == 200
    d = client.get(f"/api/app?id={i}").json()
    assert (d["stage"], d["closed"], d["unread"]) == ("rejected", 1, 0)
    assert any(e["mail_msgid"] == "m1" and e["mail_from"] == "Bosch HR <hr@bosch.com>" for e in d["events"])
    assert client.post("/api/app/suggestion", json={"msgid": "m1", "accept": True}).status_code == 404


def test_suggestion_dismiss(client):
    i = manual(client)
    add_mail(app_id=i)
    client.post("/api/app/suggestion", json={"msgid": "m1", "accept": False})
    d = client.get(f"/api/app?id={i}").json()
    assert d["stage"] == "applied" and d["pending_suggestion"] is None


def test_accepting_older_stage_does_not_move_back(client):
    i = manual(client)
    client.post("/api/app/stage", json={"id": i, "stage": "interview", "round": 2})
    add_mail(app_id=i, stage="received")
    client.post("/api/app/suggestion", json={"msgid": "m1", "accept": True})
    d = client.get(f"/api/app?id={i}").json()
    assert (d["stage"], d["interview_round"]) == ("interview", 2)
    assert any(e["mail_msgid"] == "m1" for e in d["events"])


def test_unmatched_add_and_dismiss(client):
    add_mail("m1", "unmatched", stage="interview", round=1, company="Ford", title="Engineer")
    add_mail("m2", "unmatched", stage="received")
    assert len(client.get("/api/apps/unmatched").json()["items"]) == 2
    i = client.post("/api/apps/unmatched/add", json={"msgid": "m1"}).json()["id"]
    d = client.get(f"/api/app?id={i}").json()
    assert (d["company"], d["title"], d["stage"]) == ("Ford", "Engineer", "interview")
    client.post("/api/apps/unmatched/dismiss", json={"msgid": "m2"})
    assert client.get("/api/apps/unmatched").json()["items"] == []


def test_detail_clears_unread_and_status_counts(client):
    i = manual(client)
    with db.db() as c:
        A.set_stage(c, i, "received", source="mail")
    assert client.get("/api/status").json()["apps_unread"] == 1
    client.get(f"/api/app?id={i}")
    assert client.get("/api/status").json()["apps_unread"] == 0


def test_stage_and_notes_validation(client):
    i = manual(client)
    assert client.post("/api/app/stage", json={"id": i, "stage": "bogus"}).status_code == 400
    assert client.post("/api/app/stage", json={"id": 999, "stage": "offer"}).status_code == 404
    client.post("/api/app/notes", json={"id": i, "notes": "ara"})
    assert client.get(f"/api/app?id={i}").json()["notes"] == "ara"


def test_manual_add_with_date(client):
    r = client.post("/api/app", json={"company": "B", "title": "D", "applied_at": "2026-12-01"})
    assert client.get(f"/api/app?id={r.json()['id']}").json()["applied_at"].startswith("2026-12-01")
    assert client.post("/api/app", json={"company": "B", "title": "D", "applied_at": "dün"}).status_code == 400


def test_older_suggestion_does_not_reopen_rejected(client):
    i = manual(client)
    add_mail("old", app_id=i, stage="interview", received_at="2026-11-10T10:00:00+00:00")
    add_mail("new", app_id=i, stage="rejected", received_at="2026-12-10T10:00:00+00:00")
    assert client.get("/api/apps").json()["items"][0]["pending_suggestion"]["msgid"] == "old"
    for m in ("new", "old"):
        client.post("/api/app/suggestion", json={"msgid": m, "accept": True})
    d = client.get(f"/api/app?id={i}").json()
    assert (d["stage"], d["closed"]) == ("rejected", 1)
    add_mail("later", app_id=i, stage="interview", received_at="2026-12-15T10:00:00+00:00")
    client.post("/api/app/suggestion", json={"msgid": "later", "accept": True})
    assert client.get(f"/api/app?id={i}").json()["stage"] == "interview"


def test_edit_application(client):
    i = manual(client, company="Bsoch")
    add_mail("u", "unmatched", company="Bosch", stage="received")
    assert client.put("/api/app", json={"id": i, "company": "Bosch", "title": "Engineer", "url": ""}).status_code == 200
    d = client.get(f"/api/app?id={i}").json()
    assert (d["company"], d["title"]) == ("Bosch", "Engineer") and d["pending_suggestion"]["msgid"] == "u"
    assert client.put("/api/app", json={"id": i, "company": " ", "title": "E", "url": ""}).status_code == 400


def test_delete_application(client):
    with db.db() as c:
        insert_job(c)
        i = A.create_from_job(c, "x:1")
        A.set_stage(c, i, "received", source="mail")
    add_mail(app_id=i)
    assert client.delete(f"/api/app?id={i}").status_code == 200
    assert client.get("/api/apps?status=all").json()["total"] == 0
    assert client.get("/api/job?id=x:1").json()["status"] == "new"
    assert [m["msgid"] for m in client.get("/api/apps/unmatched").json()["items"]] == ["m1"]
    assert client.delete(f"/api/app?id={i}").status_code == 404


def test_settings_reset_keeps_gmail_check_on(client):
    client.put("/api/mail/secret", json={"email": "jane@example.com", "app_password": "x"})
    assert client.post("/api/settings/reset").json()["mail"]["enabled"] is True
    client.delete("/api/mail/secret")
    assert client.post("/api/settings/reset").json()["mail"]["enabled"] is False
