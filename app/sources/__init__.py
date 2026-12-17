"""Posting sources. Each module exposes `fetch(ctx)` that yields raw posting dicts:

    {id, source, url, apply_url?, title, company?, location?, work_mode?, description?,
     posted_at?, category?, lang?, extra?}
"""
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Ctx:
    settings: dict
    known: set = field(default_factory=set)      # ids already stored (skip detail fetches)
    log: Callable[[str], None] = print
    need_detail: set = field(default_factory=set)  # stored ids that still have no description

    @property
    def delay(self) -> float:
        return float(self.settings["scan"].get("request_delay_seconds", 2.0))

    def all_keywords(self) -> list:
        s = self.settings["search"]
        return list(dict.fromkeys(s["job_keywords"] + s["new_grad_keywords"] + s["internship_keywords"]))


def registry():
    from . import (alignerr, ashby, company_ats, dataannotation, jobgether, linkedin, micro1, scholarships, youthall)
    return {
        "linkedin": linkedin.fetch,
        "jobgether": jobgether.fetch,
        "alignerr": alignerr.fetch,
        "afterquery": ashby.fetch_afterquery,
        "dataannotation": dataannotation.fetch,
        "micro1": micro1.fetch,
        "youthall": youthall.fetch,
        "company_ats": company_ats.fetch,
        "scholarships": scholarships.fetch,
    }
