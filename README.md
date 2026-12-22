# İlan Radar

**A self-hosted job, internship and scholarship tracker with a local LLM and an ATS-aware CV generator.**
It runs entirely on a laptop: no cloud server and no paid API. It collects postings, scores them against your profile
with a local model (**Qwen3.5 9B** via **Ollama**, fully on an 8 GB RTX 4060), and builds a tailored one-page CV for each
posting. You still apply manually.

## Features

- **10 sources**: LinkedIn (logged-out public search), Jobgether, Alignerr, AfterQuery, DataAnnotation, micro1,
  Youthall, company ATS APIs (SmartRecruiters, Greenhouse, Lever, Ashby), TÜBİTAK, YTB and scholarship RSS feeds.
  Data comes from public APIs, RSS and JSON-LD structured data.
- **Three lists**: jobs, internships and scholarships, each with pagination, filters, tags and status
  (applied / hidden).
- **Rule-based filtering**: location rules (on-site city, big-company city, otherwise remote-only), seniority,
  non-technical roles, country-locked remote jobs, duplicates.
- **Local LLM scoring**: Qwen returns JSON-schema structured output: score, category, eligibility, location fit,
  English requirement, deadline, reasons and missing requirements (in Turkish).
- **ATS-aware CV builder**: detects the employer's ATS from the URL (Workday, Taleo, SuccessFactors, iCIMS,
  Greenhouse, Lever, Ashby, SmartRecruiters, ...) and picks the format (PDF or DOCX), date style and headings.
  Single column, standard headings, auto-fit to one page.
- **No invented content**: the CV is assembled like a puzzle from pieces in `data/profile.json` only. The LLM may only
  pick validated IDs (bullets, skills, track); everything is checked in code, with a rule-based fallback.
- **Application tracking**: every application has a stage (received, in review, assessment, interview round, offer, closed)
  and a timeline. Gmail is read over IMAP (read-only, app password stored locally), the local LLM maps recruiting mails to
  applications, and rules in code decide: clear steps forward are applied, rejections and doubtful matches wait for
  confirmation. Windows notifications included.
- **Autonomous**: a background scheduler rescans every 12 hours; an optional Windows logon task starts everything.
- **Polite scraping**: per-host delays, retry with backoff, and a circuit breaker for rate limits (HTTP 429).

## Tech stack

Python 3.13, FastAPI, SQLite (WAL), curl_cffi, BeautifulSoup, feedparser, ReportLab, python-docx, Ollama (Qwen3.5 9B),
vanilla JavaScript front end.

```
app/
  sources/     one adapter per site (yields normalized postings)
  filters.py   location / seniority / relevance rules and tags
  scoring.py   Qwen scoring with JSON-schema output
  cv/          ATS detection, puzzle CV builder, PDF/DOCX rendering
  applications.py  application stages, timeline, storage
  mail/        read-only IMAP reader, mail classification, check loop
  scan.py      scan pipeline (collect -> filter -> dedupe -> score)
  server.py    REST API + scheduler + static web UI
web/           single-page UI
config/        settings.default.json (user overrides go to config/settings.json)
data/          profile.json, SQLite DB, generated CVs, logs (git-ignored)
```

## Setup (Windows)

```powershell
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy data\profile.example.json data\profile.json   # then fill it with facts from YOUR CV
winget install Ollama.Ollama
ollama pull qwen3.5:9b
.\baslat.bat                                        # opens http://127.0.0.1:8765
```

For 8 GB VRAM set `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0` (context 6144 keeps the model fully on
GPU: about 8 s per posting instead of about 39 s). The PDF renderer uses Arial from `C:\Windows\Fonts`.

---

# Türkçe kullanım kılavuzu

Kendi laptopunda çalışan, internete bağımlı bir sunucu gerektirmeyen iş / staj / burs tarayıcısı.
İlanları toplar, yerel yapay zekâ (**Qwen 3.5 9B**, Ollama ile, RTX 4060'ta) ile senin profiline göre puanlar,
her ilan için o şirketin başvuru sistemine (ATS) uygun bir CV hazırlar.

## Başlatma

- **Tek tık:** `baslat.bat` → Ollama + uygulama arka planda açılır, tarayıcıda http://127.0.0.1:8765 açılır.
- **Windows açılışında otomatik:** PowerShell'de bir kez çalıştır:
  `powershell -ExecutionPolicy Bypass -File scripts\otomatik_baslat_kur.ps1`
  (kaldırmak için `scripts\otomatik_baslat_kaldir.ps1`).
- Uygulama açık olduğu sürece **her 12 saatte bir** kendi kendine tarar (Ayarlar → "Otomatik tarama aralığı").
  Sağ üstteki **Şimdi Tara** ile elle de başlatabilirsin.

## Kullanım

1. Üstten **İş / Staj / Burs** sekmesini seç. Liste uygunluk puanına göre sıralı, sayfa sayfa gezilir.
   - Puanın altında "tahmini" yazıyorsa Qwen henüz puanlamamıştır (kaba anahtar kelime puanı).
   - Etiketler: Uzaktan, Bursa, İstanbul + Büyük şirket, Tam zamanlı, Yarı zamanlı, Freelance, Sözleşmeli,
     Staj, Yeni mezun, **Dil şartı yüksek** (akıcı İngilizce isteyen ilanlar).
2. Bir ilana tıkla → sağda detay: Qwen'in gerekçeleri, karşılamadığın şartlar, ilan açıklaması.
3. **CV Hazırla** → ilana özel CV üretilir; tespit edilen ATS (Workday, SmartRecruiters, Greenhouse, Lever…),
   önerilen format ve ipuçları gösterilir. **PDF indir / DOCX indir** (önerilen format yeşil çerçeveli).
4. **İlana Git ↗** ile başvuru sayfasına git ve başvur. Sonra **Başvurdum** de; liste temiz kalsın.
5. İlgilenmediklerini **Gizle**. Otomatik elenenleri görmek için filtrede **Elenenler**'i seç.

## Başvuru takibi ve Gmail

**Başvurularım** sekmesi başvurduğun her ilanı ve sürecini gösterir: Başvurdum → Başvuru alındı → İnceleniyor / İK'da →
Test / ödev → Mülakat (kaçıncı tur) → Teklif. Başvuru "Reddedildi", "Geri çekildi" ya da "Teklif kabul edildi" ile kapanır.
30 gün haber gelmezse "Sessiz" olarak işaretlenir. Uygulama dışında yaptığın başvuruları **+ Elle ekle** ile, gerçek
başvuru tarihiyle ekle.

Gmail'i bağlamak için **Ayarlar → Gmail bağlantısı**:
1. Google hesabında iki adımlı doğrulamayı aç.
2. https://myaccount.google.com/apppasswords sayfasında bir uygulama şifresi oluştur.
3. Adresini ve şifreyi yapıştır, **Bağla**'ya bas, sonra **Bağlantıyı test et**.

- Mailler 30 dakikada bir okunur (ayarlanabilir). Uygulama yalnızca okur; okundu işaretleri bile değişmez.
- Mailleri bilgisayarındaki Qwen değerlendirir. Şifre `data/mail_secret.json` dosyasında düz metin olarak durur ve repoya girmez.
- Net ilerlemeler kendiliğinden işlenir. Ret mailleri ve emin olunamayan eşleşmeler "Mailden öneri" olarak onayını bekler.
- Listede olmayan bir şirketten gelen işe alım mailleri "Eşleşmeyen mailler" bölümüne düşer.

Testler: `.venv\Scripts\pip install -r requirements-dev.txt`, sonra `.venv\Scripts\python -m pytest`.
Örnek maillerle gerçek Qwen denemesi: `.venv\Scripts\python scripts\mail_smoke.py`.

## CV nasıl kuruluyor? (uydurma yok)

`data/profile.json` senin CV'lerinden birebir alınan parçaları içerir: başlıklar, özetler,
yetenekler, deneyim ve proje maddeleri (İngilizce + Türkçe). CV üretici **sadece bu parçaları seçer ve sıralar**:
Qwen yalnızca parça kimliklerinden seçim yapabilir, yeni cümle yazamaz; seçimler ayrıca kodda doğrulanır.
İlanda olup sende olmayan şartlar CV'ye eklenmez, sana "CV'ye eklenmedi (sende yok)" diye gösterilir.
Yeni bir yetenek/deneyim kazandığında `data/profile.json`'a ekle.

- Dil: İngilizce; Türkiye'deki burslar (TÜBİTAK, YTB vb.) için otomatik Türkçe. Detayda elle de seçebilirsin.
- Format: tek sütun, tablo/görsel yok, standart başlıklar, metin tabanlı PDF ve DOCX.
  Workday / Taleo / SuccessFactors / iCIMS için DOCX ve AA/YYYY tarih, diğerleri için PDF önerilir.

## Kaynaklar

| Kaynak | Ne alınıyor |
|---|---|
| LinkedIn | Giriş yapmadan herkese açık arama: Türkiye (uzaktan), Bursa, İstanbul, EMEA (uzaktan) |
| Jobgether | Türkiye'den başvurulabilen uzaktan ilanlar |
| Alignerr, AfterQuery, DataAnnotation, micro1 | Herkese açık ilan listeleri (AI eğitim işleri) |
| Youthall | Staj, yeni mezun, management trainee, Bursa ilanları ve yetenek programları |
| Şirket kariyer siteleri | Bosch (SmartRecruiters, Türkiye). Ayarlar'dan Greenhouse/Lever/Ashby/SmartRecruiters şirketi eklenebilir |
| Burslar | TÜBİTAK BİDEB lisansüstü/uluslararası burslar, YTB duyuruları, Opportunity Desk ve Opportunities Corners RSS |

Konum kuralları (Ayarlar'dan değişir): ofis → Bursa; İstanbul → sadece büyük şirket listesindeki şirketler;
geri kalan her yer → sadece uzaktan ve Türkiye'den başvuruya açıksa.

## Notlar

- LinkedIn çok sık istek atılırsa geçici olarak engeller (HTTP 429). Uygulama bu durumda LinkedIn'i o tarama için
  durdurur ve bir sonraki taramada tekrar dener. İstekler arası bekleme Ayarlar'dan artırılabilir.
- Sitelerin yapısı değişirse ilgili kaynak 0 ilan döndürür; tarama günlüğü Ayarlar sayfasının altında ve
  `data/logs/` klasöründedir. Kaynak kodları `app/sources/` altında, her site ayrı dosyada.
- Ollama ayarları (8 GB VRAM'e sığması için): `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, bağlam 6144.
- Elle tarama (konsol): `.venv\Scripts\python -m app.scan` (sadece bazı kaynaklar: `--sources youthall,linkedin`).
