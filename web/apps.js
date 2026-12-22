"use strict";
// "Başvurularım" tab + Gmail settings. Mail text is untrusted: everything goes through el()/textContent, never innerHTML.
const STAGES = [["applied", "Başvurdum"], ["received", "Başvuru alındı"], ["review", "İnceleniyor / İK'da"], ["assessment", "Test / ödev"], ["interview", "Mülakat"], ["offer", "Teklif"]];
const CLOSED_STAGES = [["rejected", "Reddedildi"], ["withdrawn", "Geri çekildi"], ["accepted", "Teklif kabul edildi"]];
const appState = { page: 1, status: "ongoing", q: "", selected: null, unread: null, mail: null };
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });
const button = (label, fn, cls = "btn") => {
  const b = el("button", cls, label); b.type = "button";
  b.addEventListener("click", async (e) => {
    e.stopPropagation(); b.disabled = true;
    try { await fn(); } catch (err) { alert(err.message); }
    b.disabled = false;
  });
  return b;
};
const stageText = (a) => a.stage_label + (a.stage === "interview" ? ` (${a.interview_round || a.round || 1}. tur)` : "");

function openApps() {
  Object.assign(appState, { page: 1, selected: null });
  clearAppDetail(); loadApps(); loadUnmatched(); renderMailBar();
}
function clearAppDetail() {
  const d = $("#app-detail"); d.className = "detail-pane empty";
  d.replaceChildren(el("div", "placeholder", "Süreci görmek için soldan bir başvuru seç."));
}

async function loadApps() {
  let data;
  try { data = await api("/api/apps?" + new URLSearchParams({ status: appState.status, q: appState.q, page: appState.page })); }
  catch (e) { $("#apps-info").textContent = "Hata: " + e.message; return; }
  if (appState.page > data.pages) { appState.page = data.pages; return loadApps(); }
  $("#apps-info").textContent = `${data.total} başvuru`;
  const ul = $("#apps-list"); ul.replaceChildren();
  if (!data.items.length) ul.append(el("li", "empty-list", appState.status === "ongoing" && !appState.q
    ? "Devam eden başvurun yok. Bir ilanda “Başvurdum”a bas ya da “+ Elle ekle” ile ekle." : "Bu filtrede başvuru yok."));
  for (const a of data.items) ul.append(appCard(a));
  renderPager(data.page, data.pages, $("#apps-pager"), (p) => { appState.page = p; loadApps(); ul.scrollTop = 0; });
}

function stepper(a) {
  const box = el("div", "stepper" + (a.closed ? " closed" : ""));
  const cur = STAGES.findIndex(([s]) => s === a.stage);
  STAGES.forEach(([, label], i) => {
    const s = el("span", "step" + (i < cur ? " done" : i === cur ? " current" : ""));
    s.title = label; box.append(s);
  });
  box.append(el("span", "step-label" + (a.stage === "accepted" ? " good" : a.closed ? " bad" : ""), stageText(a)));
  return box;
}

function suggestionBox(sg, refresh) {
  const box = el("div", "suggestion");
  box.append(el("div", null, `Mailden öneri: ${stageText(sg)}`));
  if (sg.summary_tr) box.append(el("div", "s-sum", sg.summary_tr));
  box.append(el("div", "s-from", [sg.mail_from, sg.mail_subject, fmtDate(sg.received_at)].filter(Boolean).join(" · ")));
  const answer = (accept) => async () => { await post("/api/app/suggestion", { msgid: sg.msgid, accept }); refresh(); };
  const bar = el("div", "s-bar");
  bar.append(button("Onayla", answer(true), "btn primary"), button("Yok say", answer(false)), gmailLink(sg.msgid));
  box.append(bar);
  return box;
}

function gmailLink(msgid) {
  const a = el("a", "g-link", "Gmail'de aç ↗");
  if (msgid.startsWith("uid:")) { a.classList.add("hidden"); return a; }
  a.href = "https://mail.google.com/mail/u/0/#search/" + encodeURIComponent("rfc822msgid:" + msgid);
  a.target = "_blank"; a.rel = "noopener noreferrer";
  a.addEventListener("click", (e) => e.stopPropagation());
  return a;
}

function appCard(a) {
  const li = el("li", "card app-card" + (appState.selected === a.id ? " selected" : ""));
  li.tabIndex = 0;
  const t = el("div", "title", `${a.company || "—"} – ${a.title}`);
  if (a.unread) t.append(el("span", "pill-new", "yeni"));
  if (a.silent) t.append(el("span", "tag warn", "Sessiz – muhtemelen olumsuz"));
  li.append(t, stepper(a), el("div", "meta", [fmtDate(a.last_event_at), a.last_summary].filter(Boolean).join(" · ")));
  if (a.pending_suggestion) li.append(suggestionBox(a.pending_suggestion, () => { loadApps(); if (appState.selected === a.id) showApp(a.id); pollStatus(); }));
  const open = () => { appState.selected = a.id; showApp(a.id).then(() => { loadApps(); pollStatus(); }); };
  li.addEventListener("click", open);
  li.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === li) open(); });
  return li;
}

async function showApp(id) {
  const pane = $("#app-detail");
  let a;
  try { a = await api("/api/app?id=" + id); } catch (e) { pane.className = "detail-pane"; pane.replaceChildren(el("div", "placeholder", "Hata: " + e.message)); return; }
  if (appState.selected !== id) return;
  const refresh = () => { showApp(id); loadApps(); pollStatus(); };
  const root = el("div", "detail");
  const close = el("button", "btn ghost close-detail", "✕"); close.setAttribute("aria-label", "Kapat");
  close.addEventListener("click", () => { appState.selected = null; clearAppDetail(); });
  root.append(close, el("h1", "d-title", a.title), el("div", "d-sub", [a.company, "Başvuru: " + fmtDate(a.applied_at)].filter(Boolean).join(" · ")), stepper(a));
  if (a.silent) root.append(el("div", "tag warn", "Sessiz – muhtemelen olumsuz"));
  if (a.pending_suggestion) root.append(suggestionBox(a.pending_suggestion, refresh));

  const acts = el("div", "d-actions");
  const link = safeUrl(a.url);
  if (link) { const l = el("a", "btn primary", "İlana git ↗"); l.href = link; l.target = "_blank"; l.rel = "noopener noreferrer"; acts.append(l); }
  if (a.has_cv) for (const f of ["pdf", "docx"]) { const l = el("a", "btn", `CV (${f.toUpperCase()})`); l.href = `/api/cv/download?id=${encodeURIComponent(a.job_id)}&fmt=${f}`; acts.append(l); }
  acts.append(button("Sil", async () => {
    if (!confirm("Bu başvuru ve zaman çizelgesi silinsin mi? Bu işlem geri alınamaz.")) return;
    await api("/api/app?id=" + id, { method: "DELETE" });
    appState.selected = null; clearAppDetail(); loadApps(); loadUnmatched(); pollStatus();
  }));
  root.append(acts);

  const st = el("div", "card-block"); st.append(el("h2", null, "Aşamayı elle değiştir"));
  const row = el("div", "cv-controls");
  const sel = el("select"); for (const [v, l] of [...STAGES, ...CLOSED_STAGES]) sel.append(new Option(l, v)); sel.value = a.stage;
  const rl = el("label", null, "Tur "); const round = el("input"); round.type = "number"; round.min = 1; round.max = 9; round.value = a.interview_round || 1; rl.append(round);
  const sync = () => rl.classList.toggle("hidden", sel.value !== "interview"); sel.addEventListener("change", sync); sync();
  row.append(sel, rl, button("Kaydet", async () => { await post("/api/app/stage", { id, stage: sel.value, round: sel.value === "interview" ? +round.value || 1 : null }); refresh(); }));
  st.append(row); root.append(st);

  const eb = el("details", "card-block"); eb.append(el("summary", null, "Bilgileri düzelt"));
  const inp = (ph, v) => { const i = el("input"); i.type = "text"; i.placeholder = ph; i.setAttribute("aria-label", ph); i.value = v || ""; return i; };
  const eC = inp("Şirket", a.company), eT = inp("Pozisyon", a.title), eU = inp("İlan linki", a.url);
  const er = el("div", "cv-controls");
  er.append(eC, eT, eU, button("Kaydet", async () => { await api("/api/app", { method: "PUT", body: JSON.stringify({ id, company: eC.value, title: eT.value, url: eU.value }) }); refresh(); loadUnmatched(); }));
  eb.append(er); root.append(eb);

  const nb = el("div", "card-block"); nb.append(el("h2", null, "Notlarım"));
  const notes = el("textarea", "app-notes"); notes.value = a.notes || ""; notes.placeholder = "Mülakat tarihi, konuştuğun kişi, hatırlatmalar…";
  const saved = el("span", "saved-note hidden", "Kaydedildi ✓");
  notes.addEventListener("change", async () => {
    try { await post("/api/app/notes", { id, notes: notes.value }); saved.textContent = "Kaydedildi ✓"; } catch (e) { saved.textContent = "Kaydedilemedi: " + e.message; }
    saved.classList.remove("hidden");
  });
  nb.append(notes, saved); root.append(nb);

  const tl = el("div", "card-block"); tl.append(el("h2", null, "Zaman çizelgesi"));
  const ol = el("ol", "timeline");
  for (const ev of a.events) {
    const li = el("li", ev.stage ? "" : "note");
    const label = ev.stage ? [...STAGES, ...CLOSED_STAGES].find(([s]) => s === ev.stage)[1] + (ev.stage === "interview" ? ` (${ev.round || 1}. tur)` : "") : "Bilgi maili";
    const h = el("div"); h.append(el("b", null, label), el("span", "t-date", `${fmtDate(ev.at)} · ${ev.source === "manual" ? "elle" : "mail"}`)); li.append(h);
    if (ev.summary_tr) li.append(el("div", null, ev.summary_tr));
    if (ev.mail_msgid) { const m = el("div", "s-from", [ev.mail_from, ev.mail_subject].filter(Boolean).join(" · ") + " "); m.append(gmailLink(ev.mail_msgid)); li.append(m); }
    ol.append(li);
  }
  tl.append(ol); root.append(tl);
  pane.className = "detail-pane"; pane.replaceChildren(root); pane.scrollTop = 0;
}

async function loadUnmatched() {
  const box = $("#unmatched");
  let items = [];
  try { items = (await api("/api/apps/unmatched")).items; } catch { }
  box.classList.toggle("hidden", !items.length);
  $("summary", box).textContent = `Eşleşmeyen mailler (${items.length})`;
  const ul = $("ul", box); ul.replaceChildren();
  for (const m of items) {
    const li = el("li");
    li.append(el("b", null, [m.company, m.title].filter(Boolean).join(" – ") || m.mail_subject), el("div", null, [stageText(m), m.summary_tr].filter(Boolean).join(": ")),
      el("div", "s-from", [m.mail_from, m.mail_subject, fmtDate(m.received_at)].filter(Boolean).join(" · ")));
    const bar = el("div", "s-bar");
    bar.append(button("Başvuru olarak ekle", async () => { const r = await post("/api/apps/unmatched/add", { msgid: m.msgid }); appState.selected = r.id; showApp(r.id); loadApps(); loadUnmatched(); }),
      button("Yok say", async () => { await post("/api/apps/unmatched/dismiss", { msgid: m.msgid }); loadUnmatched(); }), gmailLink(m.msgid));
    li.append(bar); ul.append(li);
  }
}

// ------------------------------------------------------------------ status from the shared poll
function renderMailBar() {
  const m = appState.mail; if (!m) return;
  const err = $("#mail-error"); err.classList.toggle("hidden", !m.error); err.textContent = m.error || "";
  $("#mail-check").disabled = m.running || m.queued;
  $("#mail-last").textContent = m.running ? "mailler okunuyor…" : m.queued ? "bekliyor…" : m.last_check ? "son: " + new Date(m.last_check).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" }) : m.enabled ? "henüz kontrol edilmedi" : "Gmail bağlı değil (Ayarlar)";
}
function onStatus(s) {
  const finished = appState.mail && appState.mail.last_check !== s.mail.last_check;
  const changed = appState.unread !== null && appState.unread !== s.apps_unread;
  appState.mail = s.mail; appState.unread = s.apps_unread;
  const c = $("#c-apps"); c.textContent = s.mail.error ? "!" : s.apps_unread ? String(s.apps_unread) : ""; c.classList.toggle("alert", !!(s.mail.error || s.apps_unread));
  if (state.view !== "apps") return;
  renderMailBar();
  if (finished || changed) { loadApps(); loadUnmatched(); }
}

$("#a-status").addEventListener("change", (e) => { appState.status = e.target.value; appState.page = 1; loadApps(); });
let aTimer;
$("#a-q").addEventListener("input", (e) => { clearTimeout(aTimer); aTimer = setTimeout(() => { appState.q = e.target.value; appState.page = 1; loadApps(); }, 300); });
$("#mail-check").addEventListener("click", async () => { try { await post("/api/mail/check", {}); } catch (e) { alert(e.message); } pollStatus(); });
$("#a-add").addEventListener("click", () => $("#add-form").classList.toggle("hidden"));
$("#add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, v = Object.fromEntries(new FormData(f));
  try {
    const r = await post("/api/app", { ...v, applied_at: v.applied_at || null });
    f.reset(); f.classList.add("hidden");
    appState.selected = r.id; showApp(r.id); loadApps(); loadUnmatched();
  } catch (err) { alert(err.message); }
});

// ------------------------------------------------------------------ settings section (outside the main form: saved on its own)
async function mailSettings(root, before) {
  const m = await api("/api/mail");
  const fs = el("fieldset"); fs.append(el("legend", null, "Gmail bağlantısı")); root.insertBefore(fs, before);
  const row = (label, input) => { const r = el("label", "row"); r.append(el("span", null, label), input); fs.append(r); return input; };
  const mk = (type, value) => { const i = el("input"); i.type = type; i.value = value; return i; };
  fs.append(el("p", null, "Uygulama maillerini yalnızca okur; hiçbir şeyi silmez, göndermez ya da okundu yapmaz. Mailleri bilgisayarındaki Qwen değerlendirir, dışarı gönderilmez."));
  const guide = el("details"); guide.open = !m.has_password; guide.append(el("summary", null, "Uygulama şifresi nasıl alınır?"));
  const ol = el("ol");
  ol.append(el("li", null, "Google hesabında iki adımlı doğrulama açık olmalı."));
  const li = el("li", null, "Şu sayfayı aç: "); const a = el("a", null, "myaccount.google.com/apppasswords"); a.href = "https://myaccount.google.com/apppasswords"; a.target = "_blank"; a.rel = "noopener noreferrer"; li.append(a); ol.append(li);
  ol.append(el("li", null, "Ad olarak “İlan Radar” yaz ve oluştur. Google 16 harfli bir şifre gösterir."), el("li", null, "Şifreyi aşağıya yapıştırıp “Bağla”ya bas. İstediğin zaman aynı sayfadan iptal edebilirsin."));
  guide.append(ol); fs.append(guide);
  const mail = row("Gmail adresi", mk("text", m.email)); mail.autocomplete = "off";
  const pw = row("Uygulama şifresi", mk("password", "")); pw.autocomplete = "new-password"; pw.placeholder = m.has_password ? "kayıtlı (değiştirmek için yenisini yaz)" : "16 harfli şifre";
  const msg = el("span", "mail-msg");
  const test = async () => { msg.textContent = "Bağlanılıyor…"; const r = await post("/api/mail/test", {}); msg.textContent = r.ok ? "Bağlantı çalışıyor ✓" : r.error; msg.className = "mail-msg " + (r.ok ? "ok" : "err"); };
  const bar = el("div", "s-bar");
  bar.append(button(m.has_password ? "Güncelle" : "Bağla", async () => { await api("/api/mail/secret", { method: "PUT", body: JSON.stringify({ email: mail.value, app_password: pw.value }) }); await renderSettings(); }, "btn primary"));
  if (m.has_password) bar.append(button("Bağlantıyı test et", test), button("Bağlantıyı kaldır", async () => { if (confirm("Kayıtlı Gmail şifresi silinsin mi?")) { await api("/api/mail/secret", { method: "DELETE" }); await renderSettings(); } }));
  bar.append(msg); fs.append(bar);
}
