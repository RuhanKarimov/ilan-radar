"""LinkedIn public (logged-out) job search. No account is used.

Search: /jobs-guest/jobs/api/seeMoreJobPostings/search  (25 cards per page)
Detail: /jobs-guest/jobs/api/jobPosting/{id}
"""
import re
import time
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .. import http
from ..filters import heuristic_score, seniority_excluded, title_relevant

SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?"
DETAIL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{}"

# (location, work-type filter, label). f_WT: 1 onsite, 2 remote, 3 hybrid
LOCATIONS = [
    ("Turkey", "2", "remote"),
    ("Bursa, Türkiye", None, "bursa"),
    ("Istanbul, Türkiye", "1,3", "istanbul"),
    ("EMEA", "2", "remote"),
]


class RateLimited(Exception):
    pass


_fails = {"n": 0, "total": 0}


def _check(r, what, ctx):
    """Circuit breaker: stop after 3 consecutive or 6 total blocks in one scan."""
    if r is not None and r.status_code == 200:
        _fails["n"] = 0
        return True
    _fails["n"] += 1
    _fails["total"] += 1
    ctx.log(f"  linkedin: {what} -> HTTP {getattr(r, 'status_code', 'ERR')}")
    if _fails["n"] >= 3 or _fails["total"] >= 6:
        raise RateLimited()
    if r is not None and r.status_code == 429:
        time.sleep(45)
    return False


def _search(ctx, keyword, location, wt, start, intern: bool):
    days = int(ctx.settings["search"].get("linkedin_posted_within_days", 14))
    q = {"keywords": keyword, "location": location, "start": start, "f_TPR": f"r{days * 86400}",
         "f_E": "1" if intern else "1,2,3"}
    if wt:
        q["f_WT"] = wt
    r = http.get(SEARCH + urlencode(q), delay=ctx.delay + 5, retries=0)
    if not _check(r, f"'{keyword[:40]}' @ {location}", ctx):
        return []
    soup = BeautifulSoup(r.text, "lxml")
    out = []
    for card in soup.select("div.base-card, div.job-search-card"):
        urn = card.get("data-entity-urn", "")
        m = re.search(r"(\d+)$", urn)
        link = card.select_one("a.base-card__full-link")
        if not m and link:
            m = re.search(r"-(\d+)\?", link.get("href", "") + "?")
        if not m:
            continue
        title = card.select_one(".base-search-card__title")
        comp = card.select_one(".base-search-card__subtitle")
        loc = card.select_one(".job-search-card__location")
        t = card.select_one("time")
        out.append({
            "jid": m.group(1),
            "title": title.get_text(strip=True) if title else "",
            "company": comp.get_text(strip=True) if comp else "",
            "location": loc.get_text(strip=True) if loc else location,
            "posted_at": t.get("datetime") if t else None,
            "url": (link.get("href").split("?")[0] if link else f"https://www.linkedin.com/jobs/view/{m.group(1)}"),
        })
    return out


def fetch_detail(jid, delay=1.0):
    """Single detail fetch (used on demand by the web app)."""
    r = http.get(DETAIL.format(jid), delay=delay, retries=0, timeout=12)
    if not r or r.status_code != 200:
        return None
    return _parse_detail(r.text)


def _detail(ctx, jid):
    r = http.get(DETAIL.format(jid), delay=ctx.delay + 4, retries=0)
    if not _check(r, f"detail {jid}", ctx):
        return None
    return _parse_detail(r.text)


def _parse_detail(text):
    soup = BeautifulSoup(text, "lxml")
    desc = soup.select_one(".show-more-less-html__markup, .description__text")
    criteria = {}
    for li in soup.select("li.description__job-criteria-item"):
        h = li.select_one("h3")
        v = li.select_one("span")
        if h and v:
            criteria[h.get_text(strip=True).lower()] = v.get_text(strip=True)
    apply_url = None
    code = soup.select_one("code#applyUrl")
    if code:
        m = re.search(r'"(https?://[^"]+)"', code.decode_contents())
        if m:
            apply_url = m.group(1)
    if not apply_url:
        a = soup.select_one("a.apply-button, a[data-tracking-control-name*='apply']")
        if a and a.get("href", "").startswith("http"):
            apply_url = a["href"]
    return {
        "description": http.html_to_text(desc.decode_contents()) if desc else "",
        "criteria": criteria,
        "apply_url": apply_url,
    }


def _groups(words, size=6):
    """LinkedIn accepts boolean OR: one request covers several keywords."""
    words = list(dict.fromkeys(words))
    return [" OR ".join(f'"{w}"' for w in words[i:i + size]) for i in range(0, len(words), size)]


STOP_MSG = "  linkedin: LinkedIn istekleri sınırladı (429); kalan istekler sonraki taramaya bırakıldı (detaylar ilana tıklayınca da çekilir)."


def fetch(ctx):
    _fails["n"] = _fails["total"] = 0
    s = ctx.settings["search"]
    pages = int(s.get("linkedin_pages_per_query", 1))
    queries = [(q, False) for q in _groups(s["job_keywords"] + s["new_grad_keywords"])] + \
              [(q, True) for q in _groups(s["internship_keywords"])]
    # 1) collect cards from all searches (cheap), 2) fetch details for the most relevant ones within a budget
    cards_by_id = {}
    try:
        for kw, is_intern in queries:
            for location, wt, label in LOCATIONS:
                for page in range(pages):
                    cards = _search(ctx, kw, location, wt, page * 25, is_intern)
                    for c in cards:
                        pid = f"linkedin:{c['jid']}"
                        if pid in cards_by_id:
                            continue
                        c["work_mode"] = "remote" if label == "remote" else "unknown"
                        cards_by_id[pid] = c
                    if len(cards) < 25:
                        break
    except RateLimited:
        ctx.log(STOP_MSG)
        _fails["total"] = 99  # no detail requests either
    ctx.log(f"  linkedin: {len(cards_by_id)} ilan kartı toplandı")

    def wants_detail(pid, c):
        return ((pid not in ctx.known or pid in ctx.need_detail)
                and not seniority_excluded(c["title"], ctx.settings) and title_relevant(c["title"]))

    order = sorted(cards_by_id.items(), key=lambda kv: -heuristic_score(kv[1]["title"], "", []))
    budget = int(ctx.settings["search"].get("linkedin_max_details", 25))
    if _fails["total"] >= 6:
        budget = 0
    for pid, c in order:
        base = {
            "id": pid, "source": "linkedin", "url": c["url"], "apply_url": c["url"], "title": c["title"],
            "company": c["company"], "location": c["location"], "work_mode": c["work_mode"], "posted_at": c["posted_at"],
        }
        if budget > 0 and wants_detail(pid, c):
            budget -= 1
            try:
                d = _detail(ctx, c["jid"]) or {}
            except RateLimited:
                ctx.log(STOP_MSG)
                budget, d = 0, {}
            crit = d.get("criteria", {})
            base.update({
                "description": d.get("description", ""),
                "apply_url": d.get("apply_url") or c["url"],
                "extra": {"seniority": crit.get("seniority level", ""),
                          "employment_type": crit.get("employment type", ""),
                          "industries": crit.get("industries", "")},
            })
        yield base
