"use strict";
const $ = (s, el = document) => el.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) {
    let m = r.statusText;
    try { const d = (await r.json()).detail; if (d) m = typeof d === "string" ? d : JSON.stringify(d); } catch {}
    throw new Error(m);
  }
  return r.json();
};
const safeUrl = (u) => (typeof u === "string" && /^https?:\/\//i.test(u) ? u : null);

const SOURCE_NAMES = { linkedin: "LinkedIn", jobgether: "Jobgether", alignerr: "Alignerr", afterquery: "AfterQuery",
  dataannotation: "DataAnnotation", micro1: "micro1", youthall: "Youthall", scholarships: "Burs kaynakları" };
const srcName = (s) => SOURCE_NAMES[s] || (s.startsWith("ats:") ? s.slice(4) + " (kariyer sitesi)" : s);
const tagClass = (t) => t === "Dil şartı yüksek" ? "tag warn" : (["Uzaktan", "Bursa", "İstanbul", "Hibrit", "Büyük şirket"].includes(t) ? "tag loc" : (["Yeni mezun", "Staj"].includes(t) ? "tag grad" : "tag"));
const scoreClass = (s) => (s >= 70 ? "good" : s >= 45 ? "mid" : "bad");
const fmtDate = (s) => { if (!s) return ""; const d = new Date(s); return isNaN(d) ? s.slice(0, 10) : d.toLocaleDateString("tr-TR"); };

const state = { view: "job", page: 1, selected: null, filters: { q: "", source: "", tag: "", sort: "score", show: "active", min: 0 } };

// ------------------------------------------------------------------ tabs
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));
function switchView(v) {
  state.view = v; state.page = 1; state.selected = null;
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
  $("#list-view").classList.toggle("hidden", v === "settings" || v === "apps");
  $("#apps-view").classList.toggle("hidden", v !== "apps");
  $("#settings-view").classList.toggle("hidden", v !== "settings");
  if (v === "settings") renderSettings();
  else if (v === "apps") openApps();
  else { state.filters.source = ""; state.filters.tag = ""; clearDetail(); loadList(); }
}

// ------------------------------------------------------------------ list
const F = { q: $("#f-q"), source: $("#f-source"), tag: $("#f-tag"), sort: $("#f-sort"), show: $("#f-show"), min: $("#f-min") };
let qTimer;
F.q.addEventListener("input", () => { clearTimeout(qTimer); qTimer = setTimeout(() => { state.filters.q = F.q.value; state.page = 1; loadList(); }, 300); });
["source", "tag", "sort", "show", "min"].forEach((k) => F[k].addEventListener("change", () => { state.filters[k] = F[k].value; state.page = 1; loadList(); }));

async function loadList() {
  const f = state.filters;
  const p = new URLSearchParams({ category: state.view, page: state.page, q: f.q, source: f.source, tag: f.tag, sort: f.sort, show: f.show, min_score: f.min || 0 });
  let data;
  try { data = await api("/api/jobs?" + p); } catch (e) { $("#list-info").textContent = "Hata: " + e.message; return; }
  for (const c of ["job", "internship", "scholarship"]) $("#c-" + c).textContent = data.counts[c] ? `(${data.counts[c]})` : "";
  fillSelect(F.source, data.sources, f.source, "Tüm kaynaklar", srcName);
  fillSelect(F.tag, data.tags, f.tag, "Tüm etiketler");
  const from = data.total ? (data.page - 1) * data.page_size + 1 : 0;
  $("#list-info").textContent = `${data.total} ilan · ${from}–${Math.min(data.total, data.page * data.page_size)} gösteriliyor`;
  const ul = $("#list"); ul.replaceChildren();
  if (!data.items.length) ul.append(el("li", "empty-list", f.show === "active" ? "Bu listede henüz ilan yok. Sağ üstten “Şimdi Tara”ya bas." : "Bu filtrede ilan yok."));
  for (const it of data.items) ul.append(card(it));
  renderPager(data.page, data.pages);
}

function fillSelect(sel, values, current, allLabel, label = (x) => x) {
  sel.replaceChildren(new Option(allLabel, ""));
  for (const v of values) sel.append(new Option(label(v), v));
  sel.value = values.includes(current) ? current : "";
}

function card(it) {
  const li = el("li", "card" + (state.selected === it.id ? " selected" : ""));
  li.tabIndex = 0;
  li.append(el("div", "title", it.title));
  const sc = el("div", "score " + scoreClass(it.score), String(it.score));
  if (!it.llm_done) sc.append(el("span", "est", "tahmini"));
  li.append(sc);
  const meta = [it.company, it.location, srcName(it.source), it.posted_at ? fmtDate(it.posted_at) : ""].filter(Boolean).join(" · ");
  li.append(el("div", "meta", meta));
  const tags = el("div", "tags");
  for (const t of it.tags || []) tags.append(el("span", tagClass(t), t));
  if (it.excluded && it.exclude_reason) tags.append(el("span", "tag warn", "Elendi: " + it.exclude_reason));
  li.append(tags);
  const open = () => { state.selected = it.id; document.querySelectorAll(".card").forEach((c) => c.classList.remove("selected")); li.classList.add("selected"); showDetail(it.id); };
  li.addEventListener("click", open);
  li.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
  return li;
}

function renderPager(page, pages, nav = $("#pager"), go = (p) => { state.page = p; loadList(); $("#list").scrollTop = 0; }) {
  nav.replaceChildren();
  if (pages <= 1) return;
  const btn = (label, p, cur = false, dis = false) => { const b = el("button", "btn" + (cur ? " current" : ""), label); b.disabled = dis; b.addEventListener("click", () => go(p)); return b; };
  nav.append(btn("‹ Önceki", page - 1, false, page <= 1));
  const set = new Set([1, pages, page - 2, page - 1, page, page + 1, page + 2].filter((p) => p >= 1 && p <= pages));
  let prev = 0;
  for (const p of [...set].sort((a, b) => a - b)) {
    if (p - prev > 1) nav.append(el("span", null, "…"));
    nav.append(btn(String(p), p, p === page)); prev = p;
  }
  nav.append(btn("Sonraki ›", page + 1, false, page >= pages));
}

// ------------------------------------------------------------------ detail
function clearDetail() {
  const d = $("#detail"); d.className = "detail-pane empty";
  d.replaceChildren(el("div", "placeholder", "Detayını görmek için soldan bir ilan seç."));
}

async function showDetail(id) {
  const pane = $("#detail");
  pane.className = "detail-pane";
  pane.replaceChildren(el("div", "placeholder", "Yükleniyor…"));
  let j;
  try { j = await api("/api/job?id=" + encodeURIComponent(id)); } catch (e) { pane.replaceChildren(el("div", "placeholder", "Hata: " + e.message)); return; }
  const node = $("#tpl-detail").content.cloneNode(true);
  const root = node.firstElementChild;
  $(".d-title", root).textContent = j.title;
  $(".d-sub", root).textContent = [j.company, j.location, srcName(j.source), j.posted_at ? "İlan: " + fmtDate(j.posted_at) : "", "Bulundu: " + fmtDate(j.found_at)].filter(Boolean).join(" · ");
  const tags = $(".d-tags", root);
  for (const t of j.tags || []) tags.append(el("span", tagClass(t), t));
  $(".d-score", root).textContent = j.score;
  $(".d-score", root).parentElement.classList.add(scoreClass(j.score));
  const link = safeUrl(j.apply_url) || safeUrl(j.url);
  if (link) $(".d-link", root).href = link; else $(".d-link", root).classList.add("hidden");
  $(".d-applied", root).textContent = j.status === "applied" ? "Başvuruyu geri al" : "Başvurdum";
  $(".d-hide", root).textContent = j.status === "hidden" ? "Geri getir" : "Gizle";
  $(".d-applied", root).addEventListener("click", () => setStatus(j.id, j.status === "applied" ? "new" : "applied"));
  $(".d-hide", root).addEventListener("click", () => setStatus(j.id, j.status === "hidden" ? "new" : "hidden"));
  const rs = $(".d-rescore", root);
  rs.textContent = j.llm_done ? "Qwen ile yeniden puanla" : "Qwen ile puanla";
  rs.addEventListener("click", async () => {
    rs.disabled = true; rs.textContent = "Qwen düşünüyor…";
    try { await api("/api/job/score?id=" + encodeURIComponent(j.id), { method: "POST" }); showDetail(j.id); loadList(); }
    catch (e) { rs.textContent = "Hata: " + e.message; }
  });
  $(".close-detail", root).addEventListener("click", clearDetail);

  if (j.llm) {
    $(".d-eval", root).classList.remove("hidden");
    const m = $(".d-eval-meta", root);
    const L = j.llm;
    const add = (t, cls = "tag") => m.append(el("span", cls, t));
    add({ java: "Java/Backend profili", ml: "ML/CV profili", embedded: "Gömülü profili", academic: "Akademik profil", general: "Genel" }[L.track] || L.track);
    add(L.eligible ? "Başvurabilirsin" : "Uygunluk şüpheli", L.eligible ? "tag grad" : "tag warn");
    add(L.location_ok ? "Konum uygun" : "Konum uygun değil", L.location_ok ? "tag loc" : "tag warn");
    add("İngilizce şartı: " + ({ none: "yok", basic: "temel", intermediate: "orta", fluent: "akıcı" }[L.english_requirement] || L.english_requirement), L.english_requirement === "fluent" ? "tag warn" : "tag");
    if (L.deadline) add("Son başvuru: " + L.deadline, "tag warn");
    for (const r of L.reasons_tr || []) $(".d-reasons", root).append(el("li", null, r));
    for (const r of L.missing_tr || []) $(".d-missing", root).append(el("li", null, r));
    if (!(L.missing_tr || []).length) $(".d-missing", root).append(el("li", null, "—"));
  }
  if (j.excluded) { const x = $(".d-excluded", root); x.classList.remove("hidden"); x.textContent = "Bu ilan otomatik elendi: " + (j.exclude_reason || ""); }
  $(".d-desc", root).textContent = j.description || "(Açıklama alınamadı — ilan sayfasına git.)";

  const makeBtn = $(".cv-make", root);
  makeBtn.addEventListener("click", async () => {
    makeBtn.disabled = true; $(".cv-busy", root).classList.remove("hidden");
    try {
      const cv = await api("/api/job/cv?id=" + encodeURIComponent(j.id), { method: "POST", body: JSON.stringify({ lang: $(".cv-lang", root).value || null }) });
      renderCv(root, j.id, cv);
    } catch (e) { alert("CV oluşturulamadı: " + e.message); }
    makeBtn.disabled = false; $(".cv-busy", root).classList.add("hidden");
  });
  if (j.cv_files) { renderCv(root, j.id, j.cv_files); makeBtn.textContent = "CV'yi yeniden hazırla"; }
  pane.replaceChildren(root);
  pane.scrollTop = 0;
}

function renderCv(root, id, cv) {
  const box = $(".cv-result", root); box.classList.remove("hidden");
  $(".cv-ats", root).textContent = `Hedef başvuru sistemi: ${cv.ats_name} · Önerilen format: ${cv.recommended_format.toUpperCase()} · Dil: ${cv.lang === "tr" ? "Türkçe" : "İngilizce"}` + (cv.used_llm ? " · Qwen ile seçildi" : " · kural tabanlı seçildi");
  const tips = $(".cv-tips", root); tips.replaceChildren();
  for (const t of cv.tips_tr || []) tips.append(el("li", null, t));
  const kw = $(".cv-kw", root); kw.replaceChildren();
  kw.append(el("b", null, "İlanla eşleşen yeteneklerin: "));
  kw.append(document.createTextNode((cv.matched_keywords || []).join(", ") || "—"));
  if ((cv.missing_tr || []).length) {
    kw.append(el("br")); kw.append(el("b", null, "CV'ye eklenmedi (sende yok): "));
    kw.append(document.createTextNode(cv.missing_tr.join("; ")));
  }
  const enc = encodeURIComponent(id);
  const pdf = $(".cv-pdf", root), docx = $(".cv-docx", root);
  pdf.href = `/api/cv/download?id=${enc}&fmt=pdf&t=${Date.now()}`;
  docx.href = `/api/cv/download?id=${enc}&fmt=docx&t=${Date.now()}`;
  pdf.classList.toggle("rec", cv.recommended_format === "pdf");
  docx.classList.toggle("rec", cv.recommended_format === "docx");
  pdf.textContent = "PDF indir" + (cv.recommended_format === "pdf" ? " (önerilen)" : "");
  docx.textContent = "DOCX indir" + (cv.recommended_format === "docx" ? " (önerilen)" : "");
  $(".cv-preview", root).textContent = cv.preview || "";
}

async function setStatus(id, status) {
  try { await api("/api/job/status?id=" + encodeURIComponent(id), { method: "POST", body: JSON.stringify({ status }) }); }
  catch (e) { alert(e.message); }
  showDetail(id); loadList();
}

// ------------------------------------------------------------------ status / scan
$("#scan-btn").addEventListener("click", async () => { await api("/api/scan", { method: "POST" }); pollStatus(); });
let lastRunning = false;
async function pollStatus() {
  try {
    const s = await api("/api/status");
    const dot = $("#llm-dot");
    dot.className = "dot " + (s.llm_ok ? "ok" : "bad");
    dot.title = s.llm_ok ? `Qwen hazır (${s.model})` : `Qwen çalışmıyor (${s.model}) — Ollama açık mı?`;
    const msg = $("#scan-msg");
    if (s.scan.running) { msg.textContent = s.scan.message; $("#scan-btn").disabled = true; }
    else {
      $("#scan-btn").disabled = false;
      msg.textContent = s.last_scan ? `Son tarama: ${new Date(s.last_scan.finished_at).toLocaleString("tr-TR")} · ${s.last_scan.new} yeni` + (s.unscored ? ` · ${s.unscored} puan bekliyor` : "") : "Henüz tarama yapılmadı";
    }
    if (lastRunning && !s.scan.running && !["settings", "apps"].includes(state.view)) loadList();
    lastRunning = s.scan.running;
    onStatus(s);
    const logBox = $("#scan-log");
    if (logBox) logBox.textContent = s.log.join("\n");
  } catch { $("#llm-dot").className = "dot bad"; }
}
setInterval(pollStatus, 4000);

// ------------------------------------------------------------------ settings
const lines = (a) => (a || []).join("\n");
const unlines = (s) => s.split("\n").map((x) => x.trim()).filter(Boolean);

async function renderSettings() {
  const root = $("#settings-view");
  root.replaceChildren(el("p", null, "Yükleniyor…"));
  const [s, prof] = await Promise.all([api("/api/settings"), api("/api/profile")]);
  root.replaceChildren();
  root.append(el("h1", null, "Ayarlar"));
  const form = el("form"); root.append(form);
  const fs = (title) => { const f = el("fieldset"); f.append(el("legend", null, title)); form.append(f); return f; };
  const row = (parent, label, input) => { const r = el("label", "row"); r.append(el("span", null, label), input); parent.append(r); return input; };
  const ta = (v) => { const t = el("textarea"); t.value = v; return t; };
  const txt = (v, type = "text") => { const i = el("input"); i.type = type; i.value = v; return i; };

  const loc = fs("Konum kuralları");
  const onsite = row(loc, "Ofiste çalışabileceğin şehirler (her satıra bir)", ta(lines(s.location.onsite_cities)));
  const bigCities = row(loc, "Sadece büyük şirketse kabul edilen şehirler", ta(lines(s.location.big_company_cities)));
  const allowRemote = el("input"); allowRemote.type = "checkbox"; allowRemote.checked = s.location.allow_remote;
  row(loc, "Diğer her yerden uzaktan çalışma", allowRemote);
  const regions = row(loc, "Uzaktan ilanlarda kabul edilen bölgeler", ta(lines(s.location.remote_ok_regions)));
  const bigCos = row(loc, "Büyük şirket listesi (İstanbul kuralı için)", ta(lines(s.location.big_companies)));

  const se = fs("Arama kelimeleri");
  const jk = row(se, "İş arama kelimeleri", ta(lines(s.search.job_keywords)));
  const ik = row(se, "Staj arama kelimeleri", ta(lines(s.search.internship_keywords)));
  const nk = row(se, "Yeni mezun / program kelimeleri", ta(lines(s.search.new_grad_keywords)));
  const ex = row(se, "Başlıkta geçerse ele (kıdem)", ta(lines(s.search.exclude_title_words)));
  const days = row(se, "LinkedIn: son kaç günün ilanları", txt(s.search.linkedin_posted_within_days, "number"));
  const lpages = row(se, "LinkedIn: sorgu başına sayfa (25 ilan)", txt(s.search.linkedin_pages_per_query, "number"));
  const ldet = row(se, "LinkedIn: tarama başına en fazla detay", txt(s.search.linkedin_max_details, "number"));

  const so = fs("Kaynaklar");
  const checks = el("div", "checks"); so.append(checks);
  const srcBoxes = {};
  for (const [k, v] of Object.entries(s.sources)) {
    const l = el("label"); const c = el("input"); c.type = "checkbox"; c.checked = v; srcBoxes[k] = c;
    l.append(c, document.createTextNode(" " + ({ company_ats: "Şirket kariyer siteleri", scholarships: "Burs kaynakları" }[k] || srcName(k))));
    checks.append(l);
  }
  const ats = row(so, "Şirket kariyer siteleri (JSON)", ta(JSON.stringify(s.company_ats, null, 1)));
  const feeds = row(so, "Burs RSS beslemeleri", ta(lines(s.scholarship_feeds)));

  const sc = fs("Tarama ve yapay zekâ");
  const interval = row(sc, "Otomatik tarama aralığı (saat)", txt(s.scan.interval_hours, "number"));
  const maxllm = row(sc, "Tarama başına Qwen ile puanlanacak ilan", txt(s.scan.max_llm_per_scan, "number"));
  const delay = row(sc, "İstekler arası bekleme (sn)", txt(s.scan.request_delay_seconds, "number"));
  const keep = row(sc, "İlanları kaç gün sakla", txt(s.scan.keep_days, "number"));
  const model = row(sc, "Ollama modeli", txt(s.llm.model));
  const llmOn = el("input"); llmOn.type = "checkbox"; llmOn.checked = s.llm.enabled; row(sc, "Qwen kullan", llmOn);
  const psize = row(sc, "Sayfa başına ilan", txt(s.ui.page_size, "number"));

  const ma = fs("Başvuru takibi");
  const mailOn = el("input"); mailOn.type = "checkbox"; mailOn.checked = s.mail.enabled; row(ma, "Gmail'i otomatik kontrol et", mailOn);
  const mailInt = row(ma, "Kontrol aralığı (dakika, en az 5)", txt(s.mail.interval_minutes, "number"));
  const firstDays = row(ma, "İlk kontrolde kaç gün geriye bakılsın", txt(s.mail.first_run_days, "number"));
  const silentDays = row(ma, "Kaç gün haber gelmezse “Sessiz” sayılsın", txt(s.mail.silent_days, "number"));
  const toastOn = el("input"); toastOn.type = "checkbox"; toastOn.checked = s.mail.toast; row(ma, "Windows bildirimi göster", toastOn);

  const bar = el("div", "bar");
  const save = el("button", "btn primary", "Kaydet"); save.type = "submit";
  const reset = el("button", "btn", "Varsayılanlara dön"); reset.type = "button";
  const saved = el("span", "saved hidden", "Kaydedildi ✓");
  bar.append(save, reset, saved); form.append(bar);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    let atsVal;
    try { atsVal = JSON.parse(ats.value || "[]"); } catch { alert("Şirket kariyer siteleri geçerli JSON değil"); return; }
    s.location = { ...s.location, onsite_cities: unlines(onsite.value), big_company_cities: unlines(bigCities.value), allow_remote: allowRemote.checked,
      remote_ok_regions: unlines(regions.value), big_companies: unlines(bigCos.value) };
    s.search = { ...s.search, job_keywords: unlines(jk.value), internship_keywords: unlines(ik.value), new_grad_keywords: unlines(nk.value),
      exclude_title_words: unlines(ex.value), linkedin_posted_within_days: +days.value || 14, linkedin_pages_per_query: +lpages.value || 1, linkedin_max_details: +ldet.value || 25 };
    for (const k in srcBoxes) s.sources[k] = srcBoxes[k].checked;
    s.company_ats = atsVal; s.scholarship_feeds = unlines(feeds.value);
    s.scan = { ...s.scan, interval_hours: +interval.value || 12, max_llm_per_scan: +maxllm.value || 100, request_delay_seconds: +delay.value || 2, keep_days: +keep.value || 45 };
    s.llm = { ...s.llm, model: model.value.trim(), enabled: llmOn.checked };
    s.mail = { ...s.mail, enabled: mailOn.checked, interval_minutes: Math.max(5, +mailInt.value || 30), first_run_days: +firstDays.value || 60, silent_days: +silentDays.value || 30, toast: toastOn.checked };
    s.ui = { ...s.ui, page_size: +psize.value || 20 };
    await api("/api/settings", { method: "PUT", body: JSON.stringify(s) });
    saved.classList.remove("hidden"); setTimeout(() => saved.classList.add("hidden"), 2500);
  });
  reset.addEventListener("click", async () => { if (confirm("Tüm ayarlar varsayılana dönsün mü?")) { await api("/api/settings/reset", { method: "POST" }); renderSettings(); } });

  await mailSettings(root, form);

  // profile (read-only)
  const pf = el("fieldset"); pf.append(el("legend", null, "CV'lerinden çıkarılan profil (yapboz parçaları)")); root.append(pf);
  pf.append(el("p", null, "CV'ler yalnızca bu parçalardan kurulur. Değiştirmek için data/profile.json dosyasını düzenle."));
  const sv = el("div", "skills-view"); pf.append(sv);
  const groups = {};
  for (const sk of prof.skills) (groups[sk.group] ||= []).push(sk.name);
  for (const [g, names] of Object.entries(groups)) { const d = el("div", "grp"); d.append(el("b", null, prof.skill_groups[g].tr + ":"), document.createTextNode(" " + names.join(", "))); sv.append(d); }
  const facts = prof.facts_for_matching;
  sv.append(el("p", null, `Eğitim: ${facts.current_status}; ${facts.degree}. İngilizce: ${facts.english_level}.`));
  const nb = prof.experience.reduce((a, e) => a + e.bullets.length, 0) + prof.projects.reduce((a, p) => a + p.bullets.length, 0);
  sv.append(el("p", null, `${prof.experience.length} deneyim, ${prof.projects.length} proje, ${nb} madde, ${Object.keys(prof.summaries).length} özet varyantı.`));

  const lg = el("fieldset"); lg.append(el("legend", null, "Son tarama günlüğü")); root.append(lg);
  const logBox = el("div", "log"); logBox.id = "scan-log"; lg.append(logBox);
  pollStatus();
}

// ------------------------------------------------------------------ init
window.addEventListener("DOMContentLoaded", () => { loadList(); pollStatus(); });
