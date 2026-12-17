"""Puzzle-style CV builder.

The CV is assembled ONLY from pieces in data/profile.json. The local LLM may choose which pieces to use and in
which order (all choices are constrained to enum IDs and validated), but it cannot write new claims.
"""
import logging
import re

from .. import filters
from ..llm import LLMUnavailable, chat_json
from . import ats as atsmod

log = logging.getLogger("cv")

MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "tr": ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"],
}
PRESENT = {"en": "Present", "tr": "Devam ediyor"}
MAX_PROJECTS = {"ml": 2, "academic": 2}


def _all_bullets(profile):
    for sec in ("experience", "projects"):
        for item in profile[sec]:
            for b in item["bullets"]:
                yield sec, item, b


def _kw_in(text_l: str, term: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])", text_l) is not None


def skill_matches(profile, job_text: str) -> list:
    t = job_text.lower()
    out = []
    for s in profile["skills"]:
        names = [s["name"]] + s.get("aliases", [])
        if any(len(n) > 1 and _kw_in(t, n) for n in names):
            out.append(s["name"])
    return out


def choose_lang(job: dict) -> str:
    if job.get("category") == "scholarship":
        if job.get("lang") == "tr" or re.search(r"türkiye|turkey|tübitak|ytb|yök|türk", " ".join(
                [job.get("company") or "", job.get("location") or "", job.get("title") or ""]), re.I):
            return "tr"
    return "en"


def _fmt_date(ym: str | None, lang: str, style: str) -> str:
    if not ym:
        return PRESENT[lang]
    if len(ym) == 4:
        return ym
    y, m = ym.split("-")
    if style == "numeric":
        return f"{m}/{y}"
    return f"{MONTHS[lang][int(m) - 1]} {y}"


# ---------------------------------------------------------------- LLM-assisted selection
def _llm_select(settings, profile, job, track_hint):
    bullet_ids = [b["id"] for _, _, b in _all_bullets(profile)]
    skill_names = [s["name"] for s in profile["skills"]]
    schema = {
        "type": "object",
        "properties": {
            "track": {"type": "string", "enum": list(profile["headlines"].keys())},
            "bullet_ids": {"type": "array", "items": {"type": "string", "enum": bullet_ids}, "minItems": 4, "maxItems": 12},
            "skills_priority": {"type": "array", "items": {"type": "string", "enum": skill_names}, "minItems": 8, "maxItems": 30},
            "projects_first": {"type": "boolean"},
        },
        "required": ["track", "bullet_ids", "skills_priority", "projects_first"],
    }
    pieces = "\n".join(f"[{b['id']}] ({item.get('org') or item['name']['en']}) {b['en']}" for _, item, b in _all_bullets(profile))
    system = ("You tailor a CV by SELECTING and ORDERING existing pieces. You cannot write new text. "
              "Pick the track whose headline/summary fits the posting best, choose the most relevant bullet IDs "
              "(most relevant first; keep at least one bullet for every experience and project), and order the candidate's "
              "skills so that skills the posting asks for come first. Only use given IDs and skill names. JSON only.")
    user = (f"POSTING\nTitle: {job['title']}\nCompany: {job.get('company')}\nDescription:\n{(job.get('description') or '')[:3500]}\n\n"
            f"TRACKS: {', '.join(profile['headlines'].keys())} (hint: {track_hint})\n"
            f"BULLET PIECES:\n{pieces}\n\nSKILLS: {', '.join(skill_names)}")
    return chat_json(settings, system, user, schema, temperature=0.1)


# ---------------------------------------------------------------- deterministic fallback
def _rule_select(profile, job, track):
    text = ((job.get("title") or "") + " " + (job.get("description") or "")).lower()
    matched = set(skill_matches(profile, text))

    def bscore(b):
        s = 3 if track in b["tracks"] else 0
        s += sum(1 for m in matched if m.lower() in b["en"].lower())
        return s

    ids = [b["id"] for _, _, b in sorted(_all_bullets(profile), key=lambda x: -bscore(x[2])) if bscore(b) > 0]
    skills = sorted((s for s in profile["skills"]), key=lambda s: (s["name"] not in matched, track not in s["tracks"]))
    return {"track": track, "bullet_ids": ids, "skills_priority": [s["name"] for s in skills],
            "projects_first": track in ("embedded",)}


def _validate(sel, profile, track):
    bullets = {b["id"]: b for _, _, b in _all_bullets(profile)}
    skills = {s["name"] for s in profile["skills"]}
    sel["track"] = sel.get("track") if sel.get("track") in profile["headlines"] else track
    sel["bullet_ids"] = [i for i in dict.fromkeys(sel.get("bullet_ids", [])) if i in bullets]
    sel["skills_priority"] = [s for s in dict.fromkeys(sel.get("skills_priority", [])) if s in skills]
    # every item keeps its track-relevant bullets (LLM order first), at least one bullet, and a sane maximum
    tr = sel["track"]
    track_set = {"ml", "embedded", "academic"} if tr == "academic" else {tr}
    primary = {"embedded": "esp32", "java": "ehalisaha", "ml": "ilanradar"}.get(tr)
    for sec, default_cap in (("experience", 4), ("projects", 2)):
        for item in profile[sec]:
            cap = (3 if tr == "ml" else 4) if item["id"] == primary else default_cap
            ids = [b["id"] for b in item["bullets"]]
            chosen = [i for i in sel["bullet_ids"] if i in ids]
            for b in item["bullets"]:
                if set(b["tracks"]) & track_set and b["id"] not in chosen and not b.get("short_of"):
                    chosen.append(b["id"])
            chosen = [i for i in chosen if not (set(bullets[i].get("short_of", [])) & set(chosen))]
            if not chosen:
                chosen = [next((b["id"] for b in item["bullets"] if set(b["tracks"]) & track_set), ids[0])]
            keep = set(chosen[:cap])
            sel["bullet_ids"] = [i for i in sel["bullet_ids"] if i not in ids or i in keep] + \
                                [i for i in chosen[:cap] if i not in sel["bullet_ids"]]
    # one-page budget: ML/academic CVs keep only the most relevant projects (the primary one always stays)
    limit = MAX_PROJECTS.get(tr)
    if limit and len(profile["projects"]) > limit:
        rel_tracks = {"ml", "academic"} if tr == "academic" else {tr}

        def relevance(it):
            n = sum(1 for b in it["bullets"] if set(b["tracks"]) & rel_tracks and not b.get("short_of"))
            return (it["id"] == primary, n, -profile["projects"].index(it))

        kept = sorted(profile["projects"], key=relevance, reverse=True)[:limit]
        dropped = {b["id"] for it in profile["projects"] if it not in kept for b in it["bullets"]}
        sel["bullet_ids"] = [i for i in sel["bullet_ids"] if i not in dropped]
    # drop short bullets when their long versions are present
    chosen = set(sel["bullet_ids"])
    sel["bullet_ids"] = [i for i in sel["bullet_ids"]
                         if not (set(bullets[i].get("short_of", [])) & chosen)]
    return sel


# ---------------------------------------------------------------- assemble
def build(job: dict, profile: dict, settings: dict, lang: str | None = None, use_llm: bool = True) -> dict:
    lang = lang or choose_lang(job)
    ats_key = atsmod.detect(job)
    ats = atsmod.ATS[ats_key]
    llm_info = job.get("llm") or {}
    track = llm_info.get("track") if llm_info.get("track") in profile["headlines"] else None
    if job.get("category") == "scholarship":
        track = "academic"
    track = track or filters.best_track((job.get("title") or "") + " " + (job.get("description") or ""))
    if track == "general":
        track = "java"

    sel, used_llm = None, False
    if use_llm and settings["llm"].get("enabled", True):
        try:
            sel = _llm_select(settings, profile, job, track)
            used_llm = True
        except (LLMUnavailable, Exception) as e:  # noqa: BLE001 - any LLM failure falls back to rules
            log.warning("LLM selection failed, using rules: %s", e)
    if sel is None:
        sel = _rule_select(profile, job, track)
    if job.get("category") == "scholarship":
        sel["track"] = "academic"
    sel = _validate(sel, profile, track)
    track = sel["track"]

    order = {bid: i for i, bid in enumerate(sel["bullet_ids"])}
    style = ats["date_style"]

    def items(section):
        out = []
        for item in profile[section]:
            bl = [b for b in item["bullets"] if b["id"] in order]
            bl.sort(key=lambda b: order[b["id"]])
            if not bl:
                continue  # item left out of this CV (one-page budget)
            out.append((min(order[b["id"]] for b in bl), item, bl))
        out.sort(key=lambda x: x[0]) if section == "projects" else None
        return out

    experience = [{
        "title": it["title"][lang], "org": it["org_tr"] if lang == "tr" else it["org"], "location": it["location"][lang],
        "dates": f"{_fmt_date(it['start'], lang, style)} – {_fmt_date(it['end'], lang, style)}",
        "bullets": [b[lang] for b in bl],
    } for _, it, bl in items("experience")]
    projects = [{"name": it["name"][lang], "meta": it["meta"][lang], "bullets": [b[lang] for b in bl]} for _, it, bl in items("projects")]

    # skills: grouped, groups ordered by first-priority skill; only skills relevant to track or posting
    job_text = (job.get("title") or "") + " " + (job.get("description") or "")
    matched = skill_matches(profile, job_text)
    prio = {n: i for i, n in enumerate(sel["skills_priority"])}
    keep = [s for s in profile["skills"] if s["name"] in matched or track in s["tracks"]
            or (track == "academic" and set(s["tracks"]) & {"ml", "embedded"})]
    keep.sort(key=lambda s: (s["name"] not in matched, prio.get(s["name"], 999)))
    groups: dict = {}
    for s in keep:
        groups.setdefault(s["group"], []).append(s["name"])
    skill_lines = [{"label": profile["skill_groups"][g][lang], "items": v} for g, v in groups.items()]

    c = profile["contact"]
    contact = [c["location"][lang], c["phone"], c["email"], c["linkedin"], c["github"]]
    edu = [{
        "school": e["school_tr"] if lang == "tr" else e["school"], "degree": e["degree"][lang],
        "dates": f"{e['start']} – {e['end'] or PRESENT[lang]}", "gpa": e.get("gpa"),
    } for e in profile["education"]]

    missing = llm_info.get("missing_tr") or []
    return {
        "lang": lang, "ats": ats_key, "ats_name": ats["name"], "recommended_format": ats["format"], "tips_tr": ats["tips_tr"],
        "track": track, "used_llm": used_llm,
        "name": c["name"], "headline": profile["headlines"][track][lang], "contact": contact,
        "nationality": c["nationality"][lang] if (lang == "tr" or track in ("academic", "embedded")) else None,
        "summary": profile["summaries"][track][lang],
        "skills": skill_lines,
        "experience": experience, "projects": projects, "projects_first": track in ("embedded", "java"),
        "education": edu, "education_first": track == "academic",
        "certifications": [f"{x['name']} ({x['year']})" for x in profile["certifications"]],
        "languages": [l[lang] for l in profile["languages"]],
        "exp_heading": ats["exp_heading"],
        "matched_keywords": matched,
        "missing_tr": missing,
    }
