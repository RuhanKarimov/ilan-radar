"""Large companies' own career systems (SmartRecruiters, Greenhouse, Lever, Ashby).

Add companies in Settings → company_ats, e.g.
  {"type": "smartrecruiters", "id": "BoschGroup", "name": "Bosch", "country": "tr"}
  {"type": "greenhouse", "id": "<board token>", "name": "..."}
  {"type": "lever", "id": "<company>", "name": "..."}
  {"type": "ashby", "id": "<org>", "name": "..."}
"""
from .. import http
from ..filters import seniority_excluded, title_relevant
from . import ashby


def _smartrecruiters(ctx, c):
    base = f"https://api.smartrecruiters.com/v1/companies/{c['id']}/postings"
    offset = 0
    while True:
        q = f"?limit=100&offset={offset}" + (f"&country={c['country']}" if c.get("country") else "")
        r = http.get(base + q, delay=ctx.delay)
        if not r or r.status_code != 200:
            ctx.log(f"  smartrecruiters {c['id']}: HTTP {getattr(r, 'status_code', 'ERR')}")
            return
        data = r.json()
        items = data.get("content", [])
        for j in items:
            pid = f"ats-sr:{j['id']}"
            title = j.get("name", "").strip()
            loc = j.get("location") or {}
            remote = bool(loc.get("remote"))
            p = {
                "id": pid, "source": f"ats:{c['name']}",
                "url": f"https://jobs.smartrecruiters.com/{c['id']}/{j['id']}",
                "apply_url": f"https://jobs.smartrecruiters.com/{c['id']}/{j['id']}",
                "title": title, "company": c.get("name") or (j.get("company") or {}).get("name"),
                "location": ", ".join(x for x in [loc.get("city"), (loc.get("country") or "").upper()] if x),
                "work_mode": "remote" if remote else ("hybrid" if loc.get("hybrid") else "onsite"),
                "posted_at": j.get("releasedDate"),
                "extra": {"employment_type": (j.get("typeOfEmployment") or {}).get("label", ""),
                          "seniority": (j.get("experienceLevel") or {}).get("label", "")},
            }
            if pid not in ctx.known and title_relevant(title) and not seniority_excluded(title, ctx.settings):
                d = http.get(f"{base}/{j['id']}", delay=ctx.delay)
                if d and d.status_code == 200:
                    dj = d.json()
                    secs = (dj.get("jobAd") or {}).get("sections") or {}
                    p["description"] = "\n\n".join(
                        http.html_to_text((secs.get(k) or {}).get("text", ""))
                        for k in ("jobDescription", "qualifications", "additionalInformation", "companyDescription"))
                    p["apply_url"] = dj.get("applyUrl") or p["apply_url"]
                    p["url"] = dj.get("postingUrl") or p["url"]
            yield p
        offset += len(items)
        if not items or offset >= data.get("totalFound", 0):
            return


def _greenhouse(ctx, c):
    r = http.get(f"https://boards-api.greenhouse.io/v1/boards/{c['id']}/jobs?content=true", delay=ctx.delay)
    if not r or r.status_code != 200:
        ctx.log(f"  greenhouse {c['id']}: HTTP {getattr(r, 'status_code', 'ERR')}")
        return
    for j in r.json().get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        yield {
            "id": f"ats-gh:{j['id']}", "source": f"ats:{c['name']}", "url": j.get("absolute_url"), "apply_url": j.get("absolute_url"),
            "title": j.get("title", ""), "company": c["name"], "location": loc,
            "work_mode": "remote" if "remote" in loc.lower() else "unknown",
            "description": http.html_to_text(http.html_to_text(j.get("content", ""))), "posted_at": j.get("updated_at"),
        }


def _lever(ctx, c):
    r = http.get(f"https://api.lever.co/v0/postings/{c['id']}?mode=json", delay=ctx.delay)
    if not r or r.status_code != 200:
        ctx.log(f"  lever {c['id']}: HTTP {getattr(r, 'status_code', 'ERR')}")
        return
    for j in r.json():
        cat = j.get("categories") or {}
        loc = cat.get("location", "")
        wt = (j.get("workplaceType") or "").lower()
        yield {
            "id": f"ats-lv:{j['id']}", "source": f"ats:{c['name']}", "url": j.get("hostedUrl"), "apply_url": j.get("applyUrl"),
            "title": j.get("text", ""), "company": c["name"], "location": loc,
            "work_mode": "remote" if wt == "remote" or "remote" in loc.lower() else (wt or "unknown"),
            "description": j.get("descriptionPlain", "") + "\n\n" + "\n".join(
                f"{l.get('text')}:\n{http.html_to_text(l.get('content'))}" for l in j.get("lists", [])),
            "extra": {"employment_type": cat.get("commitment", "")},
        }


def fetch(ctx):
    for c in ctx.settings.get("company_ats", []):
        t = c.get("type")
        if t == "smartrecruiters":
            yield from _smartrecruiters(ctx, c)
        elif t == "greenhouse":
            yield from _greenhouse(ctx, c)
        elif t == "lever":
            yield from _lever(ctx, c)
        elif t == "ashby":
            yield from ashby.fetch_board(ctx, c["id"], f"ats:{c['name']}", c["name"])
