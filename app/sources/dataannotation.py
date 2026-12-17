"""DataAnnotation public job board (/job-board/<slug>)."""
import re

from .. import http
from ..filters import title_relevant

BASE = "https://www.dataannotation.tech"


def fetch(ctx):
    r = http.get(BASE + "/", delay=ctx.delay)
    if not r or r.status_code != 200:
        ctx.log(f"  dataannotation: HTTP {getattr(r, 'status_code', 'ERR')}")
        return
    slugs = list(dict.fromkeys(re.findall(r'href="/job-board/([a-z0-9-]+)"', r.text)))
    for slug in slugs:
        pid = f"dataannotation:{slug}"
        title_guess = slug.replace("-", " ")
        if pid in ctx.known or not title_relevant(title_guess):
            continue
        url = f"{BASE}/job-board/{slug}"
        d = http.get(url, delay=ctx.delay)
        if not d or d.status_code != 200:
            continue
        t = re.search(r"<title>([^<]+)</title>", d.text)
        title = t.group(1).split("|")[0].strip() if t else title_guess.title()
        m = re.search(r"<main.*?</main>", d.text, re.S)
        desc = http.html_to_text(m.group(0) if m else d.text)
        desc = re.sub(r"^.*?(Overview)", r"\1", desc, count=1, flags=re.S)
        yield {
            "id": pid, "source": "dataannotation", "url": url, "apply_url": url,
            "title": title, "company": "DataAnnotation", "location": "Remote", "work_mode": "remote",
            "description": desc, "extra": {"employment_type": "Freelance / hourly"},
        }
