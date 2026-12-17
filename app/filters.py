"""Rule-based pre-filtering: relevance, seniority, location, category and tags.

These run before the LLM so the local model only sees plausible postings.
"""
import re

TRACK_KEYWORDS = {
    "java": ["java", "spring", "backend", "back-end", "back end", "full stack", "full-stack", "fullstack", "jvm", "kotlin", "rest api", "microservice"],
    "ml": ["machine learning", "computer vision", "deep learning", "pytorch", "artificial intelligence", "data scien",
           "neural", "yapay zeka", "yapay zekâ", "makine öğrenmesi", "görüntü işleme", "llm", "nlp", " ml ", " ai ", "ai/ml", "ml engineer", "ai engineer", "ai trainer", "ai training"],
    "embedded": ["embedded", "firmware", "microcontroller", "gömülü", "iot", "esp32", "rtos", "mcu", "hardware", "elektronik", "electronics", "can bus", "autosar"],
    "automotive": ["automotive", "otomotiv", "vehicle", "araç", "adas", "autonomous", "autonomy", "powertrain", "ev ", "e-mobility", "robotics", "robotik"],
    "general": ["software", "yazılım", "developer", "geliştirici", "engineer", "mühendis", "python", "test automation", "qa ", "quality assurance",
                "coding", "programming", "programmer", "computer engineering", "bilgisayar mühendis", "it ", "bilgi teknolojileri", "devops", "data",
                "teknoloji", "technology", " tech", "dijital", "digital", "ar-ge", "r&d", "bilişim", "veri", "otomasyon", "automation"],
}

NON_TECH_RX = re.compile(r"(marketing|pazarlama|sales|satış|satis|finance|finans|muhasebe|accounting|audit|denetim|insan kaynakları|human resources|\bhr\b|"
                         r"communication|iletişim|legal|hukuk|lawyer|avukat|medical|medikal|nurse|hemşire|doctor|pharma|eczacı|retail|mağaza|store|"
                         r"customer service|müşteri hizmetleri|call center|çağrı merkezi|foreign trade|dış ticaret|logistics|lojistik|purchasing|satın alma|"
                         r"content creator|copywriter|graphic design|grafik tasarım|fashion|moda|tourism|turizm|hotel|otel|chef|aşçı|teacher|öğretmen|"
                         r"tax|vergi|insurance|sigorta|real estate|emlak|psycholog|biolog|chemist|kimya|botan|geolog|veterin)", re.I)

INTERN_RX = re.compile(r"\b(intern|internship|interns|staj|stajyer|stajyeri|stajı|co-?op|summer program|yaz stajı|werkstudent|working student)\b", re.I)
NEWGRAD_RX = re.compile(r"(new grad|new graduate|graduate program|graduate scheme|graduate engineer|early career|entry[- ]level|junior|jr\.?\b|"
                        r"yeni mezun|genç yetenek|genc yetenek|management trainee|\bMT program|talent program|yetenek programı|associate engineer)", re.I)
SCHOLAR_RX = re.compile(r"(scholarship|fellowship|bursu|bursları|\bburs\b|grant|funded|stipend|bursiyer|studentship|exchange program|summer school)", re.I)

PART_TIME_RX = re.compile(r"(part[- ]time|yarı zamanlı|yari zamanli|part time)", re.I)
FREELANCE_RX = re.compile(r"(freelance|contractor|independent contractor|hourly|/hr|per hour|1099|serbest)", re.I)
CONTRACT_RX = re.compile(r"(contract\b|fixed[- ]term|sözleşmeli|temporary|proje bazlı)", re.I)
FULL_TIME_RX = re.compile(r"(full[- ]time|tam zamanlı|permanent|kadrolu)", re.I)
HIGH_ENGLISH_RX = re.compile(r"(native english|native-level english|fluent english|fluency in english|english fluency|excellent english|"
                             r"excellent (written and )?(verbal|spoken|written)|exceptional (written|communication)|C1|C2|"
                             r"professional (working )?proficiency in english|native or near-native|strong written english)", re.I)
REMOTE_RX = re.compile(r"(remote|uzaktan|work from home|telecommute|anywhere|home office|evden)", re.I)
HYBRID_RX = re.compile(r"(hybrid|hibrit)", re.I)

# Remote postings limited to a country/region that is not Türkiye
COUNTRY_LOCK_RX = re.compile(
    r"(\((?:U\.?S\.?A?|US[- ]based|United States|Canada|UK|Mexico|India|Brazil|Philippines|Australia|Germany|LATAM|Latin America|Japan|Korea|"
    r"Spain|France|Italy|Poland|Netherlands|Nigeria|Kenya|South Africa|Argentina|Colombia|Chile|Indonesia|Pakistan|Vietnam)[^)]*\)|"
    r"\bUS[- ]based\b|\bU\.S\.[- ]based\b|must (be|reside|live) (located |based )?in the (US|U\.S\.|United States|UK)|"
    r"\b(Texas|California|New York)[- ]based\b|US residents only|only (open|available) to (US|U\.S\.) residents)", re.I)

AI_TRAINING_SOURCES = {"alignerr", "dataannotation", "micro1", "afterquery"}


def _lower(*parts) -> str:
    return " " + " ".join(p or "" for p in parts).lower() + " "


def profile_vocab(profile: dict) -> list:
    vocab = []
    for s in profile["skills"]:
        vocab.append(s["name"].lower())
        vocab.extend(a.lower() for a in s.get("aliases", []))
    return sorted(set(vocab))


def track_hits(text: str) -> dict:
    t = _lower(text)
    return {tr: sum(1 for k in kws if k in t) for tr, kws in TRACK_KEYWORDS.items()}


def title_relevant(title: str) -> bool:
    """Cheap check used before downloading a posting's detail page."""
    hits = track_hits(title)
    specific = hits["java"] + hits["ml"] + hits["embedded"] + hits["automotive"]
    return specific > 0 or hits["general"] > 0


def best_track(text: str) -> str:
    hits = track_hits(text)
    hits.pop("general")
    tr, n = max(hits.items(), key=lambda kv: kv[1])
    if n == 0:
        return "java"
    return "embedded" if tr == "automotive" else tr


def heuristic_score(title: str, description: str, vocab: list) -> float:
    t_hits = track_hits(title)
    d = _lower(description)
    skill_hits = sum(1 for v in vocab if len(v) > 2 and re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", d))
    score = 0.0
    score += min(40, 18 * (t_hits["java"] + t_hits["ml"] + t_hits["embedded"] + t_hits["automotive"]))
    score += min(15, 6 * t_hits["general"])
    score += min(35, 4 * skill_hits)
    if NEWGRAD_RX.search(title) or INTERN_RX.search(title):
        score += 10
    return float(min(100, round(score)))


def seniority_excluded(title: str, settings: dict) -> bool:
    t = _lower(title)
    if re.search(r"management trainee|stajyer|intern", t):
        return False
    for w in settings["search"]["exclude_title_words"]:
        w = w.strip().lower()
        if w and re.search(r"(?<![a-z0-9çğıöşü])" + re.escape(w) + r"(?![a-z0-9çğıöşü])", t):
            return True
    return False


def classify(title: str, description: str, source: str) -> str:
    if source.startswith("scholar"):
        return "scholarship"
    if INTERN_RX.search(title):
        return "internship"
    if SCHOLAR_RX.search(title) and not re.search(r"engineer|developer|mühendis", title, re.I):
        return "scholarship"
    return "job"


def is_big_company(company: str, settings: dict) -> bool:
    c = (company or "").lower()
    return any(b.lower() in c for b in settings["location"]["big_companies"] if len(b) > 1)


def location_check(p: dict, settings: dict) -> tuple[bool, str, list]:
    """Returns (ok, reason_if_not_ok, location_tags)."""
    loc_cfg = settings["location"]
    loc = p.get("location") or ""
    text_l = _lower(p["title"], loc, p.get("work_mode"))
    tags = []
    remote = p.get("work_mode") == "remote" or bool(REMOTE_RX.search(loc)) or bool(REMOTE_RX.search(p["title"]))
    if p.get("work_mode") == "hybrid" or HYBRID_RX.search(loc):
        remote = False

    if p.get("category") == "scholarship":
        return True, "", tags

    onsite_hit = next((c for c in loc_cfg["onsite_cities"] if c.lower() in text_l), None)
    big_city_hit = next((c for c in loc_cfg["big_company_cities"] if c.lower() in text_l), None)

    if remote:
        if not loc_cfg.get("allow_remote", True):
            return False, "Uzaktan çalışma kapalı", tags
        lock = COUNTRY_LOCK_RX.search(" ".join([p["title"], loc, (p.get("description") or "")[:600]]))
        avail = re.search(r"available from:?\s*([^\n.<]+)", p.get("description") or "", re.I)
        if avail:
            regions = avail.group(1).lower()
            if not any(r.lower() in regions for r in loc_cfg["remote_ok_regions"]):
                return False, f"Sadece şu ülkelerden: {avail.group(1).strip()[:80]}", tags
        elif lock and "turkey" not in text_l and "türkiye" not in text_l:
            return False, f"Ülke kısıtı: {lock.group(0)[:60]}", tags
        tags.append("Uzaktan")
        return True, "", tags

    if onsite_hit:
        tags.append(onsite_hit)
        if p.get("work_mode") == "hybrid":
            tags.append("Hibrit")
        return True, "", tags
    if big_city_hit:
        if is_big_company(p.get("company"), settings):
            tags.append("İstanbul")
            tags.append("Büyük şirket")
            return True, "", tags
        return False, "İstanbul ama büyük şirket listesinde değil", tags
    if not loc.strip() or loc.strip().lower() in ("turkey", "türkiye", "tr"):
        return True, "", ["Konum belirsiz"]
    return False, f"Konum uygun değil: {loc[:60]}", tags


def employment_tags(p: dict) -> list:
    text = " ".join([p["title"], p.get("location") or "", (p.get("extra") or {}).get("employment_type", ""), (p.get("description") or "")[:3000]])
    tags = []
    if p.get("category") == "internship":
        tags.append("Staj")
    if NEWGRAD_RX.search(p["title"]) or NEWGRAD_RX.search((p.get("extra") or {}).get("seniority", "")):
        tags.append("Yeni mezun")
    if FREELANCE_RX.search(text) or p["source"] in AI_TRAINING_SOURCES:
        tags.append("Freelance")
    if PART_TIME_RX.search(text):
        tags.append("Yarı zamanlı")
    if CONTRACT_RX.search(text) and "Freelance" not in tags:
        tags.append("Sözleşmeli")
    if FULL_TIME_RX.search(text) and "Freelance" not in tags:
        tags.append("Tam zamanlı")
    if p["source"] in AI_TRAINING_SOURCES or HIGH_ENGLISH_RX.search(p.get("description") or ""):
        tags.append("Dil şartı yüksek")
    return tags


def detect_lang(text: str) -> str:
    t = (text or "")[:1500].lower()
    tr_hits = sum(t.count(w) for w in [" ve ", " için ", " ile ", "ı", "ş", "ğ", " bir ", "başvuru"])
    en_hits = sum(t.count(w) for w in [" the ", " and ", " for ", " with ", " you "])
    return "tr" if tr_hits > en_hits else "en"


def prepare(p: dict, settings: dict, vocab: list) -> dict:
    """Fill category, tags, scores and exclusion flags on a raw posting."""
    p.setdefault("extra", {})
    p["category"] = p.get("category") or classify(p["title"], p.get("description") or "", p["source"])
    p["lang"] = p.get("lang") or detect_lang((p.get("title") or "") + " " + (p.get("description") or ""))
    tags = []
    excluded, reason = False, None
    if p["category"] != "scholarship" and seniority_excluded(p["title"], settings):
        excluded, reason = True, "Kıdemli pozisyon"
    ok, why, loc_tags = location_check(p, settings)
    if not ok and not excluded:
        excluded, reason = True, why
    tags += loc_tags
    if p["category"] != "scholarship":
        tags += employment_tags(p)
    else:
        tags.append("Burs")
    p["heuristic_score"] = heuristic_score(p["title"], p.get("description") or "", vocab)
    if p["category"] != "scholarship" and not excluded:
        if p["category"] == "internship" or p["source"] == "youthall" or p["lang"] == "tr":
            # Turkish programmes: English keyword score is unreliable, only drop clearly non-technical ones
            irrelevant = bool(NON_TECH_RX.search(p["title"]))
        else:
            irrelevant = p["heuristic_score"] < 12 or (bool(NON_TECH_RX.search(p["title"])) and p["heuristic_score"] < 30)
        if irrelevant:
            excluded, reason = True, "Profille ilgisiz"
    p["tags"] = list(dict.fromkeys(tags))
    p["excluded"], p["exclude_reason"] = excluded, reason
    return p
