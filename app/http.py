"""Shared HTTP helpers: browser-like requests, polite delays, HTML-to-text."""
import html as htmlmod
import json
import logging
import random
import re
import time

from bs4 import BeautifulSoup
from curl_cffi import requests as creq

log = logging.getLogger("http")

_session = None
_last_call: dict = {}


def session():
    global _session
    if _session is None:
        _session = creq.Session(impersonate="chrome")
        _session.headers.update({"Accept-Language": "en-US,en;q=0.9,tr;q=0.8"})
    return _session


def polite(host: str, delay: float) -> None:
    """Keep at least `delay` seconds (+jitter) between calls to the same host."""
    last = _last_call.get(host, 0)
    wait = delay + random.uniform(0, delay * 0.5) - (time.time() - last)
    if wait > 0:
        time.sleep(wait)
    _last_call[host] = time.time()


def get(url: str, delay: float = 1.0, retries: int = 2, **kw):
    host = re.sub(r"^https?://([^/]+).*$", r"\1", url)
    for attempt in range(retries + 1):
        polite(host, delay)
        try:
            r = session().get(url, timeout=kw.pop("timeout", 30), **kw)
            if r.status_code == 429 and attempt < retries:
                log.warning("429 from %s, backing off", host)
                time.sleep(30 * (attempt + 1))
                continue
            return r
        except Exception as e:  # network errors
            log.warning("GET %s failed: %s", url, e)
            time.sleep(3 * (attempt + 1))
    return None


def post_json(url: str, payload: dict, delay: float = 1.0, **kw):
    host = re.sub(r"^https?://([^/]+).*$", r"\1", url)
    polite(host, delay)
    try:
        return session().post(url, json=payload, timeout=30, **kw)
    except Exception as e:
        log.warning("POST %s failed: %s", url, e)
        return None


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    if "<" not in s:
        return htmlmod.unescape(s).strip()
    soup = BeautifulSoup(s, "lxml")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for li in soup.find_all("li"):
        li.insert_before("\n• ")
    for blk in soup.find_all(["p", "div", "h1", "h2", "h3", "h4", "ul", "ol", "tr"]):
        blk.insert_after("\n")
    text = soup.get_text()
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def ld_json_blocks(page_html: str) -> list:
    out = []
    for m in re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', page_html, re.S):
        try:
            d = json.loads(m.strip())
        except json.JSONDecodeError:
            continue
        if isinstance(d, list):
            out.extend(d)
        elif isinstance(d, dict) and "@graph" in d:
            out.extend(d["@graph"])
        else:
            out.append(d)
    return out


def find_ld(page_html: str, *types) -> dict | None:
    for d in ld_json_blocks(page_html):
        if isinstance(d, dict) and d.get("@type") in types:
            return d
    return None
