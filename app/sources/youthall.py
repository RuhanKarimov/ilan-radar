"""Youthall (Türkiye): internships, new-graduate and talent programs of large companies."""
import re

from .. import http
from ..filters import title_relevant

BASE = "https://www.youthall.com"
LIST_PAGES = [
    "/tr/is-ilanlari/stajyer/",
    "/tr/is-ilanlari/yeni-mezun/",
    "/tr/is-ilanlari/management-trainee/",
    "/tr/is-ilanlari/bursa/",
    "/tr/is-ilanlari/istanbul-stajyer/",
    "/tr/is-ilanlari/genc-profesyonel/",
]
JOB_RX = re.compile(r'href="(?:https://www\.youthall\.com)?(/(?:tr|en)/[A-Za-z0-9._-]+/[a-z0-9-]+_\d+/?)"')
PROGRAM_RX = re.compile(r'href="(?:https://www\.youthall\.com)?(/tr/yetenek-programlari/[a-z0-9-]+)"')


def _loc(jp):
    locs = jp.get("jobLocation") or []
    if isinstance(locs, dict):
        locs = [locs]
    names = []
    for l in locs:
        a = (l or {}).get("address") or {}
        if isinstance(a, dict):
            names.append(a.get("addressLocality") or a.get("addressRegion") or "")
    return ", ".join(n for n in names if n)


def _parse(ctx, path, kind):
    url = BASE + path
    r = http.get(url, delay=ctx.delay)
    if not r or r.status_code != 200:
        return None
    jp = http.find_ld(r.text, "JobPosting", "Course", "EducationalOccupationalProgram")
    t = re.search(r"<title>([^<]+)</title>", r.text)
    page_title = t.group(1).split("|")[0].strip() if t else path
    if not jp:
        return None
    org = jp.get("hiringOrganization") or jp.get("provider") or {}
    company = org.get("name") if isinstance(org, dict) else ""
    if not company and " - " in page_title:
        company = page_title.split(" - ")[0]
    title = jp.get("title") or jp.get("name") or page_title
    remote = jp.get("jobLocationType") == "TELECOMMUTE"
    emp = jp.get("employmentType", "")
    return {
        "id": "youthall:" + path.strip("/").split("/")[-1], "source": "youthall", "url": url, "apply_url": url,
        "title": title, "company": company,
        "location": "Remote" if remote else (_loc(jp) or "Türkiye"),
        "work_mode": "remote" if remote else "unknown",
        "description": http.html_to_text(jp.get("description", "")),
        "posted_at": jp.get("datePosted"),
        "lang": None,
        "category": "internship" if kind == "program" and re.search(r"staj|intern", title, re.I) else None,
        "extra": {"employment_type": emp if isinstance(emp, str) else ", ".join(emp), "valid_through": jp.get("validThrough")},
    }


def fetch(ctx):
    seen = set()
    for lp in LIST_PAGES:
        for page in (1, 2):
            r = http.get(BASE + lp + (f"?page={page}" if page > 1 else ""), delay=ctx.delay)
            if not r or r.status_code != 200:
                break
            for path in dict.fromkeys(JOB_RX.findall(r.text)):
                pid = "youthall:" + path.strip("/").split("/")[-1]
                if pid in seen or pid in ctx.known:
                    continue
                seen.add(pid)
                p = _parse(ctx, path, "job")
                if p:
                    yield p
    r = http.get(BASE + "/tr/yetenek-programlari/", delay=ctx.delay)
    if r and r.status_code == 200:
        for path in dict.fromkeys(PROGRAM_RX.findall(r.text)):
            pid = "youthall:" + path.strip("/").split("/")[-1]
            if pid in seen or pid in ctx.known:
                continue
            seen.add(pid)
            slug_title = path.split("/")[-1].replace("-", " ")
            if not (title_relevant(slug_title) or re.search(r"staj|intern|mezun|graduate|teknoloji|tech|mühendis|engineer|r&d|ar-ge|otomotiv", slug_title)):
                continue
            p = _parse(ctx, path, "program")
            if p:
                yield p
