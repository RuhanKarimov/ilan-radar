import pytest

from app import llm
from app.mail import classify as K

BOSCH = {"id": 1, "company": "Bosch", "title": "Image Processing Engineer", "stage": "applied", "interview_round": None, "closed": 0, "applied_at": "2026-12-01"}
BOSCH2 = {**BOSCH, "id": 2, "title": "Embedded Engineer"}
FORD = {**BOSCH, "id": 3, "company": "Ford", "title": "Dev"}


def mail(**kw):
    return {"msgid": "m", "uid": 1, "from_name": "Bosch HR", "from_addr": "hr@bosch.com", "subject": "Your application",
            "date": "2026-12-20T10:00:00+00:00", "text": "Image Processing Engineer interview", **kw}


def res(**kw):
    return {"is_application_update": True, "application_id": 1, "stage": "interview", "interview_round": 1, "confidence": 90,
            "company": "Bosch", "title": "Image Processing Engineer", "summary_tr": "Davet", **kw}


def act(r, m=None, apps=(BOSCH, FORD)):
    return K.decide(r, m or mail(), list(apps))["action"]


@pytest.mark.parametrize("m,expected", [
    (mail(), True),
    (mail(from_name="", from_addr="no-reply@myworkday.com", subject="Update"), True),
    (mail(from_name="X", from_addr="a@x.com", subject="Başvurunuz hakkında", text=""), True),
    (mail(from_name="X", from_addr="a@x.com", subject="Hello", text="Unfortunately, we will not move forward with your application"), True),
    (mail(from_name="Shop", from_addr="a@shop.com", subject="Büyük indirim", text="Kampanya teklifi"), False),
    (mail(from_name="LinkedIn", from_addr="jobalerts-noreply@linkedin.com", subject="Bosch is hiring: your application"), False),
])
def test_prefilter(m, expected):
    assert K.prefilter(m, [BOSCH]) is expected


def test_high_confidence_forward_auto():
    d = K.decide(res(), mail(), [BOSCH, FORD])
    assert d == {"action": "auto", "application_id": 1, "stage": "interview", "round": 1}


def test_rejection_always_suggest():
    assert act(res(stage="rejected", confidence=100)) == "suggest"
    assert act(res(stage="withdrawn", confidence=100)) == "suggest"


def test_backward_mail_is_note():
    assert act(res(stage="received"), apps=[{**BOSCH, "stage": "interview", "interview_round": 1}]) == "note"


def test_closed_app_suggest():
    assert act(res(stage="offer"), apps=[{**BOSCH, "stage": "rejected", "closed": 1}]) == "suggest"


def test_company_missing_suggest():
    assert act(res(), mail(from_name="HR", from_addr="hr@other.com")) == "suggest"


def test_ats_sender_without_company_name_is_auto():
    assert act(res(company=""), mail(from_name="Careers", from_addr="x@myworkday.com")) == "auto"


def test_other_company_named_by_model_suggest():
    assert act(res(company="Siemens"), mail(from_name="Siemens", from_addr="x@myworkday.com")) == "suggest"


def test_two_same_company_ambiguous_suggest():
    assert act(res(), mail(text="interview"), [BOSCH, BOSCH2]) == "suggest"
    assert act(res(), mail(), [BOSCH, BOSCH2]) == "auto"


def test_confidence_bands():
    assert act(res(confidence=60)) == "suggest"
    assert act(res(confidence=39)) == "ignore"


def test_unknown_id_unmatched():
    assert act(res(application_id=77)) == "unmatched"
    assert act(res(application_id=None)) == "unmatched"


def test_not_update_ignored():
    assert act(res(is_application_update=False)) == "ignore"


def test_classify_builds_prompt(monkeypatch):
    seen = {}
    monkeypatch.setattr(K, "chat_json", lambda s, system, user, schema, **k: seen.update(user=user) or res())
    K.classify({}, mail(text="a" * 9000), [BOSCH, FORD])
    assert "1 | Bosch | Image Processing Engineer" in seen["user"] and "3 | Ford" in seen["user"]
    assert "a" * 3000 in seen["user"] and "a" * 3001 not in seen["user"]


def test_chat_json_holds_gpu_lock(monkeypatch):
    held = []

    class R:
        status_code = 200

        def json(self):
            return {"message": {"content": "{}"}}
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: held.append(llm.GPU_LOCK.locked()) or R())
    llm.chat_json({"llm": {"model": "m", "base_url": "x"}}, "", "", {})
    assert held == [True] and not llm.GPU_LOCK.locked()


def test_mail_older_than_application_suggest():
    assert act(res(), mail(date="2026-11-30T10:00:00+00:00")) == "suggest"
    assert act(res(), mail(date="2026-12-01T00:10:00+00:00")) == "auto"


def test_uncertain_results_reach_the_user():
    assert act(res(application_id=None, confidence=10)) == "unmatched"
    at_interview = [{**BOSCH, "stage": "interview", "interview_round": 1}]
    assert act(res(stage="received", confidence=50), apps=at_interview) == "suggest"


@pytest.mark.parametrize("subject", ["Başvurunu aldık", "Maalesef olumlu dönüş yapamıyoruz", "Unfortunately we decided", "Your assessment",
                                     "Application for Engineer", "Başvuru hakkında"])
def test_prefilter_keeps_plain_recruiting_subjects(subject):
    assert K.prefilter(mail(from_name="X", from_addr="a@x.com", subject=subject, text=""), [])
