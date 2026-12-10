/* Pushkara Mitra - voice assistant (Hindi, Telugu, English).
   Uses the browser's built-in speech tools (no API keys):
     - speechSynthesis      -> the assistant talks (works offline if the phone has that language's voice)
     - SpeechRecognition    -> the person talks (Chrome / Edge; needs internet + HTTPS or localhost)
   Everything here is optional: the website works fully without voice. */
(function () {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const TTS = "speechSynthesis" in window;
  let voices = [], rec = null, token = 0, busy = false, helloDone = false, warned = {};
  const panel = $("#voicePanel"), fab = $("#voiceFab"), log = $("#vLog"), hints = $("#vHints"), micBtn = $("#vMic");

  /* ---------- text to speech ---------- */
  if (TTS) { const load = () => { voices = speechSynthesis.getVoices(); }; load(); speechSynthesis.addEventListener("voiceschanged", load); }
  function pickVoice(lang) {
    const base = lang.split("-")[0];
    return voices.find(v => v.lang.replace("_", "-").toLowerCase() === lang.toLowerCase()) || voices.find(v => v.lang.toLowerCase().startsWith(base)) || null;
  }
  function clean(s) { return String(s).replace(/<[^>]+>/g, " ").replace(/[^\p{L}\p{N}\p{M}\s.,।?!:;'’\-\/()]/gu, " ").replace(/\s+/g, " ").trim(); }
  function speak(text, lang) {
    lang = lang || LANGS[LANG].speech;
    return new Promise(done => {
      if (!TTS) { done(); return; }
      let finished = false, timer = null;
      const fin = () => { if (!finished) { finished = true; clearTimeout(timer); done(); } };
      try {
        speechSynthesis.cancel();
        const msg = clean(text);
        const u = new SpeechSynthesisUtterance(msg); u.lang = lang; u.rate = 0.92;
        const v = pickVoice(lang); if (v) u.voice = v;
        else if (voices.length && !warned[lang]) { warned[lang] = 1; bubble("bot", t("vNoTTS")); }
        u.onend = u.onerror = fin;
        timer = setTimeout(fin, 3000 + msg.length * 110); // some browsers never fire onend; never let the conversation hang
        speechSynthesis.speak(u);
      } catch (e) { fin(); }
    });
  }
  function stopSpeaking() { if (TTS) speechSynthesis.cancel(); }

  /* ---------- panel / chat bubbles ---------- */
  function bubble(who, text) { const d = document.createElement("div"); d.className = "vb " + who; d.textContent = text; log.appendChild(d); log.scrollTop = log.scrollHeight; return d; }
  async function say(text) { bubble("bot", text); await speak(text); }
  function showHints() {
    hints.innerHTML = `<small>${esc(t("vSay"))}</small>` + ["vEx1", "vEx2", "vEx3", "vEx4"].map(k => `<span>${esc(t(k))}</span>`).join("");
  }
  async function openPanel() {
    panel.hidden = false; fab.setAttribute("aria-expanded", "true"); showHints();
    if (!helloDone) { helloDone = true; await say(t("vHello")); }
  }
  function closePanel() { token++; abortListen(); stopSpeaking(); panel.hidden = true; fab.setAttribute("aria-expanded", "false"); busy = false; micBtn.classList.remove("on"); }
  fab.onclick = () => panel.hidden ? openPanel() : closePanel();
  $("#vClose").onclick = closePanel;

  /* ---------- speech to text ---------- */
  function abortListen() { if (rec) { try { rec.abort(); } catch (e) { } rec = null; } }
  // Resolves with the heard text, or "" if nothing was heard / cancelled. Throws only for permission or support problems.
  function listen(opts) {
    opts = opts || {};
    return new Promise((ok, no) => {
      if (!SR) { no(new Error("nosupport")); return; }
      stopSpeaking(); abortListen();
      const r = new SR(); rec = r; r.lang = opts.lang || LANGS[LANG].speech; r.interimResults = true; r.maxAlternatives = 1; r.continuous = false;
      let finalText = "", live = null;
      micBtn.classList.add("on"); const lbl = bubble("me live", t("vListening")); live = lbl;
      r.onresult = e => { let txt = ""; for (let i = 0; i < e.results.length; i++) txt += e.results[i][0].transcript; finalText = txt; live.textContent = txt; };
      r.onerror = e => { micBtn.classList.remove("on"); live.remove(); rec = null; if (e.error === "not-allowed" || e.error === "service-not-allowed") no(new Error("denied")); else ok(""); };
      r.onend = () => { micBtn.classList.remove("on"); if (rec === r) rec = null; live.remove(); ok(finalText.trim()); };
      try { r.start(); } catch (e) { micBtn.classList.remove("on"); live.remove(); ok(""); }
    });
  }
  function listenErr(e) {
    const m = e && e.message === "denied" ? t("vMicDenied") : e && e.message === "nosupport" ? t("vNoSTT") : t("vNoSpeech");
    bubble("bot", m); speak(m);
  }

  /* ---------- understanding what was said ---------- */
  const norm = s => String(s || "").normalize("NFC").toLowerCase().replace(/[\u200c\u200d]/g, "").replace(/[.,!?।]/g, " ").replace(/\s+/g, " ").trim(); // NFC: Hindi letters like ड़ can arrive in two Unicode forms
  function has(text, words) { return (words || []).some(w => text.includes(norm(w))); }
  function kwSets(group) { return [(TXT[LANG].kw || {})[group] || [], (TXT.en.kw || {})[group] || []]; }
  function matchIntent(text) {
    const x = norm(text);
    for (const g of ["go_vol", "go_map", "go_track", "guide", "go_report", "go_home", "read"]) if (kwSets(g).some(ws => has(x, ws))) return g;
    return "";
  }
  function matchCategory(text) {
    const x = norm(text); let best = "", bestN = 0;
    const cats = Object.keys(TXT.en.cat);
    for (const c of cats) {
      let n = 0;
      [(TXT[LANG].cat || {})[c] || [], TXT.en.cat[c]].forEach(ws => ws.forEach(w => { if (x.includes(norm(w))) n++; }));
      if (c === "Other public issue") n = n * 0.5;
      if (n > bestN) { bestN = n; best = c; }
    }
    return best;
  }
  const yes = x => { x = norm(x); return TXT[LANG].vYes.concat(TXT.en.vYes).some(w => x.includes(norm(w))); };
  const no = x => { x = norm(x); return TXT[LANG].vNo.concat(TXT.en.vNo).some(w => x.includes(norm(w))); };
  function normId(s) { let x = String(s).toUpperCase().replace(/[^A-Z0-9]/g, ""); const pre = x.startsWith("CW") ? "CW" : "PM"; if (x.startsWith("CW") || x.startsWith("PM")) x = x.slice(2); return pre + "-" + x; }
  function spellId(id) { return String(id).split("").map(c => c === "-" ? "," : c).join(" "); }

  /* ---------- actions ---------- */
  const goPage = p => { nav(p); window.currentPage = p; };
  async function ask(question) {          // speak a question, then listen; returns the answer text ("" if none)
    await say(question);
    const my = token;
    try { const a = await listen(); if (my !== token) return ""; if (a) bubble("me", a); return a; } catch (e) { listenErr(e); return ""; }
  }
  function setVal(sel, v) { const el = $(sel); el.value = v; el.dispatchEvent(new Event("input", { bubbles: true })); }

  async function guideForm() {
    const my = ++token; busy = true;
    goPage("report"); $("#form").reset(); try { resetGps(); } catch (e) { }
    await say(t("vGuideStart"));
    // 1. category
    let cat = "";
    for (let tries = 0; tries < 3 && !cat && my === token; tries++) {
      const a = await ask(tries ? t("vQCatBad") : t("vQCat")); if (my !== token) return;
      cat = matchCategory(a);
    }
    if (!cat) { busy = false; return; }
    setVal("#form [name=category]", cat); bubble("bot", "✔ " + tm("catMap", cat));
    // 2. description
    let d = ""; for (let i = 0; i < 2 && !d && my === token; i++) d = await ask(t("vQDesc")); if (my !== token) return;
    if (!d) { busy = false; return; }
    setVal("#form [name=description]", d);
    // 3. place (optional)
    const loc = await ask(t("vQLoc")); if (my !== token) return; if (loc) setVal("#form [name=location]", loc);
    // 4. GPS
    const g = await ask(t("vQGps")); if (my !== token) return;
    if (yes(g)) $("#gps").click();
    // 5. confirm and send
    await new Promise(r => setTimeout(r, g && yes(g) ? 2500 : 200));
    const c = await ask(t("vQConfirm")); if (my !== token) return;
    if (yes(c) && !no(c)) {
      if (!$("#form").checkValidity()) { $("#form").reportValidity(); busy = false; return; }
      const outcome = new Promise(r => { const f = ev => { window.removeEventListener("pm:sent", f); window.removeEventListener("pm:queued", f); r(ev); }; window.addEventListener("pm:sent", f); window.addEventListener("pm:queued", f); setTimeout(() => r(null), 20000); });
      $("#form").requestSubmit();
      const ev = await outcome; if (my !== token) return;
      if (ev && ev.type === "pm:sent") await say(`${t("vSent")} ${t("vYourNo")} ${spellId(ev.detail.id)}.`);
      else if (ev) await say(t("savedOff"));
    } else await say(t("vNotSent"));
    busy = false;
  }

  async function trackByVoice() {
    const my = ++token; goPage("track"); await say(t("vOpenTrack"));
    const a = await ask(t("vTrackAsk")); if (my !== token || !a) return;
    const id = normId(a); setVal("#trackid", id); window.lastTracked = null;
    $("#trackform").requestSubmit();
    await new Promise(r => setTimeout(r, 1800)); if (my !== token) return;
    const x = window.lastTracked;
    if (x && x.id === id) await say(t("vStatusSay", spellId(x.id), tm("status", x.status), tm("deptMap", x.department)));
    else await say($("#trackresult").textContent);
  }

  function pageText() {
    const el = document.querySelector(".page.active"); if (!el) return "";
    const parts = [...el.querySelectorAll(".title h1,.title p,.hero h1,.hero p,.heading h2,.categories b,.categories small,.help li,.help h2,.box h2,.volbanner p")].map(e => e.textContent);
    return parts.join(". ");
  }
  async function readPage() { const txt = pageText(); if (!txt) return; bubble("bot", t("vPageRead")); await speak(txt); }

  async function handle(text) {
    const g = matchIntent(text);
    if (g === "go_report") { goPage("report"); return say(t("vOpenReport")); }
    if (g === "go_track") return trackByVoice();
    if (g === "go_map") { goPage("map"); return say(t("vOpenMap")); }
    if (g === "go_home") { goPage("home"); return say(t("vOpenHome")); }
    if (g === "go_vol") { goPage("volunteer"); return say(t("vOpenVol")); }
    if (g === "guide") return guideForm();
    if (g === "read") return readPage();
    return say(t("vNotUnderstood"));
  }

  micBtn.onclick = async () => {
    if (micBtn.classList.contains("on")) { abortListen(); return; }
    token++; busy = false; const my = token;
    try { const a = await listen(); if (my !== token) return; if (!a) { bubble("bot", t("vNoSpeech")); return; } bubble("me", a); await handle(a); } catch (e) { listenErr(e); }
  };
  $("#vGuide").onclick = () => guideForm();
  $("#vRead").onclick = () => { if (TTS && speechSynthesis.speaking) { stopSpeaking(); return; } readPage(); };

  /* ---------- dictation buttons beside text boxes ---------- */
  document.querySelectorAll(".dict").forEach(b => b.onclick = async () => {
    if (b.classList.contains("on")) { abortListen(); b.classList.remove("on"); return; }
    const target = document.getElementById(b.dataset.dict) || document.querySelector(`[name=${b.dataset.dict}]`);
    b.classList.add("on");
    try {
      const a = await listen({ quiet: true }); // the chat bubble inside the hidden panel is harmless
      if (a) { target.value = target.tagName === "TEXTAREA" && target.value ? target.value + " " + a : a; target.dispatchEvent(new Event("input", { bubbles: true })); }
      else alert(t("vNoSpeech"));
    } catch (e) { alert(e.message === "denied" ? t("vMicDenied") : t("vNoSTT")); }
    b.classList.remove("on");
  });

  /* ---------- speaker buttons on page headings and the language screen ---------- */
  function addSpeakers() {
    document.querySelectorAll(".page > .title:not([data-sp]), .hero > div:first-child:not([data-sp])").forEach(h => {
      h.dataset.sp = 1; const b = document.createElement("button"); b.type = "button"; b.className = "speaker"; b.textContent = "🔊"; b.setAttribute("aria-label", "Listen");
      b.onclick = () => { if (TTS && speechSynthesis.speaking) { stopSpeaking(); return; } speak([...h.querySelectorAll("h1,p")].map(e => e.textContent).join(". ") + " " + (h.closest("#report") ? "" : "")); };
      (h.querySelector("h1") || h).appendChild(b);
    });
  }
  addSpeakers();
  document.querySelectorAll("[data-say]").forEach(i => i.addEventListener("click", ev => { ev.stopPropagation(); const l = i.dataset.say; speak(TXT[l].chooseLang, LANGS[l].speech); }));

  /* ---------- language changes ---------- */
  window.addEventListener("pm:lang", () => { token++; abortListen(); stopSpeaking(); log.innerHTML = ""; helloDone = false; warned = {}; showHints(); if (!panel.hidden) { helloDone = true; say(t("vHello")); } });
  window.addEventListener("pm:langchosen", () => { openPanel(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !panel.hidden) closePanel(); });
  if (!SR) fab.classList.add("nostt");
})();
