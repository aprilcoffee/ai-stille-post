// Taking part (templates/participate.html, static/slide.css).
//
// The server holds everything that matters: the image given to this person (a lease), whether an image
// is being made from their words now (making), and what became of them (gone: the step is saved the
// moment its image is made). The page keeps only the words being written, and which image has been seen go.
//
// You write once, and one image is made. Nobody chooses it: it is shown for a while and then goes
// down the line by itself. By then it has already been passed on; the page only shows it leaving.

const $ = (id) => document.getElementById(id);
const app = $("app"), given = $("given"), made = $("made"), prompt = $("prompt"), read = $("read");
const bar = $("bar");
const REDUCE = matchMedia("(prefers-reduced-motion: reduce)").matches;

let data = null;        // the last /api/given payload
let beat = "looking";
let busy = false;       // a request is out
let queued = false;     // too many images are being made: this one waits its turn (429, limit "busy")
let givenUrl = null;

const ICON = {
  make: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12h15M13 6l6 6-6 6"/></svg>',
};
const DAY_DONE = "Today's images have all been made. Come back tomorrow.";   // same words as server.py's 429

// ------------------------------------------------------------------ what survives a reload
const WORDS_KEY = () => (givenUrl ? `es_words_${givenUrl}` : null);
const SEEN_KEY = "es_seen";            // "at" of the image that has already gone from this page
const NEXT_KEY = "es_next";            // they asked for another image: what came before is not shown again
const store = {
  get(k) { try { return JSON.parse(sessionStorage.getItem(k)); } catch { return null; } },
  set(k, v) { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
  del(k) { try { sessionStorage.removeItem(k); } catch { /* private mode */ } },
};

const WAIT_MS = 3 * 60 * 1000;   // the longest wait for a turn, or for an image after a reload

// ------------------------------------------------------------------ small things
function announce(msg) { const a = $("announce"); a.textContent = ""; setTimeout(() => { a.textContent = msg; }, 50); }
function setStatus(msg, error = false) { const s = $("status"); s.textContent = msg || ""; s.classList.toggle("error", !!error && !!msg); }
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
  for (const c of ["looking", "telling", "making", "seeing", "done"]) app.classList.toggle(c, c === b);
  const writing = b === "looking" || b === "telling";
  prompt.hidden = !writing;
  prompt.readOnly = !writing;
  read.style.display = writing ? "none" : "block";
  $("ph").hidden = b !== "looking";
  app.classList.toggle("locked", b === "seeing" || b === "done");   // the image exists: the words are set
  $("btn-another").hidden = b !== "done";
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
    : (beat === "making" || beat === "seeing") && m.height ? m.top - pic.top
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
  const box = $("consent"), ask = !agreed() && beat === "telling";   // not before there are words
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
  const ok = agreed();
  const say = (t) => `<p class="say">${t}</p>`;
  const html = {
    looking: say("You write once. One image is made from your words, and it goes on, whatever it shows."),
    telling: say(ok ? "One image is made from your words, and it goes on, whatever it shows." : "Nothing is sent until you agree.") +
      `<button class="go" id="btn-make" type="button" aria-label="Send your words on" title="Send your words on (Enter)" aria-keyshortcuts="Enter" ${ok ? "" : "disabled"}>${ICON.make}</button>`,
    making: say(queued ? "Many images are being made right now. Yours is waiting its turn."
      : "An image is being made from your words alone. It can take up to a minute."),
    seeing: say("This is what your words made. The next person will be given it."),
    done: say("Your image has gone on. Someone you will not meet will be given it, not your words."),
  }[beat] || "";
  bar.innerHTML = html;
  drawConsent();
  if ($("btn-make")) $("btn-make").onclick = () => make();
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

// ------------------------------------------------------------------ the made print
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
// The made image goes down the line and out at the bottom.
function slideOut() {
  const f = $("ms").querySelector(".fit");
  f.style.setProperty("--out", `${Math.round($("pic").getBoundingClientRect().bottom - f.getBoundingClientRect().top + 30)}px`);   // 30: its label
  f.classList.add("go");
  followLine();
  setTimeout(() => {
    if (beat !== "seeing") return;
    made.className = ""; setBeat("done"); f.classList.remove("go");
    announce("Your image has gone on. Someone you will not meet will be given it, not your words.");
  }, REDUCE ? 0 : 1200);
}
// It is looked at for SEEN_MS, counted only while it is there and the page is on screen. Then it goes.
const SEEN_MS = 10_000;
let seenTimer = 0;
function show(gone) {
  clearInterval(seenTimer);
  made.onload = () => {
    made.onload = null;
    fitTo("ms", made);
    made.className = REDUCE ? "rest" : "in";
    let seen = 0;
    seenTimer = setInterval(() => {
      if (document.hidden || (seen += 250) < SEEN_MS) return;
      clearInterval(seenTimer);
      store.set(SEEN_KEY, gone.at);
      slideOut();
    }, 250);
  };
  made.onerror = () => { if (beat === "seeing") setBeat("done"); };   // no longer shown to its maker
  made.src = gone.url;
}

// ------------------------------------------------------------------ render a /api/given payload
const dayDone = () => !!data && data.day_left === 0;
let waitTimer = 0;
function showNone(day, back) {   // no image to give: none waiting (look again every minute), or the day is used up
  app.hidden = true; $("none").hidden = false;
  $("none").classList.toggle("return", !!back);
  $("none-return").hidden = !back;
  $("none-wait").hidden = day || !!back; $("none-day").hidden = !day || !!back;
  $("none-wait").querySelector("h1").textContent = "No image is waiting.";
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

// What became of their words, until another image is asked for: the image arrives and goes, or has gone.
function renderGone(gone) {
  clearTimeout(waitTimer); endAlone();
  $("none").hidden = true; app.hidden = false;
  if (givenUrl !== gone.given) {   // after a reload
    givenUrl = gone.given;
    given.onload = () => { fitTo("gs", given); given.classList.add("ready"); };
    given.src = givenUrl;
  }
  store.del(WORDS_KEY());
  prompt.value = "";
  setStatus("");
  buildRead(gone.words); tokens.forEach((t) => t.classList.add("r"));
  made.className = "";
  const seen = !gone.url || store.get(SEEN_KEY) === gone.at;   // no url: the server shows it to its maker only for a short while
  setBeat(seen ? "done" : "seeing");
  if (!seen) { show(gone); announce("This is what your words made. The next person will be given it."); }
}

function render(next) {
  data = next;
  if (data && data.gone) { renderGone(data.gone); return; }
  if (data && !data.given && (data.returned || []).length) { showNone(false, data.returned[0]); return; }
  // the day's images are used up and nothing is made or written yet: say so before anyone writes
  const dayScreen = dayDone() && !(data && data.making) && !prompt.value.trim() &&
    !(data && data.given && (store.get(`es_words_${data.given.url}`) || "").trim());
  if (!data || !data.given || dayScreen) { showNone(dayScreen || dayDone() || (data && data.paused === "day")); return; }
  clearTimeout(waitTimer);
  $("none").hidden = true; app.hidden = false;
  $("btn-skip").hidden = !data.can_skip;
  const days = data.given.waited_days || 0;   // said only from one day on
  $("waited").textContent = days ? `It has waited for ${days === 1 ? "a day" : `${days} days`}. ` : "";
  // used up while writing: say so where the words are (quiet, not an error)
  if (dayDone()) setStatus(DAY_DONE);
  else if ($("status").textContent === DAY_DONE) setStatus("");
  if (data.given.url !== givenUrl) {             // a new image is given (first load, skip, lease ran out)
    givenUrl = data.given.url;
    given.classList.remove("ready");
    // given now, not found again after a reload
    const comes = !data.making && !(store.get(WORDS_KEY()) || "").trim();
    clearTimeout(aloneTimer);
    app.classList.toggle("alone", comes);
    given.onload = () => { fitTo("gs", given); given.classList.add("ready"); if (comes) { arrive(); aloneTimer = setTimeout(endAlone, ALONE_MS); } };
    given.onerror = endAlone;
    given.src = givenUrl;
    made.className = ""; made.removeAttribute("src");
    prompt.value = "";
  }
  if (data.making) {
    const w = (store.get(WORDS_KEY()) || "").trim();
    if (w) { prompt.value = w; setBeat("making"); startReading(w); poll(); return; }
  }
  if (!prompt.value) prompt.value = store.get(WORDS_KEY()) || "";
  if (beat !== "looking" && beat !== "telling") made.className = "";
  setBeat(prompt.value.trim() ? "telling" : "looking");
}

async function load() {
  try { render(await api(store.get(NEXT_KEY) ? "/api/given?next=1" : "/api/given")); }
  catch (e) { setStatus(e.message, true); }
}

// What became of the image on this page. An earlier one that has gone is not shown again.
async function askAgain() {
  const next = await api("/api/given");
  return next.gone && next.gone.given !== givenUrl ? api("/api/given?next=1") : next;
}

// after a reload while an image was being made: ask until it is there
let pollTimer = 0;
function poll(until = Date.now() + WAIT_MS) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    if (beat !== "making" || busy) return;
    try {
      const next = await askAgain();
      if (!next.making || Date.now() > until) {
        const late = next.making;
        render({ ...next, making: false });
        if (late) setStatus("This image is taking too long. Your words are kept here.");
        return;
      }
    } catch { /* keep asking */ }
    poll(until);
  }, 3000);
}

// ------------------------------------------------------------------ the acts
// After a failed make: ask the server what this person holds now. If the image moved on
// (lease ran out, chain closed, step hidden), show what they hold instead of repeating the error.
async function recover(e, stay, again) {
  let next = null;
  try { next = await askAgain(); } catch { /* offline: keep the page as it is */ }
  if (next && next.gone) { render(next); return; }   // it was made after all: only the answer was lost
  if (next && (!next.given || next.given.url !== givenUrl)) {
    store.del(WORDS_KEY());
    render(next);
    // 409: the server knows what became of their words
    const why = e.status === 409 ? e.message : "The image you were describing is no longer with you.";
    if (app.hidden) $("none-wait").querySelector("h1").textContent = why;   // nothing else to give
    else setStatus(`${why} Here is another one.`, true);
    return;
  }
  if (next) data = next;
  // the time to write had run out, and nobody else took the image: it is theirs again, so send once more
  if (next && e.status === 409 && !again) return make(true);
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

async function make(again = false) {
  const words = prompt.value.trim();
  if (!words || busy) return;
  if (!agreed()) { drawConsent(); $("agree").focus(); return; }
  busy = true; setStatus("");
  store.set(WORDS_KEY(), words);
  store.del(NEXT_KEY);
  made.className = "";
  prompt.blur();
  setBeat("making");
  startReading(words);
  announce("Your words are being read. An image is being made from them alone. It can take up to a minute.");
  try {
    const aspect = aspectForGiven(), [aw, ah] = aspect.split(":").map(Number);
    if (aw && ah) $("ms").style.setProperty("--ar", (aw / ah).toFixed(4));
    const next = await generate({ prompt: words, aspect_ratio: aspect, given: givenUrl });
    busy = queued = false;
    render(next);
  } catch (e) {
    busy = queued = false;
    cancelAnimationFrame(raf);
    await recover(e, () => setBeat("telling"), again);
  }
}
$("btn-another").onclick = () => { store.set(NEXT_KEY, true); load(); };

$("btn-skip").onclick = async () => {   // the one refusal: the words go only when another image has come
  if (busy) return;
  busy = true; setStatus("");
  const words = WORDS_KEY();
  try { const next = await api("/api/skip", { method: "POST" }); store.del(words); render(next); announce("Another image is given to you. This one stays."); }
  catch (e) { setStatus(e.message, !(e.data && e.data.limit === "skip")); }   // nothing else to give, or refused already: not an error
  finally { busy = false; }
};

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
    left = setTimeout(() => {
      if (busy) { here(); return; }
      api("/api/given?next=1").catch(() => {}).finally(() => location.reload());   // else the next one finds what this one wrote
    }, LEFT_MS);
  };
  for (const e of ["pointerdown", "keydown", "input"]) addEventListener(e, here);
}

// ------------------------------------------------------------------ start
load();
// keep the image held for this person while the page is open
setInterval(() => { if (data && data.given && !busy && beat !== "making" && !document.hidden) askAgain().then((n) => { if (n.gone || !n.given || n.given.url !== givenUrl) render(n); else data = n; }).catch(() => {}); }, 60_000);
