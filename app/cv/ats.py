"""Applicant Tracking System detection and per-ATS formatting rules."""
import re

# date_style: "month" -> "Sep 2025 – Jun 2026", "numeric" -> "09/2025 – 06/2026"
ATS = {
    "workday": {"name": "Workday", "format": "docx", "date_style": "numeric", "exp_heading": "WORK EXPERIENCE",
                "tips_tr": ["Workday CV'yi ayrıştırıp başvuru formunu otomatik doldurur; DOCX en temiz sonucu verir.",
                            "Tarihler AA/YYYY formatında; yükledikten sonra Workday'in doldurduğu deneyim/eğitim alanlarını tek tek kontrol et.",
                            "Workday hesabın şirket bazlıdır; her şirket için ayrı hesap açman gerekebilir."]},
    "taleo": {"name": "Oracle Taleo / Oracle Recruiting", "format": "docx", "date_style": "numeric", "exp_heading": "WORK EXPERIENCE",
              "tips_tr": ["Taleo eski bir ayrıştırıcı kullanır: DOCX yükle, tablo/sütun/görsel yok (bu CV zaten öyle).",
                          "Anahtar kelimeler birebir eşleşme ile aranır; ilandaki terimler CV'de aynı yazımla geçiyor."]},
    "successfactors": {"name": "SAP SuccessFactors", "format": "docx", "date_style": "numeric", "exp_heading": "WORK EXPERIENCE",
                       "tips_tr": ["SuccessFactors DOCX'i daha iyi ayrıştırır.", "Form alanlarını CV'den kopyalayıp doldurman istenebilir."]},
    "icims": {"name": "iCIMS", "format": "docx", "date_style": "numeric", "exp_heading": "EXPERIENCE",
              "tips_tr": ["iCIMS DOCX ve PDF kabul eder; DOCX ayrıştırması daha isabetlidir."]},
    "greenhouse": {"name": "Greenhouse", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
                   "tips_tr": ["Greenhouse CV'yi olduğu gibi işe alımcıya gösterir; metin tabanlı PDF idealdir.",
                               "Varsa ek sorulara (LinkedIn, GitHub, çalışma izni) kısa ve net yanıt ver."]},
    "lever": {"name": "Lever", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
              "tips_tr": ["Lever PDF'yi iyi ayrıştırır ve CV'yi işe alımcıya aynen gösterir."]},
    "ashby": {"name": "Ashby", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
              "tips_tr": ["Ashby PDF'yi ayrıştırıp profil oluşturur; metin tabanlı tek sütun PDF uygundur."]},
    "smartrecruiters": {"name": "SmartRecruiters", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
                        "tips_tr": ["SmartRecruiters PDF/DOCX'i ayrıştırıp formu doldurur; yükledikten sonra alanları kontrol et.",
                                    "Bosch gibi şirketler ek olarak transkript/motivasyon mektubu isteyebilir."]},
    "workable": {"name": "Workable", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
                 "tips_tr": ["Workable PDF'yi ayrıştırır; özet bölümü işe alımcının ilk gördüğü yerdir."]},
    "linkedin": {"name": "LinkedIn Easy Apply", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
                 "tips_tr": ["LinkedIn'de 'Kolay Başvuru' ile bu PDF'yi yükle; LinkedIn profilinin CV ile tutarlı olduğundan emin ol."]},
    "youthall": {"name": "Youthall", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
                 "tips_tr": ["Youthall kendi profilini kullanır; CV'yi profiline yükle ve profil alanlarını CV ile uyumlu tut."]},
    "talent_platform": {"name": "AI eğitim platformu (kendi formu)", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
                        "tips_tr": ["Bu platformlar genelde kendi kayıt formunu ve bir değerlendirme testi/AI mülakatı kullanır.",
                                    "CV'yi kayıt sırasında yükle; teknik test için ilandaki alanı (ör. Python, backend) önceden gözden geçir."]},
    "scholarship": {"name": "Burs başvuru sistemi", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
                    "tips_tr": ["Burs başvurularında genellikle transkript, niyet mektubu ve referans mektubu da istenir.",
                                "Son başvuru tarihini ve uygunluk şartlarını (vatandaşlık, öğrenim düzeyi) resmi sayfadan doğrula."]},
    "generic": {"name": "Genel ATS", "format": "pdf", "date_style": "month", "exp_heading": "EXPERIENCE",
                "tips_tr": ["Başvuru sistemi tespit edilemedi; tek sütunlu, metin tabanlı bu CV çoğu ATS ile uyumludur.",
                            "Sistem DOCX isterse DOCX sürümünü yükle."]},
}

PATTERNS = [
    (r"myworkdayjobs|workday\.com|wd\d\.myworkday", "workday"),
    (r"taleo\.net|oraclecloud\.com|/hcmUI/", "taleo"),
    (r"successfactors|sapsf|jobs\.sap\.com|career\d*\.successfactors", "successfactors"),
    (r"icims\.com", "icims"),
    (r"greenhouse\.io", "greenhouse"),
    (r"lever\.co", "lever"),
    (r"ashbyhq\.com", "ashby"),
    (r"smartrecruiters\.com", "smartrecruiters"),
    (r"workable\.com", "workable"),
    (r"youthall\.com", "youthall"),
    (r"alignerr\.com|micro1\.ai|dataannotation\.tech|jobgether\.com", "talent_platform"),
    (r"linkedin\.com", "linkedin"),
]


def detect(job: dict) -> str:
    if job.get("category") == "scholarship":
        return "scholarship"
    for field in ("apply_url", "url"):
        u = job.get(field) or ""
        for rx, key in PATTERNS:
            if re.search(rx, u, re.I):
                return key
    if (job.get("source") or "").startswith("ats:"):
        return "smartrecruiters"
    return "generic"
