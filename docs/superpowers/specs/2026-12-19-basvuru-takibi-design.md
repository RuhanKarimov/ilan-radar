# Başvuru takibi ve Gmail kontrolü: tasarım

Tarih: 2026-12-19

## Amaç ve neden

Kullanıcı ilanlara uygulamanın dışında, elle başvuruyor. Sonrasında şirketlerden
gelen maillerin (alındı onayı, test daveti, mülakat, red, teklif) hangi başvuruya
ait olduğunu ve sürecin nerede olduğunu kafasında tutmak zorunda kalıyor. İstenen:

- Yeni bir "Başvurularım" sekmesi. Burada tüm başvurular (devam eden ve cevabı
  gelmiş olanlar) kutular halinde görünür. Her kutu son aşamayı gösterir.
- Uygulama Gmail'i kendisi düzenli olarak okur, ilgili maili doğru başvuruyla
  eşleştirir, aşamayı günceller ve kullanıcıyı bilgilendirir.

## Hedefler

- Aşamalı süreç: Başvurdum → Başvuru alındı → İnceleniyor / İK'ya iletildi →
  Test / ödev → Mülakat (tur numarasıyla) → Teklif. Her noktada kapanış durumu
  olarak "Reddedildi" ya da "Geri çekildi" seçilebilir. Son kapanış durumu
  "Teklif kabul edildi"dir.
- 30 gün boyunca ne mail ne elle güncelleme gelirse başvuru otomatik olarak
  "Sessiz – muhtemelen olumsuz" diye işaretlenir. Bu, kapanış değildir: mail
  gelirse süreç kaldığı yerden devam eder.
- Her başvurunun bir zaman çizelgesi olur: hangi tarihte hangi aşamaya geçtiği,
  bunun nedeni (mail ya da elle) ve mailin konusu, göndereni ve Gmail'de açma linki.
- İlan detayındaki mevcut "Başvurdum" düğmesi bir başvuru kaydı oluşturur.
  Uygulamada olmayan bir başvuru, şirket, pozisyon ve link girilerek elle eklenebilir.
- Aşama her zaman elle değiştirilebilir. Elle değiştirilen aşama, maille gelen
  güncellemeden önce gelir.
- Bilgilendirme:
  - "Başvurularım" sekmesinde okunmamış güncellemeler için bir rozet.
  - Güncellenen kutuda bir "yeni" işareti.
  - Windows bildirimi.

## Hedef dışı

- Başvuruyu otomatik yapmak (kullanıcı kuralı: başvuru her zaman elle yapılır).
- Mail göndermek, cevap yazmak, mail silmek ya da etiketlemek. Uygulama Gmail'i
  yalnızca okur.
- Gmail dışındaki posta servisleri. IMAP genel olduğu için ileride ayara eklenebilir,
  ama şimdi test edilmeyecek.

## Kesinlikle olmaması gerekenler

- Mail içeriğinin bilgisayar dışına çıkması. Değerlendirmeyi yerel Qwen yapar.
- Uygulama şifresinin repoya, loglara ya da arayüze sızması. API şifreyi asla
  geri döndürmez; yalnızca "kayıtlı" bilgisini verir.
- İlgisiz bir mailin (bülten, LinkedIn bildirimi, iş ilanı uyarısı) bir başvurunun
  aşamasını değiştirmesi. Bu yüzden emin olunamayan eşleşmeler otomatik
  uygulanmaz, öneri olarak gösterilir.
- Aşamanın yanlışlıkla geri gitmesi. Örneğin "Mülakat" aşamasındaki bir başvuru,
  geç gelen bir "başvurunuz alındı" maili yüzünden "Başvuru alındı"ya dönmemeli.

## Kısıtlar

- Gmail'e IMAP ve Google "uygulama şifresi" ile erişilir (kullanıcının seçimi).
  Bunun için Google hesabında iki adımlı doğrulama açık olmalı. Şifreyi kullanıcı
  ayarlar sayfasına kendisi girer.
- Mevcut yapı korunur: FastAPI, SQLite, vanilla JS, Ollama'daki qwen3.5:9b ve
  `server.py` içindeki zamanlayıcı döngüsü.
- Yeni bir Python paketi eklenmez. IMAP için standart `imaplib` ve `email`
  kullanılır. Windows bildirimi PowerShell ile, WinRT toast API'si üzerinden
  gösterilir.
- İlan taraması ve mail değerlendirmesi aynı GPU'yu kullanır, bu yüzden ikisi
  aynı anda Qwen çağırmaz. Mail işi, tarama çalışırken bekler.

## Değerlendirilen yaklaşımlar

1. **Uygulama Gmail'i IMAP ile okur, mailleri yerel Qwen değerlendirir.** Seçilen
   yaklaşım. Tamamen otomatik çalışır ve içerik bilgisayarda kalır. Dezavantajı,
   uygulama şifresinin teknik olarak tüm posta kutusuna erişim vermesi. Kod
   klasörleri salt-okunur (`EXAMINE`) açar.
2. **Claude, Gmail MCP bağlantısıyla zamanlanmış bir görevde okur ve uygulamaya
   yazar.** Kurulumu kolay, ama Claude masaüstü uygulamasının açık olmasını ve
   Claude kullanım hakkını gerektirir; mail içeriği de Claude'a gider. Kullanıcı
   bunu seçmedi.
3. **Gmail API ve OAuth (salt-okunur izin).** İzin dar olur, ancak Google Cloud
   projesi kurmak gerekir. Doğrulanmamış uygulamalarda yenileme anahtarı 7 günde
   bir düştüğü için kullanıcının her hafta yeniden giriş yapması gerekir. Elendi.

## Çalışma şekli

### Veri

- **`applications` tablosu:**
  - Alanlar: id, job_id (boş olabilir; elle eklenenlerde boş), company, title,
    url, category, applied_at, stage, interview_round, closed (0/1),
    last_event_at, unread (0/1), manual_lock_until, notes.
  - Şirket, pozisyon ve link başvuru anında ilandan kopyalanır, böylece eski
    ilan temizliği kaydı etkilemez.
- **`application_events` tablosu:** application_id, at, stage, round, source
  (`manual` | `mail` | `auto`), mail_msgid, mail_from, mail_subject, summary_tr.
- **`mail_seen` tablosu:**
  - Alanlar: msgid, uid, received_at, result (`ignored` | `matched` |
    `suggested` | `unmatched`), application_id, stage, confidence, summary_tr.
  - Aynı mail iki kez değerlendirilmez.
  - Öneriler de burada tutulur.
- Mevcut `jobs.status='applied'` kayıtları ilk açılışta `applications` tablosuna
  "Başvurdum" aşamasıyla taşınır.
- **Şifre ve hesap:** `data/mail_secret.json` dosyasında durur (adres ve uygulama
  şifresi). `data/*` git'te yok sayıldığı için repoya girmez.
- **Ayarlar** (`settings.json` → `mail`): etkin mi, kaç dakikada bir kontrol
  edileceği (varsayılan 30), ilk taramada kaç gün geriye bakılacağı (varsayılan
  60), sessiz sayılma süresi (30 gün), Windows bildiriminin açık olup olmadığı.

### Mail okuma döngüsü (zamanlayıcıda, ayrı bir iş)

1. IMAP'e bağlanılır, `[Gmail]/All Mail` (Türkçe arayüzde `[Gmail]/Tüm Postalar`)
   `EXAMINE` ile salt-okunur açılır. Klasör adı, `LIST` yanıtındaki `\All`
   bayrağından bulunur.
2. Son görülen UID'den sonraki mailler alınır. İlk çalışmada son 60 gün okunur.
   Gelen kutusu dışında, kullanıcının kendi gönderdiği mailler atlanır.
3. **Ucuz ön eleme (kodla):** Bir mail Qwen'e ancak şu durumlarda gider:
   - gönderen adı, adresi ya da konu, açık bir başvurunun şirket adını içeriyorsa;
   - ya da gönderen bilinen bir ATS alan adıysa (myworkday, smartrecruiters,
     greenhouse, lever, ashby, successfactors, taleo, icims, teamtailor,
     workable, personio, kariyer.net, youthall vb.) ya da konu/gövde işe alım
     ifadeleri içeriyorsa (application, başvuru, interview, mülakat, assessment,
     unfortunately, maalesef, offer, teklif...).
   - Bülten ve iş ilanı uyarısı göndericileri (LinkedIn job alerts, Jobgether
     digest, Indeed) atlanır.
4. **Qwen değerlendirmesi:** Qwen'e mailin göndereni, konusu, tarihi ve ilk
   yaklaşık 3000 karakterlik düz metni, ayrıca açık başvuruların listesi
   (id, şirket, pozisyon, başvuru tarihi) verilir. JSON şemasıyla şunlar döner:
   - `is_application_update` (bool)
   - `application_id` (listeden biri ya da null)
   - `stage` (enum)
   - `interview_round` (sayı ya da null)
   - `confidence` (0–100)
   - `summary_tr` (bir cümle)

   Şirket listede yoksa Qwen'in `company` ve `title` alanlarını da çıkarması
   istenir.
5. **Koddaki doğrulama:**
   - `application_id` gerçekten açık başvurulardan biri olmalı.
   - Mailde ya o şirketin adı ya da bilinen bir ATS izi bulunmalı.
   - Aşama yalnızca ileri gidebilir. İstisnalar: kapanış durumları her zaman
     kabul edilir; mülakatta tur numarası artabilir.
   - Kullanıcı aşamayı son 24 saat içinde elle değiştirdiyse (`manual_lock_until`),
     mail o aşamayı geri almaz.
6. **Sonucun uygulanması:**
   - Doğrulama geçtiyse ve güven ≥ 75 ise aşama güncellenir, olay eklenir,
     başvuru okunmadı olarak işaretlenir ve bildirim gönderilir.
   - Güven 40–74 arasındaysa ya da doğrulama kısmen geçtiyse kayıt öneri olarak
     tutulur. Kutuda "Mailden öneri: Mülakat – onayla / yok say" görünür.
   - İşe alımla ilgili olduğu halde hiçbir başvuruyla eşleşmeyen mailler
     "Eşleşmeyen mailler" listesine düşer. Oradan tek tıkla yeni başvuru olarak
     eklenebilir.
7. Mail işi bittiğinde, 30 günü geçmiş ve kapanmamış başvurular "Sessiz" olarak
   işaretlenir.

### Arayüz

- Sekmeler: İş, Staj, Burs, **Başvurularım (rozet)**, Ayarlar.
- **Başvurularım sekmesinin üst kısmı:**
  - Durum filtresi: Devam eden / Sonuçlanan / Sessiz / Tümü.
  - Arama kutusu ve "+ Elle ekle" düğmesi.
  - "Gmail'i şimdi kontrol et" düğmesi ve son kontrol zamanı.
- **Kutular:** sayfalanmış liste, mevcut listelerle aynı görünümde. Her kutuda:
  - şirket – pozisyon;
  - aşama şeridi (adım çubuğu, mevcut adım vurgulu);
  - son olayın tarihi ve tek cümlelik özeti;
  - "yeni" işareti ya da bekleyen öneri.
- **Kutu detayı:**
  - zaman çizelgesi;
  - aşamayı elle değiştirme;
  - not alanı;
  - ilana ve "Gmail'de aç" linklerine gitme;
  - CV indirme (ilan için daha önce CV üretildiyse).
- **Ayarlar → Gmail bölümü:**
  - e-posta adresi, uygulama şifresi alanı (yazılınca kaydedilir, geri gösterilmez);
  - "Bağlantıyı test et";
  - kontrol aralığı, açık/kapalı, Windows bildirimi açık/kapalı;
  - uygulama şifresinin nasıl alınacağını adım adım anlatan kısa bir rehber.

```
[İş] [Staj] [Burs] [Başvurularım ●2] [Ayarlar]
Devam eden ▾   ara...            [+ Elle ekle] [Gmail'i kontrol et]  son: 14:05
┌──────────────────────────────────────────────────────────────┐
│ Bosch – Image Processing Engineer                     ● yeni  │
│ ●──●──●──○──○   Başvurdum › Alındı › İnceleniyor              │
│ 19.12 · "Başvurunuz ilgili birime iletildi"                   │
└──────────────────────────────────────────────────────────────┘
```

## Kullanıcının kararları

- Gmail'e erişim IMAP ve uygulama şifresiyle olacak, mailleri uygulama kendisi okuyacak.
- Aşamalar ve 30 günlük sessizlik kuralı yukarıdaki öneriyle aynı; kullanıcı itiraz etmedi.

## Netleştirmeler (tasarımcının kararları; inceleme sonrası)

- **Tek doğru kaynak `applications` tablosudur.**
  - "Başvurdum" düğmesi bir başvuru kaydı oluşturur. Ayrıca `jobs.status='applied'`
    yapar, böylece ilan ana listelerden çıkar ve mevcut "Başvurduklarım" filtresi
    çalışmaya devam eder.
  - Bir ilan için yalnızca bir başvuru olabilir (`job_id` tekil). Elle eklenen
    başvuruda aynı link zaten varsa uyarı gösterilir.
  - "Başvuruyu geri al" yalnızca başvurunun ilk kaydı dışında hiçbir olayı yoksa
    kaydı siler. Olay varsa silmez; geri çekmek için "Geri çekildi" kullanılır.
- **Gmail hatası:**
  - Şifre yanlışsa, iptal edildiyse ya da IMAP kapalıysa hata `/api/status`'a
    yazılır. Başvurularım sekmesinde kırmızı bir şerit görünür ve sekme
    rozetinde "!" çıkar.
  - Ayarlarda "Bağlantıyı kaldır" düğmesi `mail_secret.json` dosyasını siler.
    Mail kontrolünü kapatmak şifreyi silmez.
- **İmleç:** Klasör, UIDVALIDITY ve son UID bir `mail_state` tablosunda tutulur.
  UIDVALIDITY değişirse son 60 gün yeniden okunur; daha önce görülen mailler
  msgid ile atlanır.
- **Eşzamanlılık:**
  - Mail işi kendi iş parçacığında çalışır. Qwen çağrıları, taramadaki puanlama
    da dahil, ortak bir GPU kilidiyle sırayla yapılır.
  - Tarama sürerken "Gmail'i şimdi kontrol et" isteği kuyruğa alınır ve arayüz
    "bekliyor" gösterir.
  - Ollama kapalıysa mail görülmüş sayılmaz ve bir sonraki turda yeniden denenir.
- **Aşamalar:**
  - Sıra sabittir: Başvurdum < Alındı < İnceleniyor < Test < Mülakat < Teklif.
    Adım atlamak serbesttir.
  - Kapanmış (Reddedildi, Geri çekildi, Teklif kabul edildi) bir başvuruya gelen
    mail asla otomatik uygulanmaz, yalnızca öneri olur.
  - "Sessiz" saklanan bir aşama değildir. `last_event_at` üzerinden 30 gün
    geçmişse ve başvuru kapanmamışsa hesaplanan bir işarettir.
- **Ret mailleri (kullanıcının kararı):** "Reddedildi" hiçbir zaman otomatik
  uygulanmaz. Güven ne olursa olsun öneri olarak gösterilir ve bildirim gönderilir;
  kapanış ancak kullanıcı onaylayınca olur.
- **Eşleştirme adayları:** açık ve sessiz başvurular. Aynı şirkette birden fazla
  başvuru varsa ve mail pozisyonu açıkça belirtmiyorsa eşleşme yalnızca öneri olur.
- **Eşleşmeyen mailler:** Başvurularım sekmesinde katlanabilir bir bölümde
  durur. Her biri için "Başvuru olarak ekle" ve "Yok say" seçenekleri vardır.
  `ignored` kayıtlar 180 günde temizlenir.
- **Windows bildirimi:**
  - Sunucu, oturum açılışında çalışan zamanlanmış görev olarak kullanıcının
    oturumunda başlar. Bu yüzden toast, PowerShell'in kayıtlı AppUserModelID'si
    ile gösterilir.
  - Bildirim başarısız olursa yalnızca rozet kalır; hata loglanır.
- **Elle kilit:** 24 saat içinde mail, aşamayı yalnızca ileri götürebilir.
  Geri götürmeyen mailler de zaman çizelgesine yazılır.
- **Silinmiş ilan:** Başvuru kendi şirket, pozisyon ve link kopyasıyla görünmeye
  devam eder. CV linki `job_id` üzerinden bulunur; ilan silinmişse gizlenir.

## Yapımcıya bırakılanlar

- HTML'den düz metne çevirme ayrıntıları ve karakter seti işleme.
- Ön elemedeki ifade listesinin son hali.
- Bildirim betiğinin tam biçimi.
- Ekran yerleşimiyle ilgili küçük kararlar.
- Test: Gmail'in yerine geçecek sahte bir IMAP kaynağı ya da `.eml` dosyalarıyla
  çalışan bir test yolu. Eşleştirme ve aşama kuralları için birim testleri.
