import pytest
from fastapi.testclient import TestClient

from app import applications as A
from app import config, db, notify, server
from app.llm import LLMUnavailable
from app.mail import reader, runner

PW = "abcdefghijklmnop"


def mail(uid, msgid=None, **kw):
    return {"msgid": msgid or f"m{uid}", "uid": uid, "from_name": "Bosch HR", "from_addr": "hr@bosch.com",
            "subject": "Your application", "date": db.now_iso(), "text": "Dev interview", **kw}


def res(**kw):
    return {"is_application_update": True, "application_id": 1, "stage": "interview", "interview_round": None, "confidence": 95,
            "company": "Bosch", "title": "Dev", "summary_tr": "Mülakata davet", **kw}


@pytest.fixture
def env(tmpdb):
    runner.MAIL_STATE.update(running=False, last_check=None, error=None, queued=False)
    getattr(runner, "_failures", {}).clear()
    config.save_mail_secret("jane@example.com", PW)
    with db.db() as c:
        A.create_manual(c, "Bosch", "Dev", "")
    return config.load_settings()


def run(env, mails, classify, toasts=None):
    def fetch(addr, pw, state, days):
        assert (addr, pw) == ("jane@example.com", PW)
        new = [m for m in mails if not state or m["uid"] > state["last_uid"]]
        return new, {"folder": "f", "uidvalidity": 1, "last_uid": max([m["uid"] for m in mails], default=0)}
    return runner.check_mail(env, fetch=fetch, classify_fn=classify, notify_fn=lambda *a: toasts is not None and toasts.append(a))


def rows(sql):
    with db.db() as c:
        return [dict(r) for r in c.execute(sql)]


def test_auto_updates_stage_and_toasts(env):
    toasts = []
    n = run(env, [mail(5)], lambda *a: res(), toasts)
    assert n["auto"] == 1
    a = rows("SELECT * FROM applications")[0]
    assert (a["stage"], a["unread"]) == ("interview", 1)
    assert len(toasts) == 1 and "Bosch" in toasts[0][1] and "Mülakat" in toasts[0][1]
    assert rows("SELECT last_uid FROM mail_state") == [{"last_uid": 5}]


def test_toast_setting_off(env):
    toasts = []
    env["mail"]["toast"] = False
    run(env, [mail(5)], lambda *a: res(), toasts)
    assert toasts == []


def test_rejection_becomes_suggestion(env):
    run(env, [mail(5)], lambda *a: res(stage="rejected"))
    assert rows("SELECT stage FROM applications") == [{"stage": "applied"}]
    r = rows("SELECT * FROM mail_seen")[0]
    assert (r["result"], r["application_id"], r["stage"], r["mail_from"]) == ("suggested", 1, "rejected", "Bosch HR <hr@bosch.com>")


def test_unmatched_and_ignored(env):
    news = mail(6, from_name="Shop", from_addr="a@shop.com", subject="Sale", text="buy")
    run(env, [mail(5), news], lambda *a: res(application_id=None, company="Ford"))
    assert {r["msgid"]: r["result"] for r in rows("SELECT * FROM mail_seen")} == {"m5": "unmatched", "m6": "ignored"}


def test_seen_mail_not_reclassified(env):
    calls = []
    f = lambda *a: calls.append(1) or res()
    run(env, [mail(5)], f)
    with db.db() as c:
        c.execute("DELETE FROM mail_state")  # e.g. UIDVALIDITY changed: the same mails come back
    run(env, [mail(5)], f)
    assert len(calls) == 1


def test_llm_down_not_marked_seen(env):
    def down(s, m, apps):
        if m["uid"] == 6:
            raise LLMUnavailable("x")
        return res()
    run(env, [mail(5), mail(6)], down)
    assert [r["msgid"] for r in rows("SELECT msgid FROM mail_seen")] == ["m5"]
    assert rows("SELECT last_uid FROM mail_state") == [{"last_uid": 5}]
    assert "Qwen" in runner.MAIL_STATE["error"]
    run(env, [mail(5), mail(6)], lambda *a: res(interview_round=2))
    assert len(rows("SELECT * FROM mail_seen")) == 2 and runner.MAIL_STATE["error"] is None


def test_bad_model_answer_goes_to_unmatched(env):
    def bad(*a):
        raise ValueError("not json")
    run(env, [mail(5)], bad)
    r = rows("SELECT * FROM mail_seen")[0]
    assert (r["result"], r["mail_subject"]) == ("unmatched", "Your application")


@pytest.mark.parametrize("exc", [reader.AuthError("Gmail girişi reddedildi"), OSError("x " + PW)])
def test_fetch_error_recorded_without_secret(env, exc):
    def fetch(*a):
        raise exc
    runner.check_mail(env, fetch=fetch, notify_fn=lambda *a: None)
    assert runner.MAIL_STATE["error"] and PW not in runner.MAIL_STATE["error"] and not runner.MAIL_STATE["running"]
    r = TestClient(server.app).get("/api/status")
    assert r.json()["mail"]["error"] and PW not in r.text


def test_mail_api_never_returns_password(tmpdb, monkeypatch):
    client = TestClient(server.app)
    assert client.post("/api/mail/check").status_code == 400
    assert client.put("/api/mail/secret", json={"email": "jane@example.com", "app_password": "abcd efgh ijkl mnop"}).status_code == 200
    assert config.load_mail_secret()["app_password"] == PW
    r = client.get("/api/mail")
    assert r.json()["has_password"] is True and r.json()["email"] == "jane@example.com"
    assert "efgh" not in r.text and "efgh" not in client.get("/api/settings").text
    assert client.get("/api/settings").json()["mail"]["enabled"] is True
    assert client.post("/api/mail/check").json() == {"queued": True}
    client.delete("/api/mail/secret")
    assert client.get("/api/mail").json()["has_password"] is False
    assert client.put("/api/mail/secret", json={"email": "jane", "app_password": "x"}).status_code == 400


def test_cursor_belongs_to_one_address(env):
    run(env, [mail(5)], lambda *a: res())
    states = []

    def fetch(addr, pw, state, days):
        states.append((addr, state and state["last_uid"]))
        return [], {"folder": "f", "uidvalidity": 1, "last_uid": 9}
    client = TestClient(server.app)
    for addr in ("jane@example.com", "other@example.com"):
        client.delete("/api/mail/secret")
        client.put("/api/mail/secret", json={"email": addr, "app_password": PW})
        runner.check_mail(env, fetch=fetch, notify_fn=lambda *a: None)
    assert states == [("jane@example.com", 5), ("other@example.com", None)]


def test_mail_qwen_always_fails_on_does_not_block_the_rest(env, monkeypatch):
    monkeypatch.setattr(runner, "available", lambda s: True)

    def flaky(s, m, apps):
        if m["uid"] == 6:
            raise LLMUnavailable("timeout")
        return res(application_id=None)
    for _ in range(3):
        run(env, [mail(5), mail(6), mail(7)], flaky)
    assert {r["msgid"]: r["result"] for r in rows("SELECT * FROM mail_seen")} == {"m5": "unmatched", "m6": "unmatched", "m7": "unmatched"}


def test_ollama_down_never_gives_up_on_a_mail(env, monkeypatch):
    monkeypatch.setattr(runner, "available", lambda s: False)

    def down(*a):
        raise LLMUnavailable("x")
    for _ in range(5):
        run(env, [mail(5)], down)
    assert rows("SELECT * FROM mail_seen") == []


def test_toast_text_is_not_part_of_the_script(monkeypatch):
    seen = {}
    monkeypatch.setattr(notify.subprocess, "run", lambda args, **kw: seen.update(args=args, env=kw["env"]))
    notify.toast("T", 'x"; Remove-Item C:\\ #')
    assert not any("Remove-Item" in a for a in seen["args"]) and "Remove-Item" in seen["env"]["IR_BODY"]


def test_toast_failure_is_swallowed(monkeypatch):
    def boom(*a, **k):
        raise OSError("no powershell")
    monkeypatch.setattr(notify.subprocess, "run", boom)
    notify.toast("T", "B")
