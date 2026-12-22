# Application Tracking + Gmail (IMAP) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "Başvurularım" tab that tracks every application through stages. The app reads Gmail over IMAP and has local Qwen move each application's stage, or suggest a move, from recruiting mails.

**Architecture:**
- A new `applications` module owns the stage model and DB rows. A `mail` package has three parts: reading (IMAP to plain dicts), classifying (prefilter, Qwen, pure decision rules) and a runner that ties them to the DB.
- The runner runs on its own scheduler thread.
- All Ollama calls go through one process-wide lock in `llm.chat_json`, so scan scoring and mail never hit the GPU at the same time.
- The UI is a fifth tab in the existing vanilla-JS app.

**Tech Stack:** Python 3.13 (`.venv`), FastAPI, SQLite, stdlib `imaplib`/`email`, Ollama qwen3.5:9b, vanilla JS, PowerShell toast. Test-only: pytest.

**Spec:** `docs/superpowers/specs/2026-12-19-basvuru-takibi-design.md`

## Global Constraints

- **Never write to Gmail.** Open folders with `EXAMINE` (read-only). Never use STORE, COPY, APPEND or EXPUNGE, and never send mail.
- **Keep mail on the machine.** Mail text goes only to local Ollama (`settings["llm"]["base_url"]`).
- **Protect the app password.**
  - It lives only in `data/mail_secret.json` as `{"email": ..., "app_password": ...}`.
  - No API response, log line or exception message may contain it. GET returns `{"email": ..., "has_password": bool}`.
- **Rejections are never applied automatically.** Stage `rejected` is always a suggestion, whatever the confidence.
- **Stages only move forward from mail.** Order: `applied < received < review < assessment < interview < offer`. Skips are allowed. Inside `interview`, a higher `interview_round` counts as forward.
- **Closed stages are** `rejected`, `withdrawn` and `accepted`. Mail for a closed application is only a suggestion. `accepted` is manual only.
- **"Sessiz" (silent) is computed, never stored.** It is true when the application is not closed and `last_event_at` is at least `settings["mail"]["silent_days"]` (default 30) days old.
- **Thresholds:** auto-apply at confidence ≥ 75. A suggestion is 40–74, or any result that fails validation. Below 40, a recruiting mail goes to unmatched only if no application_id came back; otherwise it is ignored.
- **No new runtime dependencies.** pytest goes into a new `requirements-dev.txt`.
- **Turkish stage labels** (exact): applied "Başvurdum", received "Başvuru alındı", review "İnceleniyor / İK'da", assessment "Test / ödev", interview "Mülakat", offer "Teklif", rejected "Reddedildi", withdrawn "Geri çekildi", accepted "Teklif kabul edildi". Silent: "Sessiz – muhtemelen olumsuz".
- **No `manual_lock_until` column.** The forward-only rule already gives the spec's lock behaviour: mail can't undo a manual move, and mail that doesn't advance still goes into the timeline.

## Review Focus

1. **A late "we received your application" mail arriving when the application is already at interview.** Stage stays; the event is recorded as a note (Task 3 `test_backward_mail_is_note`).
2. **Gmail with a Turkish UI**, where All Mail is `[Gmail]/Tüm Postalar`, possibly modified-UTF-7 encoded. Pick the folder from the `\All` flag, never by name (Task 4 `test_find_all_mail_by_flag`).
3. **HTML-only mail, quoted-printable bodies, non-UTF-8 charsets and encoded subjects** (`=?utf-8?B?...?=`) (Task 4 `test_parse_html_only_and_encoded_subject`).
4. **The app password is wrong or revoked.** The runner records an error string without the password, the status endpoint shows it, and the scheduler keeps running (Task 5 `test_auth_error_recorded_without_secret`).
5. **Ollama is down during a mail check.** The mail is not marked seen and is retried next round (Task 5 `test_llm_down_not_marked_seen`).

---

### Task 1: Test setup, schema, stage model

**Files:**
- Create: `requirements-dev.txt`, `tests/conftest.py`, `app/applications.py`, `tests/test_applications.py`
- Modify: `app/db.py` (SCHEMA), `config/settings.default.json` (add `mail` block)

**Interfaces:**
- Produces:
  - `STAGES: list[str]` (the six open stages in order) and `CLOSED: set[str]`.
  - `LABELS_TR: dict[str, str]` and `stage_rank(stage) -> int` (closed stages rank 99).
  - `is_forward(cur_stage, cur_round, new_stage, new_round) -> bool`.
  - `is_silent(app: dict, now: datetime, silent_days: int) -> bool`.
  - `create_from_job(c, job_id) -> int` (raises `ValueError("exists")` if one exists for that job).
  - `create_manual(c, company, title, url, category="job") -> int`.
  - `set_stage(c, app_id, stage, round=None, source="manual", summary_tr="", mail=None) -> None`. Inserts the event, updates `stage`, `interview_round`, `closed`, `last_event_at`, and sets `unread=1` when source != manual.
  - `add_note_event(c, app_id, summary_tr, mail) -> None` (event with `stage=NULL`).
  - `get(c, app_id) -> dict` (includes `events` list, newest first, and `silent`).
  - `list_apps(c, status, q, page, page_size, now, silent_days) -> dict` (`{items,total,page,pages}`). `status` is one of `ongoing` (not closed and not silent), `done` (closed), `silent` or `all`.
  - `migrate_applied_jobs(c) -> int`.
  - `delete_if_untouched(c, app_id) -> bool`.
  - Tables: `applications`, `application_events`, `mail_seen`, `mail_state`, with columns exactly as in the spec "Veri" section minus `manual_lock_until`. `mail_state(folder TEXT PRIMARY KEY, uidvalidity INTEGER, last_uid INTEGER)`. `applications.job_id` has a UNIQUE index (NULLs allowed).
  - Settings `mail` block: `{"enabled": false, "interval_minutes": 30, "first_run_days": 60, "silent_days": 30, "toast": true}`.
- `tests/conftest.py` provides fixture `conn`: an in-memory sqlite with `row_factory=sqlite3.Row` and `db.SCHEMA` applied, plus a helper `insert_job(conn, **kw)`.

- [ ] **Step 1: Install pytest.** Write `requirements-dev.txt` (`pytest==8.*`), then run `.venv/Scripts/python.exe -m pip install -r requirements-dev.txt`. Expected: success.
- [ ] **Step 2: Write failing tests** in `tests/test_applications.py`:
  ```python
  def test_forward_rules():
      assert is_forward("applied", None, "interview", 1)
      assert not is_forward("interview", 1, "received", None)
      assert is_forward("interview", 1, "interview", 2)
      assert not is_forward("interview", 2, "interview", 2)
      assert not is_forward("rejected", None, "offer", None)  # closed: never forward
  def test_create_from_job_copies_and_is_unique(conn): ...   # company/title/url copied; second call raises ValueError("exists"); jobs.status == 'applied'
  def test_set_stage_records_event_and_unread(conn): ...     # source="mail" -> unread 1, closed 0; set_stage(...,"rejected") -> closed 1
  def test_silent_is_computed(conn): ...                     # last_event_at 31 days ago -> silent True; closed app -> False
  def test_list_filters(conn): ...                           # ongoing/done/silent/all counts for a 3-app fixture
  def test_migrate_applied_jobs(conn): ...                   # 2 jobs status='applied' -> 2 apps stage 'applied'; rerun -> 0
  def test_delete_if_untouched(conn): ...                    # True with only the initial event; False after a mail event
  ```
- [ ] **Step 3: Run** `.venv/Scripts/python.exe -m pytest tests/test_applications.py -q`. Expected: FAIL (import error).
- [ ] **Step 4: Implement** the schema additions and `app/applications.py` per Interfaces. `create_*` inserts the initial event (stage `applied`, source `manual`) and sets `last_event_at=applied_at`. `init_db()` runs `migrate_applied_jobs` once, guarded by idempotency (the job_id is already present).
- [ ] **Step 5: Run the tests.** Expected: PASS.
- [ ] **Step 6: Commit.** `git commit -m "feat: application tracking schema and stage model"`

### Task 2: Applications API + "Başvurdum" integration

**Files:**
- Modify: `app/server.py` (`/api/job/status` at :110 and new routes)
- Test: `tests/test_api_applications.py` (FastAPI `TestClient` with `DB_PATH` monkeypatched to a tmp file)

**Interfaces:**
- Consumes: all of Task 1.
- Produces these HTTP routes (JSON):
  - `GET /api/apps?status=ongoing&q=&page=1` → `list_apps` result. Each item has `id, company, title, url, category, stage, stage_label, interview_round, closed, silent, unread, last_event_at, last_summary, pending_suggestion` (a `mail_seen` row or null).
  - `GET /api/app?id=` → `get` plus `job_exists: bool` and `has_cv: bool`. Opening it sets `unread=0`.
  - `POST /api/app` `{company,title,url,category}` → `{id}`. Responds 409 with `{"error":"duplicate_url","id":...}` if the url matches an existing application.
  - `POST /api/app/stage` `{id, stage, round?}` (manual).
  - `POST /api/app/notes` `{id, notes}`.
  - `POST /api/app/suggestion` `{msgid, accept: bool}`. Accept applies `set_stage(source="mail")`. Either way the `mail_seen.result` becomes `accepted_suggestion` / `dismissed`.
  - `GET /api/apps/unmatched` → `mail_seen` rows with result `unmatched`, newest first.
  - `POST /api/apps/unmatched/dismiss` `{msgid}`.
  - `POST /api/apps/unmatched/add` `{msgid}` creates a manual application from the row's `company`/`title` (falling back to the sender name) and applies its stage.
  - `GET /api/status` gains `apps_unread: int`, `mail: {enabled, running, last_check, error, queued}`.
- Behaviour change: `POST /api/job/status` with `applied` calls `create_from_job`, and returns 409 if the application already exists. With `new` it calls `delete_if_untouched` and returns 409 `{"error":"has_events"}` if that is False.

- [ ] **Step 1: Write failing tests:** `test_apply_button_creates_app`, `test_unapply_blocked_after_mail_event`, `test_manual_add_duplicate_url_409`, `test_suggestion_accept_and_dismiss`, `test_detail_clears_unread`, `test_status_has_apps_unread`.
- [ ] **Step 2: Run** `pytest tests/test_api_applications.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the routes in `server.py`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: applications API, apply button creates application"`

### Task 3: Mail classification (prefilter, Qwen, decision rules)

**Files:**
- Create: `app/mail/__init__.py`, `app/mail/classify.py`
- Modify: `app/llm.py` (wrap the POST in `chat_json` with module-level `GPU_LOCK = threading.Lock()`)
- Test: `tests/test_classify.py`

**Interfaces:**
- Consumes: `STAGES`, `CLOSED`, `is_forward` from Task 1; `llm.chat_json`.
- `Mail` is a dict with these keys: `msgid, uid, from_name, from_addr, subject, date (iso), text`.
- Produces:
  - `ATS_DOMAINS: tuple[str, ...]` (myworkday, workday, smartrecruiters, greenhouse, lever, ashbyhq, successfactors, taleo, icims, teamtailor, workable, personio, kariyer.net, youthall, jobvite, bamboohr, recruitee).
  - `NOISE_SENDERS: tuple[str, ...]`, covering LinkedIn job alerts (`jobalerts-noreply@linkedin.com`, `jobs-listings@linkedin.com`), Jobgether and Indeed digests, and `noreply@github.com`.
  - `prefilter(mail, apps) -> bool`.
  - `SCHEMA` (JSON schema: `is_application_update, application_id (int|null), stage (enum of STAGES + rejected + withdrawn), interview_round (int|null), confidence (0-100), company, title, summary_tr`).
  - `classify(settings, mail, apps) -> dict` (calls `chat_json`; Turkish system prompt; apps passed as `id | company | title | applied_at`; text truncated to 3000 chars).
  - `decide(res, mail, apps) -> dict`. Returns `{"action": "auto"|"suggest"|"note"|"unmatched"|"ignore", "application_id", "stage", "round"}`.
- `decide` rules, in order:
  1. If `not res["is_application_update"]`, return `ignore`.
  2. If the id is null or not in `apps`, return `unmatched` when `confidence >= 40`, else `ignore`.
  3. If `confidence < 40`, return `ignore`.
  4. If the stage is `rejected` or the application is closed, return `suggest`.
  5. If the company name (case-insensitive, accents folded) is absent from from_name+from_addr+subject+text and the sender domain is not in ATS_DOMAINS, return `suggest`.
  6. If another candidate has the same company and the app title is not in subject+text, return `suggest`.
  7. If the move is not forward, return `note`.
  8. If `confidence >= 75`, return `auto`; otherwise `suggest`.

- [ ] **Step 1: Write failing tests**, all pure with no Ollama:
  - `test_prefilter_company_or_ats`
  - `test_prefilter_skips_job_alerts`
  - `test_rejection_always_suggest` (confidence 99)
  - `test_backward_mail_is_note`
  - `test_closed_app_suggest`
  - `test_company_missing_suggest`
  - `test_two_same_company_ambiguous_suggest`
  - `test_high_confidence_forward_auto`
  - `test_mid_confidence_suggest`
  - `test_unknown_id_unmatched`
  - `test_classify_builds_prompt` (monkeypatch `chat_json`; assert the apps list and the truncated text appear in the user message)
- [ ] **Step 2: Run** `pytest tests/test_classify.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Add `GPU_LOCK` in `llm.py` around the `httpx.post` only.
- [ ] **Step 4: Run** the new tests plus all earlier ones. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: mail prefilter, Qwen classification and decision rules"`

### Task 4: IMAP reader and mail parsing

**Files:**
- Create: `app/mail/reader.py`, `tests/fixtures/mail/*.eml` (5 files: plain ack, HTML-only Workday rejection, Turkish quoted-printable interview invite, encoded-subject, LinkedIn alert)
- Test: `tests/test_reader.py`

**Interfaces:**
- Produces:
  - `parse_message(raw: bytes, uid: int) -> Mail`. Text is HTML converted to plain text via BeautifulSoup `get_text(" ")`, whitespace collapsed. Subject/from are decoded with `email.header.make_header`. Date is ISO UTC. msgid is taken from the `Message-ID` header (stripped of `<>`), falling back to `uid:<n>`.
  - `find_all_mail(imap) -> str`: parses `imap.list()` and returns the mailbox with the `\All` flag, quoted for `EXAMINE`. Falls back to `INBOX`.
  - `class AuthError(Exception)`.
  - `fetch_since(email, password, state: dict|None, first_run_days: int, imap_factory=imaplib.IMAP4_SSL) -> tuple[list[Mail], dict]`. Connects to `imap.gmail.com:993` and logs in (a login failure raises `AuthError` with a message that never includes the password). It `EXAMINE`s All Mail and reads UIDVALIDITY. If `state` is None or its uidvalidity differs, it runs `UID SEARCH SINCE <date>`; otherwise `UID SEARCH UID <last+1>:*` (dropping the echoed last uid). It fetches `BODY.PEEK[]` (PEEK keeps the read flag unchanged) and skips mails whose from_addr equals `email`. It returns the mails and the new state `{folder, uidvalidity, last_uid}`.

- [ ] **Step 1: Write failing tests:**
  - `test_parse_plain`
  - `test_parse_html_only_and_encoded_subject`
  - `test_parse_quoted_printable_turkish` (asserts "mülakat" appears in the text)
  - `test_find_all_mail_by_flag` (fake `list()` returning a Turkish `[Gmail]/T&APw-m Postalar` with `\All`)
  - `test_fetch_uses_examine_and_peek` (a fake IMAP class records commands; assert no `select`/`store` and that `BODY.PEEK[]` is used)
  - `test_uidvalidity_change_falls_back_to_since`
  - `test_auth_error_has_no_password`
- [ ] **Step 2: Run** `pytest tests/test_reader.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: read-only IMAP reader and mail parsing"`

### Task 5: Mail runner, secret storage, scheduler, toast, settings API

**Files:**
- Create: `app/mail/runner.py`, `app/notify.py`
- Modify: `app/server.py` (new mail thread in `main()`, settings routes), `app/config.py` (`MAIL_SECRET_PATH = DATA_DIR / "mail_secret.json"`, `load_mail_secret() -> dict|None`, `save_mail_secret(email, pw)`, `delete_mail_secret()`)
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: Tasks 1, 3 and 4.
- Produces:
  - `MAIL_STATE: dict` (`running, last_check, error, queued`).
  - `check_mail(settings, fetch=reader.fetch_since, classify_fn=classify.classify, notify_fn=notify.toast) -> dict` (counts per action).
  - `mail_loop()` (thread: every `interval_minutes`, or when `queued`, if enabled and a secret exists).
  - `notify.toast(title: str, body: str) -> None`. It uses PowerShell and the WinRT `ToastNotificationManager` with AUMID `{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe`. Text is passed through environment variables, not interpolated into the script. Exceptions are logged and swallowed.
  - Routes:
    - `GET /api/mail` → `{email, has_password, ...MAIL_STATE}`.
    - `PUT /api/mail/secret` `{email, app_password}` → saves.
    - `DELETE /api/mail/secret`.
    - `POST /api/mail/test` → `{ok, error}`. It logs in and examines only.
    - `POST /api/mail/check` → sets `queued=True` and returns `{queued: true}`.
- `check_mail` flow:
  1. Load the secret and state, then call `fetch`. On `AuthError` or OSError, set `MAIL_STATE["error"]` to a Turkish message, stop, and keep the state unchanged.
  2. For each mail not in `mail_seen`, run `prefilter`. If it is false, insert `ignored`.
  3. Otherwise run `classify`. On `LLMUnavailable`, stop the loop without inserting and without advancing `last_uid` past this mail.
  4. Run `decide` and apply the result. `auto` calls `set_stage(source="mail")`. `note` calls `add_note_event`. `suggest`, `unmatched` and `ignore` insert the matching `mail_seen` row.
  5. Save the state with `last_uid` set to the last fully processed uid.
  6. If `settings["mail"]["toast"]` is true, toast once per run when auto plus suggest is greater than 0. Title "İlan Radar – başvuru güncellemesi"; body names up to 3 companies with the new stage label.
  7. Delete `ignored` rows older than 180 days.

- [ ] **Step 1: Write failing tests** with fake fetch, classify and notify:
  - `test_auto_updates_stage_and_toasts`
  - `test_rejection_becomes_suggestion`
  - `test_seen_mail_not_reclassified`
  - `test_llm_down_not_marked_seen`
  - `test_auth_error_recorded_without_secret` (assert the password string is not in `MAIL_STATE["error"]` or in the API JSON)
  - `test_get_mail_never_returns_password`
- [ ] **Step 2: Run** `pytest tests/test_runner.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Start `mail_loop` in `main()` next to `_scheduler`.
- [ ] **Step 4: Run all tests.** Run `pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: Gmail check runner, scheduler thread, toast and settings API"`

### Task 6: Web UI

**Files:**
- Modify: `web/index.html`, `web/app.js`, `web/style.css`

**Interfaces:**
- Consumes the routes from Tasks 2 and 5.

**Requirements:**
- **Tabs:** add `<button class="tab" data-view="apps">Başvurularım <span class="count" id="c-apps"></span></button>` before Ayarlar. When `apps_unread > 0` the badge shows that number; when there is a mail error it shows "!".
- **Apps view:**
  - Status select (Devam eden / Sonuçlanan / Sessiz / Tümü).
  - Search box.
  - "+ Elle ekle" button (inline form: company, title, url, category).
  - "Gmail'i şimdi kontrol et" button with the last-check time or "bekliyor".
  - A red banner when there is an error.
  - A paginated card list (reuse `renderPager`).
  - A collapsible "Eşleşmeyen mailler" section with "Başvuru olarak ekle" and "Yok say".
- **Card:**
  - Company – title.
  - A 6-dot stepper with done, current and future states. When closed, the stepper is greyed and shows a closed badge; when silent, it shows a "Sessiz" badge.
  - The last summary and date.
  - A "yeni" pill when unread.
  - When a suggestion is pending, a box reading "Mailden öneri: <label> – Onayla / Yok say".
- **Detail pane:**
  - Stage select and round input (manual set).
  - A timeline listing date, label or "Not", source icon, mail subject and from.
  - "Gmail'de aç" link: `https://mail.google.com/mail/u/0/#search/rfc822msgid%3A<encodeURIComponent(msgid)>`.
  - Notes textarea, saved on blur.
  - "İlana git" (`safeUrl`).
  - CV download links when `has_cv`.
- **Settings → "Gmail" section:**
  - Email field.
  - Password field (`type=password`, `autocomplete=off`, empty after save, placeholder "kayıtlı" when `has_password`).
  - Kaydet, Bağlantıyı test et and Bağlantıyı kaldır buttons.
  - Enabled, interval_minutes and toast fields (saved through the existing settings PUT).
  - A short guide: enable 2-step verification, go to myaccount.google.com/apppasswords, create the password and paste it.
- **Job detail:** on a 409 from the existing "Başvurdum" button, show the Turkish error text.
- Every mail-derived string is rendered with `textContent` (the existing `el()` helper), never `innerHTML`.

- [ ] **Step 1: Implement** the HTML and CSS skeleton and the JS views.
- [ ] **Step 2: Restart the server and verify in the browser pane:**
  - The tab renders with an empty state.
  - Manual add appears as Devam eden.
  - A manual stage change moves the stepper.
  - The Gmail settings save shows "kayıtlı" and the password is not visible in the GET response.
  - No console errors.
- [ ] **Step 3: Commit.** `git commit -m "feat: Başvurularım tab and Gmail settings UI"`

### Task 7: End-to-end check with seeded mail

**Files:**
- Create: `scripts/mail_smoke.py` (runs `check_mail` with `fetch` replaced by the `.eml` fixtures and real Ollama, against a temp copy of the DB)

- [ ] **Step 1: Run** `.venv/Scripts/python.exe scripts/mail_smoke.py`. It seeds three applications (Bosch Image Processing, Bosch Embedded, Acme). Expected output:
  - the ack mail moves Acme to `received` (auto);
  - the Workday rejection gives a Bosch suggestion `rejected`;
  - the LinkedIn alert is ignored.
- [ ] **Step 2: Real Gmail (needs the user's app password, entered by the user).** Once the user has saved it, run "Bağlantıyı test et" and one "Gmail'i şimdi kontrol et". Report the counts per action. Nothing in Gmail changes (read flags too).
- [ ] **Step 3: README.** Add a "Başvuru takibi ve Gmail" section to the Turkish and English parts. Then run `pytest -q` (all PASS) and commit: `git commit -m "docs: application tracking + Gmail setup; smoke script"`.
