"""Jobgether (remote jobs). Search page HTML + JobPosting JSON-LD on offer pages."""
import re
from urllib.parse import urlencode

from .. import http
from ..filters import seniority_excluded, title_relevant

BASE = "https://jobgether.com"
OFFER_RX = re.compile(r"/offer/([a-f0-9]{24})-([a-z0-9-]+)")


def _offer(ctx, oid, slug):
    url = f"{BASE}/offer/{oid}-{slug}"
    r = http.get(url, delay=ctx.delay)
    if not r or r.status_code != 200:
        return None
    jp = http.find_ld(r.text, "JobPosting")
    if not jp:
        return None
    org = jp.get("hiringOrganization") or {}
    desc = http.html_to_text(jp.get("description", ""))
    avail = re.search(r"available from:?\s*([^\n]+)", desc, re.I)
    remote = jp.get("jobLocationType") == "TELECOMMUTE" or "remote" in desc[:300].lower()
    loc = avail.group(1).strip().rstrip(".") if avail else ""
    return {
        "id": f"jobgether:{oid}", "source": "jobgether", "url": url, "apply_url": url,
        "title": jp.get("title") or slug.replace("-", " ").title(),
        "company": org.get("name") if isinstance(org, dict) else str(org),
        "location": (f"Remote ({loc})" if loc else "Remote") if remote else loc,
        "work_mode": "remote" if remote else "unknown",
        "description": desc, "posted_at": jp.get("datePosted"),
        "extra": {"employment_type": str(jp.get("employmentType", ""))},
    }


def fetch(ctx):
    s = ctx.settings["search"]
    keywords = list(dict.fromkeys(s["job_keywords"] + s["internship_keywords"][:3] + s["new_grad_keywords"][:2]))
    seen = set()
    for kw in keywords:
        r = http.get(f"{BASE}/search-offers?" + urlencode({"keyword": kw, "locations": "turkey"}), delay=ctx.delay)
        if not r or r.status_code != 200:
            ctx.log(f"  jobgether: '{kw}' -> HTTP {getattr(r, 'status_code', 'ERR')}")
            continue
        for oid, slug in dict.fromkeys(OFFER_RX.findall(r.text)):
            pid = f"jobgether:{oid}"
            if pid in seen or pid in ctx.known:
                continue
            seen.add(pid)
            title_guess = slug.replace("-", " ")
            if seniority_excluded(title_guess, ctx.settings) or not title_relevant(title_guess):
                continue
            p = _offer(ctx, oid, slug)
            if p:
                yield p
