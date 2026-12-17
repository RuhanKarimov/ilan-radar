"""Ashby public job board API (used by AfterQuery and many startups)."""
from .. import http

API = "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true"


def fetch_board(ctx, org: str, source: str, company: str):
    r = http.get(API.format(org), delay=ctx.delay)
    if not r or r.status_code != 200:
        ctx.log(f"  {source}: HTTP {getattr(r, 'status_code', 'ERR')}")
        return
    for j in r.json().get("jobs", []):
        if not j.get("isListed", True):
            continue
        remote = j.get("isRemote") or (j.get("workplaceType") or "").lower() == "remote"
        comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
        desc = j.get("descriptionPlain") or http.html_to_text(j.get("descriptionHtml"))
        yield {
            "id": f"{source}:{j['id']}", "source": source,
            "url": j.get("jobUrl"), "apply_url": j.get("applyUrl") or j.get("jobUrl"),
            "title": j.get("title", ""), "company": company,
            "location": ("Remote" if remote else "") + (f" ({j.get('location')})" if j.get("location") else ""),
            "work_mode": "remote" if remote else ("hybrid" if (j.get("workplaceType") or "").lower() == "hybrid" else "onsite"),
            "description": desc + (f"\n\nCompensation: {comp}" if comp else ""),
            "posted_at": j.get("publishedAt"),
            "extra": {"employment_type": j.get("employmentType", ""), "department": j.get("department", "")},
        }


def fetch_afterquery(ctx):
    yield from fetch_board(ctx, "afterquery", "afterquery", "AfterQuery")
