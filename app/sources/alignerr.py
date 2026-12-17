"""Alignerr public job list (Next.js __NEXT_DATA__ on /en/jobs)."""
import json
import re

from .. import http

URL = "https://www.alignerr.com/en/jobs"


def _next_data(page_html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page_html, re.S)
    return json.loads(m.group(1)) if m else {}


def _detail_text(ctx, url):
    r = http.get(url, delay=ctx.delay)
    if not r or r.status_code != 200:
        return ""
    d = _next_data(r.text).get("props", {}).get("pageProps", {})
    job = d.get("job") or d.get("initialJob") or {}
    for key in ("fullDescription", "longDescription", "content", "description"):
        if job.get(key):
            return http.html_to_text(job[key])
    m = re.search(r"<main.*?</main>", r.text, re.S)
    return http.html_to_text(m.group(0)) if m else ""


def fetch(ctx):
    r = http.get(URL, delay=ctx.delay)
    if not r or r.status_code != 200:
        ctx.log(f"  alignerr: HTTP {getattr(r, 'status_code', 'ERR')}")
        return
    jobs = _next_data(r.text).get("props", {}).get("pageProps", {}).get("initialJobs", [])
    for j in jobs:
        pid = f"alignerr:{j['id']}"
        url = "https://www.alignerr.com/en" + j["applyUrl"] if j.get("applyUrl", "").startswith("/") else j.get("applyUrl") or URL
        p = {
            "id": pid, "source": "alignerr", "url": url, "apply_url": url,
            "title": j.get("title", ""), "company": "Alignerr (Labelbox)",
            "location": j.get("location") or "Remote", "work_mode": "remote",
            "description": (j.get("description") or "") + (f"\n\nPay: {j['pay']}" if j.get("pay") else ""),
            "extra": {"pay": j.get("pay"), "category": j.get("category"), "employment_type": "Freelance / hourly"},
        }
        if pid not in ctx.known:
            full = _detail_text(ctx, url)
            if len(full) > len(p["description"]):
                p["description"] = full + (f"\n\nPay: {j['pay']}" if j.get("pay") else "")
        yield p
