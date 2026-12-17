"""Scholarships / fellowships: RSS aggregators, TÜBİTAK BİDEB programs, YTB announcements."""
import re
from datetime import datetime, timezone

import feedparser

from .. import http

SCHOLAR_WORDS = re.compile(
    r"(scholarship|fellowship|grant|funded|stipend|master|msc|m\.sc|graduate|postgraduate|phd|research|summer school|"
    r"exchange|erasmus|daad|chevening|fulbright|burs|bursu|bursları|engineering|automotive|ai\b|machine learning|stem)", re.I)
NOT_FOR_US = re.compile(r"(undergraduate only|high school|journalis|media fellowship|artist|writers?|poetry|film|photograph|"
                        r"music|dance|essay contest|nurses?|medical doctor|law school)", re.I)

TUBITAK_BASE = "https://tubitak.gov.tr"
TUBITAK_PAGES = [
    "/tr/burslar/lisansustu/egitim-burs-programlari",
    "/tr/burslar/lisansustu/arastirma-burs-programlari",
    "/tr/burslar/lisansustu/uluslararasi-burslar",
    "/tr/burslar/uluslararasi",
]
YTB_BASE = "https://www.ytb.gov.tr"


def _content_text(page_html: str) -> str:
    """Main content only (skip menus/footers)."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page_html, "lxml")
    for sel in ("main", "article", "div.region-content", "#main-content", "[role=main]", "div.content"):
        el = soup.select_one(sel)
        if el and len(el.get_text(strip=True)) > 200:
            for t in el.select("nav, header, footer, script, style"):
                t.decompose()
            return http.html_to_text(str(el))
    return http.html_to_text(page_html)


def _rss(ctx, feed_url):
    r = http.get(feed_url, delay=ctx.delay)
    if not r or r.status_code != 200:
        ctx.log(f"  scholarships rss {feed_url}: HTTP {getattr(r, 'status_code', 'ERR')}")
        return
    f = feedparser.parse(r.content)
    for e in f.entries:
        title = e.get("title", "")
        summary = e.get("summary", "")
        content = (e.get("content") or [{}])[0].get("value", "") if e.get("content") else ""
        text = http.html_to_text(content or summary)
        if not SCHOLAR_WORDS.search(title + " " + text[:800]) or NOT_FOR_US.search(title):
            continue
        link = e.get("link", "")
        posted = None
        if e.get("published_parsed"):
            posted = datetime(*e.published_parsed[:6], tzinfo=timezone.utc).isoformat()
        yield {
            "id": "scholar:" + re.sub(r"^https?://", "", link).strip("/")[:180], "source": "scholarships",
            "url": link, "apply_url": link, "title": title,
            "company": re.sub(r"^https?://(www\.)?([^/]+).*$", r"\2", feed_url),
            "location": "", "work_mode": "unknown", "description": text, "posted_at": posted,
            "category": "scholarship", "lang": "en",
        }


def _tubitak(ctx):
    seen = set()
    for page in TUBITAK_PAGES:
        r = http.get(TUBITAK_BASE + page, delay=ctx.delay)
        if not r or r.status_code != 200:
            continue
        for href, label in re.findall(r'<a[^>]+href="(/tr/burslar/[^"#]+)"[^>]*>(.*?)</a>', r.text, re.S):
            label = re.sub(r"<[^>]+>|\s+", " ", label).strip()
            if href.rstrip("/") in [p.rstrip("/") for p in TUBITAK_PAGES] or href.count("/") < 5 or not re.search(r"\d{4}|burs|program", label + href, re.I):
                continue
            if href in seen:
                continue
            seen.add(href)
            pid = "scholar:tubitak" + href
            if pid in ctx.known:
                yield {"id": pid, "source": "scholarships", "url": TUBITAK_BASE + href, "title": label, "category": "scholarship"}
                continue
            d = http.get(TUBITAK_BASE + href, delay=ctx.delay)
            if not d or d.status_code != 200:
                continue
            yield {
                "id": pid, "source": "scholarships", "url": TUBITAK_BASE + href, "apply_url": TUBITAK_BASE + href,
                "title": label or href.split("/")[-1], "company": "TÜBİTAK BİDEB", "location": "Türkiye", "work_mode": "unknown",
                "description": _content_text(d.text)[:8000], "category": "scholarship", "lang": "tr",
            }


def _ytb(ctx):
    r = http.get(YTB_BASE + "/duyurular", delay=ctx.delay)
    if not r or r.status_code != 200:
        return
    for href, label in dict.fromkeys(re.findall(r'<a[^>]+href="(/haberler/[^"#]+)"[^>]*>([^<]{8,})</a>', r.text)):
        pid = "scholar:ytb" + href
        if pid in ctx.known:
            continue
        if not re.search(r"burs|program|scholar|staj|yaz okulu", label, re.I) or re.search(r"alım|sınav|personel|ihale|uzman", label, re.I):
            continue  # YTB also posts staff hiring and tenders: keep scholarship/programme news only
        d = http.get(YTB_BASE + href, delay=ctx.delay)
        if not d or d.status_code != 200:
            continue
        yield {
            "id": pid, "source": "scholarships", "url": YTB_BASE + href, "apply_url": YTB_BASE + href,
            "title": label.strip(), "company": "YTB / Türkiye Bursları", "location": "Türkiye", "work_mode": "unknown",
            "description": _content_text(d.text)[:8000], "category": "scholarship", "lang": "tr",
        }


def fetch(ctx):
    for feed in ctx.settings.get("scholarship_feeds", []):
        yield from _rss(ctx, feed)
    yield from _tubitak(ctx)
    yield from _ytb(ctx)
