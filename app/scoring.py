"""Qwen-based matching: score each posting against the profile and explain why (in Turkish)."""
import json
import logging
import re

from . import db
from .filters import INTERN_RX, SCHOLAR_RX
from .llm import LLMUnavailable, available, chat_json

log = logging.getLogger("scoring")

SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "minimum": 0, "maximum": 100},
        "category": {"type": "string", "enum": ["job", "internship", "scholarship"]},
        "track": {"type": "string", "enum": ["java", "ml", "embedded", "academic", "general"]},
        "eligible": {"type": "boolean"},
        "location_ok": {"type": "boolean"},
        "is_new_grad_friendly": {"type": "boolean"},
        "employment_type": {"type": "string", "enum": ["full-time", "part-time", "freelance", "contract", "internship", "scholarship", "unknown"]},
        "english_requirement": {"type": "string", "enum": ["none", "basic", "intermediate", "fluent"]},
        "deadline": {"type": "string"},
        "reasons_tr": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "missing_tr": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "matched_keywords": {"type": "array", "items": {"type": "string"}, "maxItems": 15},
    },
    "required": ["score", "category", "track", "eligible", "location_ok", "is_new_grad_friendly", "employment_type",
                 "english_requirement", "deadline", "reasons_tr", "missing_tr", "matched_keywords"],
}

SYSTEM_TEMPLATE = """You are a strict career-matching assistant for one candidate. Judge how well a posting fits the candidate.
Rules:
- Use ONLY the candidate facts given. Never assume skills or experience the candidate does not list.
- score: 0-100. 80+ = strong fit and eligible; 50-79 = reasonable; <40 = poor fit or not eligible.
- Penalise heavily: senior roles (3+ years required), roles needing skills the candidate lacks entirely, postings not open to someone living in {home}.
- location_ok: true if remote work from {country} is allowed, or the office is in {onsite}, or the office is in {big_cities} AND the employer is a large well-known company. false if remote is restricted to other countries.
- eligible: for scholarships, true only if the candidate ({status}; citizenship: {citizenship}; living in {home}) can apply; for jobs, true if the requirements are realistic for a new graduate.
- Scholarships: if the text requires a citizenship the candidate does not have (e.g. T.C. vatandaşı) or targets other nationalities/countries only, eligible=false and score<=20. Doctoral-only or postdoc-only programmes: eligible=false. Programmes that require starting a NEW degree (admission scholarships) are possible but score at most 60. Conferences/summits/short events: at most 55. Do not guess nationality rules that are not written in the text.
- category: internship for internships/staj; scholarship for scholarships/fellowships/grants; otherwise job (graduate programs are jobs).
- english_requirement: what the posting requires (candidate has {english} English).
- deadline: application deadline as YYYY-MM-DD if stated, else "".
- reasons_tr and missing_tr: short Turkish sentences. missing_tr lists requirements the candidate does NOT meet.
- matched_keywords: exact skill/keyword strings from the posting that the candidate really has (from the candidate facts only).
Answer with JSON only."""


def system_prompt(settings: dict, profile: dict) -> str:
    f = profile["facts_for_matching"]
    loc = settings.get("location", {})
    home = profile["contact"]["location"]["en"]
    return SYSTEM_TEMPLATE.format(
        home=home, country=home.split(",")[-1].strip(), status=f["current_status"], citizenship=f["citizenship"],
        english=f["english_level"], onsite=" or ".join(loc.get("onsite_cities") or [home.split(",")[0]]),
        big_cities=" or ".join(dict.fromkeys(loc.get("big_company_cities") or ["(none)"])))


def profile_brief(profile: dict) -> str:
    skills = ", ".join(s["name"] for s in profile["skills"])
    f = profile["facts_for_matching"]
    exp = []
    for e in profile["experience"]:
        exp.append(f"- {e['title']['en']} at {e['org']} ({e['start']} – {e['end'] or 'present'}): " + " ".join(b["en"] for b in e["bullets"][:4]))
    for p in profile["projects"]:
        exp.append(f"- Project {p['name']['en']}: " + " ".join(b["en"] for b in p["bullets"][:3]))
    return (f"Status: {f['current_status']}. Degree: {f['degree']}. Level: {f['experience_level']}. Citizenship: {f['citizenship']}. "
            f"Lives in {profile['contact']['location']['en']}. Languages: {'; '.join(l['en'] for l in profile['languages'])}.\n"
            f"Skills: {skills}\nExperience & projects:\n" + "\n".join(exp))


KEY_PARA_RX = re.compile(r"(vatanda|citizen|nationalit|uyruk|eligib|başvuru koşul|başvuru şart|kimler başvurabilir|şartlar|requirement|"
                         r"qualification|deadline|son başvuru|başvuru tarih|apply by|who can apply|ülke|countr)", re.I)
TR_CITIZEN_RX = re.compile(r"(T\.?\s?C\.?\s+vatanda|Türkiye Cumhuriyeti vatanda|Turkish citizen)", re.I)
FOREIGN_OK_RX = re.compile(r"(yabancı uyruklu[^.\n]{0,80}başvur|foreign (nationals|students|citizens)[^.\n]{0,60}(eligible|can apply|may apply))", re.I)


def desc_for_llm(desc: str, limit: int = 3500) -> str:
    """Beginning of the text plus the paragraphs that state eligibility/deadline (they are often far down)."""
    desc = desc or ""
    if len(desc) <= limit:
        return desc
    head = desc[:2000]
    extra = []
    for para in re.split(r"\n\s*\n|\n(?=•)", desc[2000:]):
        if KEY_PARA_RX.search(para):
            extra.append(para.strip()[:600])
        if sum(len(x) for x in extra) > limit - 2000:
            break
    return head + "\n…\n" + "\n".join(extra)[: limit - 2000]


TUBITAK_NATIONAL_RX = re.compile(r"^\s*22(10|11|13|14|44|50)\b")


def citizenship_block(job: dict) -> str | None:
    """Hard rule: Turkish-citizens-only programmes are not open to the candidate."""
    text = job.get("description") or ""
    if job.get("category") != "scholarship":
        return None
    if TR_CITIZEN_RX.search(text) and not FOREIGN_OK_RX.search(text):
        return "İlan T.C. vatandaşlığı şartı arıyor."
    if "TÜBİTAK" in (job.get("company") or "") and TUBITAK_NATIONAL_RX.search(job.get("title") or ""):
        return ("TÜBİTAK ulusal burs programları (2210/2211/2213/2214/2244/2250) genellikle T.C. vatandaşlığı şartı arar; "
                "başvurmadan önce çağrı metninden doğrula.")
    return None


def score_one(settings: dict, profile: dict, job: dict) -> dict:
    desc = desc_for_llm(job.get("description") or "")
    user = (f"CANDIDATE\n{profile_brief(profile)}\n\nPOSTING\nTitle: {job['title']}\nCompany: {job.get('company') or ''}\n"
            f"Location: {job.get('location') or ''} (work mode: {job.get('work_mode') or 'unknown'})\nSource: {job['source']}\n"
            f"Description:\n{desc}")
    return chat_json(settings, system_prompt(settings, profile), user, SCHEMA)


TAG_MAP = {"full-time": "Tam zamanlı", "part-time": "Yarı zamanlı", "freelance": "Freelance", "contract": "Sözleşmeli", "internship": "Staj"}


def _guard_category(job: dict, res: dict) -> str:
    """Qwen may move a posting to another list only when the text supports it."""
    new, old = res.get("category"), job["category"]
    if new == old or new not in ("job", "internship", "scholarship"):
        return old
    title = job.get("title") or ""
    if new == "internship" and not INTERN_RX.search(title):
        return old
    if new == "scholarship" and not (job["source"] == "scholarships" or SCHOLAR_RX.search(title)):
        return old
    if old == "scholarship" and job["source"] == "scholarships" and new != "scholarship":
        return old
    return new


def apply_result(c, job: dict, res: dict, old_tags: list):
    job_id = job["id"]
    res["category"] = _guard_category(job, res)
    tags = list(old_tags)
    if res["category"] != "internship" and "Staj" in tags:
        tags.remove("Staj")
    et = TAG_MAP.get(res.get("employment_type"))
    if et and et not in tags:
        tags.append(et)
    if res.get("is_new_grad_friendly") and res.get("category") != "scholarship" and "Yeni mezun" not in tags:
        tags.append("Yeni mezun")
    if res.get("english_requirement") == "fluent" and "Dil şartı yüksek" not in tags:
        tags.append("Dil şartı yüksek")
    score = int(res.get("score", 0))
    excluded, reason = 0, None
    if not res.get("location_ok", True) and res.get("category") != "scholarship":
        score = min(score, 25)
        excluded, reason = 1, "Qwen: konum/ülke uygun değil"
    block = citizenship_block(job)
    if block:
        res["eligible"] = False
        res["missing_tr"] = [block] + [m for m in res.get("missing_tr", []) if m != block]
        if "T.C. vatandaşlığı şartı" not in tags:
            tags.append("T.C. vatandaşlığı şartı")
        score = min(score, 20)
    if not res.get("eligible", True):
        score = min(score, 35)
    c.execute("UPDATE jobs SET llm_score=?, llm_json=?, llm_done=1, tags=?, category=?, excluded=MAX(excluded, ?), "
              "exclude_reason=COALESCE(exclude_reason, ?), updated_at=? WHERE id=?",
              (score, json.dumps(res, ensure_ascii=False), json.dumps(tags, ensure_ascii=False), res.get("category"),
               excluded, reason, db.now_iso(), job_id))


def score_pending(settings: dict, profile: dict, limit: int = 100, say=print, ids=None) -> int:
    if not available(settings):
        say(f"Qwen ({settings['llm']['model']}) bulunamadı; Ollama çalışıyor mu? Kaba puanlar kullanılıyor.")
        return 0
    with db.db() as c:
        if ids:
            rows = c.execute(f"SELECT * FROM jobs WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        else:
            # scholarships and internships are few and their keyword score is unreliable: score them first
            rows = c.execute("SELECT * FROM jobs WHERE llm_done=0 AND excluded=0 AND status!='hidden' AND description IS NOT NULL "
                             "AND length(description) > 80 ORDER BY (category='job') ASC, heuristic_score DESC LIMIT ?",
                             (limit,)).fetchall()
    done = 0
    for i, r in enumerate(rows, 1):
        job = dict(r)
        say(f"Qwen puanlıyor ({i}/{len(rows)}): {job['title'][:70]}")
        try:
            res = score_one(settings, profile, job)
        except LLMUnavailable as e:
            say(f"Qwen hatası: {e}")
            break
        except Exception as e:
            log.warning("scoring failed for %s: %s", job["id"], e)
            continue
        with db.db() as c:
            apply_result(c, job, res, json.loads(job.get("tags") or "[]"))
        done += 1
    return done
