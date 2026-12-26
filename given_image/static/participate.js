// Taking part (templates/participate.html, static/slide.css).
//
// The server holds everything that matters: the image given to this person (a lease), and the
// images made for it (drafts, newest first in /api/given), and whether one is being made now
// (making). The page keeps only what must survive a reload and is not on the server yet: the words
// being written, and the "done" hand-over for a while after passing on.
//
// You write once. After the first image the words are locked, here and on the server
// (server.py /api/generate uses the words of the first image), and "try again" makes another
// image from the same words. Every image made stays a thumbnail; the one chosen is
// the one passed on. The machine's score is not shown here: the choice is made by looking.

const $ = (id) => document.getElementById(id);
const app = $("app"), given = $("given"), made = $("made"), prompt = $("prompt"), read = $("read");
const bar = $("bar");
const REDUCE = matchMedia("(prefers-reduced-motion: reduce)").matches;

let data = null;        // the last /api/given payload
let chosen = null;      // id of the draft shown and to be passed on
let beat = "looking";
let busy = false;       // a request is out
let queued = false;     // too many images are being made: this one waits its turn (429, limit "busy")
let givenUrl = null;

const ICON = {
  make: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12h15M13 6l6 6-6 6"/></svg>',
  again: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12a7 7 0 1 1-2.05-4.95"/><path d="M19 4v4h-4"/></svg>',
  pass: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12h13M11 6l6 6-6 6"/><path d="M21 4v16"/></svg>',
  another: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="4" width="16" height="16"/><path d="M12 8v8M8 12h8"/></svg>',
};
const DAY_DONE = "Today's images have all been made. Come back tomorrow.";   // same words as server.py's 429

// ------------------------------------------------------------------ what survives a reload
const WORDS_KEY = () => (givenUrl ? `es_words_${givenUrl}` : null);
const DONE_KEY = "es_done";            // {given, words, made, at}
const DONE_KEEP_MS = 15 * 60 * 1000;
const store = {
  get(k) { try { return JSON.parse(sessionStorage.getItem(k)); } catch { return null; } },
  set(k, v) { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
  del(k) { try { sessionStorage.removeItem(k); } catch { /* private mode */ } },
};

const WAIT_MS = 3 * 60 * 1000;   // the longest wait for a turn, or for an image after a reload

// ------------------------------------------------------------------ small things
function announce(msg) { const a = $("announce"); a.textContent = ""; setTimeout(() => { a.textContent = msg; }, 50); }
function setStatus(msg, error = false) { const s = $("status"); s.textContent = msg || ""; s.classList.toggle("error", !!error && !!msg); }
const drafts = () => (data && data.drafts ? data.drafts.slice().reverse() : []);   // oldest first
const draft = (id) => drafts().find((d) => d.id === id);
const lockedWords = () => { const d = drafts(); return d.length ? d[0].prompt || "" : null; };
function aspectForGiven() {
  const ratios = (data && data.aspect_ratios) || ["1:1"];
  if (!given.naturalWidth) return ratios.includes("4:3") ? "4:3" : ratios[0];
  const r = given.naturalWidth / given.naturalHeight;
  return ratios.reduce((best, a) => {
    const [w, h] = a.split(":").map(Number), [bw, bh] = best.split(":").map(Number);
    return Math.abs(Math.log(w / h / r)) < Math.abs(Math.log(bw / bh / r)) ? a : best;
  });
}

// ------------------------------------------------------------------ the beat
function setBeat(b) {
  beat = b;
  for (const c of ["looking", "telling", "making", "seeing", "passing", "done"]) app.classList.toggle(c, c === b);
  const writing = b === "looking" || b === "telling";
  prompt.hidden = !writing;
  prompt.readOnly = !writing;
  read.style.display = writing ? "none" : "block";
  $("ph").hidden = b !== "looking";
  const locked = b === "seeing" || b === "passing" || b === "done";   // an image exists: the words are set
  app.classList.toggle("locked", locked);
  $("lock").hidden = !locked || b === "done";   // in done the bar says it
  drawBar();
  followLine();
}

// ------------------------------------------------------------------ the red line
// One segment from the top edge. It ends at the given print while you look and write, at the
// print of your image while it is made and shown, and past the bottom edge once it has gone on.
const chute = $("chute");
function drawLine() {
  const pic = $("pic").getBoundingClientRect(), g = $("gs").querySelector(".fit").getBoundingClientRect();
  const m = $("ms").querySelector(".fit").getBoundingClientRect();
  const end = beat === "done" ? pic.height
    : (beat === "making" || beat === "seeing" || beat === "passing") && m.height ? m.top - pic.top
    : g.top - pic.top;
  chute.style.setProperty("--cx", `${Math.round(g.left - pic.left + 64)}px`);
  chute.style.setProperty("--cy", `${Math.max(0, Math.round(end))}px`);
}
let lineUntil = 0;
function followLine() {          // the prints move for up to 1.2s: keep the line on them
  const first = !lineUntil || performance.now() > lineUntil;
  lineUntil = performance.now() + 1400;
  if (!first) return;
  const step = () => { drawLine(); if (performance.now() < lineUntil) requestAnimationFrame(step); else lineUntil = 0; };
  requestAnimationFrame(step);
}
addEventListener("resize", followLine);
$("pic").addEventListener("transitionend", followLine);

// ------------------------------------------------------------------ consent
// The server asks for it in /api/given (consent: {version, agreed}) before the first image is made;
// no consent field means the server does not ask, and the row stays hidden.
const agreed = () => !(data && data.consent && !data.consent.agreed);
function drawConsent() {
  const box = $("consent"), ask = !agreed() && ["telling", "seeing"].includes(beat);   // not before there are words
  box.hidden = !ask;
  if (ask) $("agree").checked = false;
}
$("agree").addEventListener("change", async (e) => {
  if (!e.target.checked || !data || !data.consent) return;
  e.target.disabled = true;
  try {
    await api("/api/consent", { json: { version: data.consent.version } });
    data.consent.agreed = true;
    setStatus("");
    drawBar(); drawConsent();
    announce("Thank you. You can make the image now.");
    if (beat === "telling") prompt.focus({ preventScroll: true });
  } catch (err) {
    e.target.checked = false;
    setStatus(err.message, true);
  } finally { e.target.disabled = false; }
});

function drawBar() {
  const left = data ? data.drafts_left : 0;
  const ok = agreed();
  const say = (t) => `<p class="say">${t}</p>`;
  const html = {
    looking: say("You write once. You will not see what happens next until the chain has closed."),
    telling: say(ok ? "Only your words reach the machine." : "Nothing is sent until you agree.") +
      `<button class="go" id="btn-make" type="button" aria-label="Make an image" title="Make an image (Enter)" aria-keyshortcuts="Enter" ${ok ? "" : "disabled"}>${ICON.make}</button>`,
    making: say(queued ? "Many images are being made right now. Yours is waiting its turn."
      : "An image is being made from your words alone. It can take up to a minute."),
    seeing: say(drafts().length > 1 ? "Choose the image to pass on."
      : left && !dayDone() ? "Pass it on, or make another from the same words." : "Pass it on.") +
      `<button class="alt" id="btn-again" type="button" aria-label="Try again: another image from the same words, ${left} left" title="Try again: same words, another image" ${left && !dayDone() && ok ? "" : "disabled"}>${ICON.again}<span class="n" aria-hidden="true">${left}</span></button>` +
      `<button class="go" id="btn-pass" type="button" aria-label="Pass it on" title="Pass it on">${ICON.pass}</button>`,
    passing: say("Passing it on."),
    done: say("Your image has gone on. Someone you will not meet will be given it, not your words.") +
      `<button class="go" id="btn-another" type="button" aria-label="Describe another image" title="Describe another image">${ICON.another}</button>`,
  }[beat] || "";
  bar.innerHTML = html;
  drawConsent();
  const on = (id, f) => { const b = $(id); if (b) b.onclick = f; };
  on("btn-make", make); on("btn-again", tryAgain); on("btn-pass", passOn); on("btn-another", another);
}

// ------------------------------------------------------------------ the prints
function fitTo(slot, img) {               // size a print to its image (aspect ratio), so nothing is cropped
  if (img.naturalWidth) $(slot).style.setProperty("--ar", (img.naturalWidth / img.naturalHeight).toFixed(4));
  followLine();
}


// ------------------------------------------------------------------ the words being read while the image is made
let tokens = [], ri = 0, nextAt = 0, raf = 0;
function buildRead(text) {
  read.textContent = ""; tokens = [];
  for (const p of text.split(/(\s+)/)) {
    if (!p) continue;
    if (/^\s+$/.test(p)) { read.append(p); continue; }
    const s = document.createElement("span"); s.textContent = p; read.append(s); tokens.push(s);
  }
}
function reading(now) {
  if (beat !== "making") return;
  if (REDUCE) { tokens.forEach((t) => t.classList.add("r")); return; }
  if (now >= nextAt) {
    if (ri >= tokens.length) { tokens.forEach((t) => t.classList.remove("r")); ri = 0; nextAt = now + 1600; }
    else { tokens[ri].classList.add("r"); nextAt = now + 240 + tokens[ri].textContent.length * 40; ri++; }
  }
  raf = requestAnimationFrame(reading);
}
function startReading(text) {
  buildRead(text); ri = 0; nextAt = 0;
  cancelAnimationFrame(raf); raf = requestAnimationFrame(reading);
}

// ------------------------------------------------------------------ the made print, the tries
// The given image comes down the line from above the page.
function arrive() {
  const f = $("gs").querySelector(".fit"), top = $("pic").getBoundingClientRect().top;
  f.classList.remove("arrive");
  f.style.setProperty("--from", `${Math.round(top - f.getBoundingClientRect().bottom)}px`);
  if (!REDUCE) f.classList.add("arrive");
  followLine();
}
// A new image is alone on the page at first: 1.2 s to come down, then a while with nothing else.
const ALONE_MS = 3600;
let aloneTimer = 0;
function endAlone() {
  clearTimeout(aloneTimer);
  if (!app.classList.contains("alone")) return;
  app.classList.remove("alone");
  // on a phone, or in a tall window, writing starts with a tap: focus takes the sentence away there (slide.css)
  if (beat === "looking" && !matchMedia("(pointer: coarse), (max-aspect-ratio: 9/10)").matches) prompt.focus({ preventScroll: true });
}
// The chosen image goes down the line and out at the bottom.
function slideOut() {
  const f = $("ms").querySelector(".fit");
  f.style.setProperty("--out", `${Math.round($("pic").getBoundingClientRect().bottom - f.getBoundingClientRect().top + 30)}px`);   // 30: its label
  f.classList.add("go");
  followLine();
  return new Promise((res) => setTimeout(() => { made.className = ""; setBeat("done"); f.classList.remove("go"); res(); }, REDUCE ? 0 : 1200));
}
function leave() {  // the shown image fades out, making way for another try
  return new Promise((res) => {
    if (!made.classList.contains("in") && !made.classList.contains("rest")) { res(); return; }
    made.className = "rest"; void made.offsetWidth; made.className = "out";
    setTimeout(res, REDUCE ? 0 : 420);
  });
}
function landing(animate) {
  made.className = "";
  if (!animate || REDUCE) { made.className = "rest"; return; }
  void made.offsetWidth; made.className = "in";
}
function showDraft(id, { animate = false, fresh = false } = {}) {
  const d = draft(id);
  if (!d) return;
  chosen = id;
  const go = () => { landing(animate); drawTries(fresh); };
  if (made.getAttribute("src") === d.url && made.complete) go();
  else { made.onload = () => { made.onload = null; fitTo("ms", made); go(); }; made.src = d.url; }
}
function drawTries(fresh) {
  const t = $("tries"), all = drafts();
  t.textContent = "";
  if (all.length < 2) return;
  all.forEach((d, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.dataset.id = d.id;
    b.setAttribute("aria-pressed", String(d.id === chosen));
    b.setAttribute("aria-label", `Image ${i + 1} of ${all.length}${d.id === chosen ? ", chosen" : ""}`);
    if (fresh && i === all.length - 1) b.classList.add("new");
    const img = document.createElement("img"); img.src = d.url; img.alt = "";
    b.append(img);
    b.onclick = () => { if (busy || d.id === chosen) return; showDraft(d.id, { animate: true }); keepShown(); };
    t.append(b);
  });
}
function keepShown() { if (givenUrl && chosen) store.set(`es_shown_${givenUrl}`, chosen); }

// ------------------------------------------------------------------ render a /api/given payload
const dayDone = () => !!data && data.day_left === 0;
let waitTimer = 0;
function showNone(day, back) {   // no image to give: none waiting (look again every minute), or the day is used up
  app.hidden = true; $("none").hidden = false;
  $("none").classList.toggle("return", !!back);
  $("none-return").hidden = !back;
  $("none-wait").hidden = day || !!back; $("none-day").hidden = !day || !!back;
  clearTimeout(waitTimer);
  if (back) {   // first what became of their words: a chain they wrote in has closed
    $("btn-chain").href = withToken(`/chains/${back.chain}/${back.step}`);
    const seen = () => api("/api/returned", { json: { chain: back.chain } });   // not said again; kept in a cookie, so wait for it
    $("btn-chain").onclick = async (e) => {
      if (e.ctrlKey || e.metaKey || e.shiftKey) { seen().catch(() => {}); return; }
      e.preventDefault();
      try { await seen(); } catch { /* it will be said again */ }
      location.href = $("btn-chain").href;
    };
    $("btn-onward").onclick = async () => { try { await seen(); await load(); } catch { /* the page stays as it is */ } };
    return;
  }
  if (!day) waitTimer = setTimeout(() => load(), 60_000);
}

function render(next, { arrived = false } = {}) {
  data = next;
  if (data && !data.given && (data.returned || []).length) { showNone(false, data.returned[0]); return; }
  const fresh = !data || !data.given || !(data.drafts || []).length;
  // the day's images are used up and nothing is made or written yet: say so before anyone writes
  const dayScreen = dayDone() && fresh && !(data && data.making) && !prompt.value.trim() &&
    !(data && data.given && (store.get(`es_words_${data.given.url}`) || "").trim());
  if (!data || !data.given || dayScreen) { showNone(dayScreen || dayDone() || (data && data.paused === "day")); return; }
  clearTimeout(waitTimer);
  $("none").hidden = true; app.hidden = false;
  $("btn-skip").hidden = !data.can_skip;
  const days = data.given.waited_days || 0;   // said only from one day on
  $("waited").textContent = days ? `It has waited for ${days === 1 ? "a day" : `${days} days`}. ` : "";
  // used up while writing: say so where the words are (quiet, not an error); with images made, try again is off
  if (dayDone() && fresh) setStatus(DAY_DONE);
  else if ($("status").textContent === DAY_DONE) setStatus("");
  if (data.given.url !== givenUrl) {             // a new image is given (first load, skip, lease ran out)
    givenUrl = data.given.url;
    given.classList.remove("ready");
    // given now, not found again after a reload
    const comes = !(data.drafts || []).length && !data.making && !(store.get(WORDS_KEY()) || "").trim();
    clearTimeout(aloneTimer);
    app.classList.toggle("alone", comes);
    given.onload = () => { fitTo("gs", given); given.classList.add("ready"); if (comes) { arrive(); aloneTimer = setTimeout(endAlone, ALONE_MS); } };
    given.onerror = endAlone;
    given.src = givenUrl;
    made.className = ""; made.removeAttribute("src"); chosen = null;
    $("tries").textContent = "";   // the old image's tries are not this one's
    prompt.value = "";
  }
  const all = drafts();
  if (all.length) {
    const words = lockedWords();
    buildRead(words); tokens.forEach((t) => t.classList.add("r"));
    if (prompt.value !== words) prompt.value = words;
    if (data.making) { setBeat("making"); startReading(words); poll(); return; }
    const kept = store.get(`es_shown_${givenUrl}`);
    const id = arrived ? data.drafts[0].id : (draft(chosen) ? chosen : draft(kept) ? kept : data.drafts[0].id);
    setBeat("seeing");
    if (arrived || id !== chosen || !made.classList.contains("rest") && !made.classList.contains("in")) showDraft(id, { animate: arrived, fresh: arrived });
    else drawTries(false);
    keepShown();
    return;
  }
  if (data.making) {
    const w = (store.get(WORDS_KEY()) || "").trim();
    if (w) { prompt.value = w; setBeat("making"); startReading(w); poll(); return; }
  }
  if (!prompt.value) prompt.value = store.get(WORDS_KEY()) || "";
  if (beat !== "looking" && beat !== "telling") made.className = "";
  setBeat(prompt.value.trim() ? "telling" : "looking");
}

async function load(path = "/api/given", opts) {
  try { render(await api(path, opts)); }
  catch (e) { setStatus(e.message, true); }
}

// after a reload while an image was being made: ask until it is there
let pollTimer = 0;
function poll(until = Date.now() + WAIT_MS) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    if (beat !== "making" || busy) return;
    try {
      const next = await api("/api/given");
      const arrived = (next.drafts || []).length > drafts().length;
      if (arrived || !next.making || Date.now() > until) {
        const late = !arrived && next.making;
        render({ ...next, making: false }, { arrived });
        if (arrived) announce("The image made from your words is here.");
        else if (late) setStatus("This image is taking too long. Your words are kept here.");
        return;
      }
    } catch { /* keep asking */ }
    poll(until);
  }, 3000);
}

// ------------------------------------------------------------------ the acts
// After a failed make or pass: ask the server what this person holds now. If the image moved on
// (lease ran out, chain closed, step hidden), show what they hold instead of repeating the error.
async function recover(e, stay) {
  let next = null;
  try { next = await api("/api/given"); } catch { /* offline: keep the page as it is */ }
  if (next && (!next.given || next.given.url !== givenUrl)) {
    store.del(WORDS_KEY());
    render(next);
    setStatus("This image is no longer yours to pass on: it has gone to someone else or its chain was closed." +
      (next.given ? " Here is another one." : ""), true);
    return;
  }
  if (next) data = next;   // fresh count of images left (a failed one is given back)
  if (e.data && e.data.limit === "consent") {   // not agreed, or the wording has changed since
    if (data) data.consent = { ...(data.consent || {}), agreed: false };
    stay();
    setStatus("Please read this and agree before the image is made.");
    $("agree").focus();
    return;
  }
  stay();
  if (e.data && e.data.limit === "busy") { setStatus("It is still busy. Your words are kept here."); return; }
  setStatus(e.message, !(e.data && e.data.limit === "day"));   // the day's end is not an error
}

// Ask for one image. If too many are being made, ask again until it is this one's turn: the page stays
// as it is while an image is made, only the sentence says it waits. A turn is refused at once, so an
// answer that takes longer than a moment means the image is being made.
const setQueued = (q) => { if (q !== queued) { queued = q; if (beat === "making") drawBar(); } };
async function generate(body) {
  const until = Date.now() + WAIT_MS;
  for (;;) {
    const taken = setTimeout(() => setQueued(false), 1500);
    try { return await api("/api/generate", { json: body }); }
    catch (e) {
      if (!(e.data && e.data.limit === "busy") || Date.now() > until) throw e;
      clearTimeout(taken);
      setQueued(true);
      await new Promise((r) => setTimeout(r, (e.data.retry_after || 10) * 1000));
    } finally { clearTimeout(taken); }
  }
}

async function make() {
  const words = (lockedWords() ?? prompt.value).trim();
  if (!words || busy) return;
  if (!agreed()) { drawConsent(); $("agree").focus(); return; }
  busy = true; setStatus("");
  const n = drafts().length;
  store.set(WORDS_KEY(), words);
  if (n) await leave(); else made.className = "";
  prompt.blur();
  setBeat("making");
  startReading(words);
  announce("Your words are being read. An image is being made from them alone. It can take up to a minute.");
  try {
    const aspect = aspectForGiven(), [aw, ah] = aspect.split(":").map(Number);
    if (aw && ah) $("ms").style.setProperty("--ar", (aw / ah).toFixed(4));
    const next = await generate({ prompt: words, aspect_ratio: aspect });
    busy = queued = false;
    render(next, { arrived: true });
    announce("The image made from your words is here. Try again, or pass it on.");
    setTimeout(() => { const p = $("btn-pass"); if (p) p.focus({ preventScroll: true }); }, 60);
  } catch (e) {
    busy = queued = false;
    cancelAnimationFrame(raf);
    await recover(e, () => { if (n) { setBeat("seeing"); showDraft(chosen, { animate: false }); } else setBeat("telling"); });
  }
}
function tryAgain() { make(); }

async function passOn() {
  if (busy || !chosen) return;
  busy = true; setStatus("");
  const d = draft(chosen);
  setBeat("passing");
  try {
    await api("/api/submit", { json: { draft_id: chosen } });   // it goes only once it has been taken
    store.set(DONE_KEY, { given: givenUrl, words: lockedWords(), at: Date.now() });
    store.del(WORDS_KEY()); store.del(`es_shown_${givenUrl}`);
    await slideOut();
    busy = false;
    announce("Passed on. Someone you will not meet will be given your image, not your words.");
    setTimeout(() => { const b = $("btn-another"); if (b) b.focus({ preventScroll: true }); }, 60);
  } catch (e) {
    busy = false;
    await recover(e, () => { setBeat("seeing"); showDraft(d ? d.id : chosen, { animate: true }); });
  }
}

async function another() {
  store.del(DONE_KEY);
  givenUrl = null; data = null; chosen = null;
  given.classList.remove("ready");
  made.className = ""; made.removeAttribute("src");
  $("tries").textContent = "";
  await load();
  given.focus?.();
}

$("btn-skip").onclick = async () => {   // the one refusal: the words go only when another image has come
  if (busy) return;
  busy = true; setStatus("");
  const words = WORDS_KEY();
  try { const next = await api("/api/skip", { method: "POST" }); store.del(words); render(next); announce("Another image is given to you. This one stays."); }
  catch (e) { setStatus(e.message, !(e.data && e.data.limit === "skip")); }   // nothing else to give, or refused already: not an error
  finally { busy = false; }
};
$("btn-retry").onclick = () => load();

prompt.addEventListener("input", () => {
  if (WORDS_KEY()) store.set(WORDS_KEY(), prompt.value);
  const has = prompt.value.trim().length > 0;
  if (has && beat === "looking") setBeat("telling");
  else if (!has && beat === "telling") setBeat("looking");
  read.scrollTop = prompt.scrollTop;
});
prompt.addEventListener("keydown", (e) => {
  // Enter makes the image; Shift+Enter is a new line
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (beat === "telling") make(); }
});

// ------------------------------------------------------------------ a device many people use (/?shared=1)
// Opening this address starts a new participant on the server. So it is opened again when someone has
// written or tapped here and then left, and nothing of theirs stays on the page.
const SHARED = new URLSearchParams(location.search).get("shared") === "1";
const LEFT_MS = 3 * 60 * 1000;
if (SHARED) {
  for (const k of Object.keys(sessionStorage)) if (k.startsWith("es_")) store.del(k);
  document.querySelector(".tag").href = location.href;
  let left = 0;
  const here = () => {
    clearTimeout(left);
    left = setTimeout(() => (busy ? here() : location.reload()), LEFT_MS);
  };
  for (const e of ["pointerdown", "keydown", "input"]) addEventListener(e, here);
}

// ------------------------------------------------------------------ start
(function start() {
  const done = store.get(DONE_KEY);
  if (done && Date.now() - done.at < DONE_KEEP_MS) {
    // just passed on (and reloaded): the hand-over stays until another image is asked for
    givenUrl = done.given;
    app.hidden = false;
    given.onload = () => { fitTo("gs", given); given.classList.add("ready"); };
    given.src = done.given;
    buildRead(done.words || ""); tokens.forEach((t) => t.classList.add("r"));
    setBeat("done");
    return;
  }
  store.del(DONE_KEY);
  load();
})();
// keep the image held for this person while the page is open
setInterval(() => { if (data && data.given && !busy && beat !== "making" && beat !== "done" && !document.hidden) api("/api/given").then((n) => { if (!n.given || n.given.url !== givenUrl || (n.drafts || []).length !== drafts().length) render(n); else data = n; }).catch(() => {}); }, 60_000);
