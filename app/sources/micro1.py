"""micro1 expert opportunities (public portal API + JobPosting JSON-LD)."""
import ast

from .. import http
from ..filters import title_relevant

API = "https://prod-api.micro1.ai/api/v1/job/portal?page={}&limit=100&keyword="


def _lit(v):
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return ast.literal_eval(v)
        except (ValueError, SyntaxError):
            return v
    return v


def fetch(ctx):
    page, total, got = 1, None, 0
    while total is None or got < total:
        r = http.post_json(API.format(page), {"action": "get_all_jobs", "filters": {"type": ["EXPERT"]}}, delay=ctx.delay)
        if not r or r.status_code != 200:
            ctx.log(f"  micro1: HTTP {getattr(r, 'status_code', 'ERR')}")
            return
        data = r.json()
        total = data.get("total") or 0
        items = data.get("data") or []
        if not items:
            break
        got += len(items)
        page += 1
        for j in items:
            pid = f"micro1:{j['job_id']}"
            skills = _lit(j.get("skills")) or []
            title = j.get("job_name", "")
            if pid in ctx.known or not title_relevant(title + " " + " ".join(map(str, skills))):
                continue
            url = (j.get("apply_url") or f"https://jobs.micro1.ai/post/{j['job_id']}").split("?")[0]
            desc = ""
            d = http.get(url, delay=ctx.delay)
            if d and d.status_code == 200:
                jp = http.find_ld(d.text, "JobPosting")
                if jp:
                    desc = http.html_to_text(jp.get("description", ""))
            rate = _lit(j.get("ideal_hourly_rate"))
            pay = f"${rate.get('min')}-{rate.get('max')}/hr" if isinstance(rate, dict) and rate.get("max") else ""
            yield {
                "id": pid, "source": "micro1", "url": url, "apply_url": url,
                "title": title, "company": j.get("company_name") or "micro1", "location": "Remote", "work_mode": "remote",
                "description": (desc or "Skills: " + ", ".join(map(str, skills))) + (f"\n\nPay: {pay}" if pay else ""),
                "posted_at": j.get("date_posted"),
                "extra": {"skills": skills, "pay": pay, "employment_type": "Freelance / hourly"},
            }
