// Front page. The visit moves through six beats, set as data-beat on main.given-page (the
// interface and motion hang on it) and announced once each in plain words:
//   looking     the given image and an empty line to write on
//   telling     the first keystroke: the visitor is writing
//   reading     "Make an image" pressed: the words are locked (read-only), the machine reads them
//   deciding    the made image stands beside the given one; try again, or pass it on
//   letting-go  "Pass it on" pressed, until the server has taken the image
//   done        the hand-over: what stays, what goes
// The layout classes on #work (looking / making / deciding) are kept for style.css.
// Every beat change also fires a `beat` event on document (detail: {beat, from}); the done page
// fires `beat:done-ready` once its elements are laid out and its images decoded.
//
// Refresh: the server keeps the assignment and the drafts; the words being written are kept in
// sessionStorage per given image; a hand-over is kept in sessionStorage for a while, so a refresh
// on done shows done again (without the hand-over motion) instead of a new image.
const $ = (id) => document.getElementById(id);
const page = document.querySelector(".given-page");
let state = null;       // last /api/given payload
let selected = null;    // the try currently shown
let busy = false;       // a request is out (generate, submit, skip)
let making = false;     // generate is out: the "reading" beat
let passing = false;    // submit is out: the "letting-go" beat
let triesOpen = false;  // the strip of earlier tries is folded behind a text link
let beat = null;
let said = new Set();   // beats already announced for this given image

// ------------------------------------------------------------------ storage
const DONE_KEY = "tgi_done";
const DONE_KEEP_MS = 15 * 60 * 1000;
const promptKey = (g = state && state.given) => (g ? `tgi_prompt_${g.url}` : null);
function readWords(key) {
  if (!key) return "";
  let v = sessionStorage.getItem(key);
  const old = localStorage.getItem(key);  // words kept by an earlier version of this page
  if (old != null) { if (v == null) v = old; localStorage.removeItem(key); }
  return v || "";
}
function keepWords() {
  const k = promptKey();
  if (!k) return;
  const v = $("prompt").value;
  if (v) sessionStorage.setItem(k, v); else sessionStorage.removeItem(k);
}
function forgetWords(key = promptKey()) { if (key) { sessionStorage.removeItem(key); sessionStorage.removeItem(`${key}:shown`); } }
// which try is shown, so a refresh on deciding shows the same image with the same words
function keepShown() { const k = promptKey(); if (k && selected) sessionStorage.setItem(`${k}:shown`, selected); }

// ------------------------------------------------------------------ motion
// The four moments, with the tokens of common.js (MOTION, arriveImage, flipFrom, settleIn):
//   receive  the given image arrives once (MOTION.arrive, opacity and a 3 px rise), then holds
//            still; the caption (who looked before, the rules) settles in 300 ms after it.
//   read     the words are carried with the given image into the two-column layout, dim and lock
//            (style.css); at least HOLD passes before the made image arrives, however fast the
//            machine answers. Nothing loops while it takes longer.
//   see      the made image arrives (arriveImage); the reading settles only once it has.
//   let go   see the hand-over below.
// A state loaded cold (refresh on deciding, on done, or with words kept) is simply there.
// Under reduced motion every beat is an instant change or a plain 150 ms cross-fade, in the same
// order, so the order of appearance still says what follows what.
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const FADE_RM = 150;                                   // ms: the only fade under reduced motion
const css = (name) => `cubic-bezier(${MOTION.ease[name].join(",")})`;
const HOLD = () => (motion() ? (MOTION.hand + 0.2) * 1000 : 400);  // ms from the press to the image
// Words or a reading come to rest (opacity only). Reduced motion: a plain 150 ms fade, same order.
function appear(targets, { duration = MOTION.settle, delay = 0 } = {}) {
  targets = [].concat(targets).filter(Boolean);
  if (motion()) { settleIn(targets, { duration, delay }); return; }
  for (const t of targets) {
    t.style.opacity = "";
    t.animate({ opacity: [0, 1] }, { duration: FADE_RM, delay: delay * 1000, fill: "backwards", easing: "linear" });
  }
}
// An image is put in front of you; resolves when it is first seen (decoded), with or without motion.
function bringImage(img) {
  if (motion()) return arriveImage(img);
  return (img.decode ? img.decode() : Promise.resolve()).catch(() => {});
}
// Until a new given image has its size, nothing of the page is shown: otherwise the words and
// the act would be drawn first and then jump down when the image's height is known (and a
// deciding page loaded cold would change the shape of its boxes). Then they are simply there.
function sized(img) {
  const loaded = img.complete && img.naturalWidth ? Promise.resolve()
    : new Promise((r) => { img.addEventListener("load", r, { once: true }); img.addEventListener("error", r, { once: true }); });
  return loaded.then(() => (img.decode ? img.decode() : null)).catch(() => {});
}
function holdUntilSized(img) {
  const work = $("work");
  work.style.visibility = "hidden";
  const src = img.getAttribute("src");
  const show = () => { if (img.getAttribute("src") === src || !img.getAttribute("src")) work.style.visibility = ""; };
  sized(img).then(show);
  setTimeout(show, 4000);  // never leave the page hidden
}
// receive: the given image, then the caption under it. Nothing else moves on load.
function receive() {
  const cap = document.querySelector(".plate-given figcaption");
  cap.style.opacity = "0";
  bringImage($("given")).then(() => appear(cap, { delay: motion() ? 0.3 : 0 }));
}
// try again: the image shown goes away where it is (no carousel), with its reading.
function clearDraft() {
  const els = [$("draft"), $("rating")].filter((e) => !e.classList.contains("hidden"));
  const opts = motion() ? { duration: 400, easing: css("leave"), fill: "forwards" } : { duration: FADE_RM, easing: "linear", fill: "forwards" };
  const anims = els.map((e) => e.animate({ opacity: [1, 0] }, opts));
  return Promise.all(anims.map((a) => a.finished)).catch(() => {}).then(() => anims);
}

// ------------------------------------------------------------------ announce / beats
function announce(msg) {
  const a = $("announce");
  a.textContent = "";
  if (msg) setTimeout(() => { a.textContent = msg; }, 50);
}
const lineageText = () => $("lineage").textContent;
const SAY = {
  looking: () => `You are given an image. ${lineageText()}`,
  telling: () => "Writing. Enter makes an image from your words; Shift and Enter starts a new line.",
  reading: () => "Your words are being read. They are kept as you wrote them.",
  deciding: () => "The image made from your words is here, beside the image you were given.",
  "letting-go": () => "Passing your image on.",
  // done: focus moves to the "Passed on." heading, which says it; no second announcement
};
function setBeat(next) {
  if (beat === next) return;
  const from = beat;
  beat = next;
  page.dataset.beat = next;
  // looking <-> telling flips as the line empties and fills: say each only once per image
  if (SAY[next] && !said.has(next)) { said.add(next); announce(SAY[next]()); }
  document.dispatchEvent(new CustomEvent("beat", { detail: { beat: next, from } }));
}
const shownDraft = () => (state && state.drafts ? state.drafts.find((d) => d.id === selected) : null);
function currentBeat() {
  if (passing) return "letting-go";
  if (making) return "reading";
  if (shownDraft()) return "deciding";
  return $("prompt").value.trim() ? "telling" : "looking";
}
// On deciding, words changed since the shown image was made are not what made it.
function wordsEdited() {
  const d = shownDraft();
  return !!d && $("prompt").value.trim() !== (d.prompt || "").trim();
}
function syncBeat() {
  setBeat(currentBeat());
  const edited = beat === "deciding" && wordsEdited();
  page.toggleAttribute("data-edited", edited);
  if (beat === "deciding") {
    if (edited) setStatus("These words have not made an image yet. Try again, or pass on the image shown with the words that made it.");
    else if ($("status").textContent.startsWith("These words")) setStatus("");
  }
}

// ------------------------------------------------------------------ layout stages (style.css)
function show(section) {
  for (const id of ["work", "none", "done"]) $(id).classList.toggle("hidden", id !== section);
}
function setStage(stage, { still = false } = {}) {
  const work = $("work");
  if (work.classList.contains(stage)) return;
  const apply = () => {
    work.classList.remove("looking", "making", "deciding");
    work.classList.add(stage);
  };
  // Leaving or entering "looking" changes the layout from one column to two: the given image
  // and the words are carried to their new place together (MOTION.hand). The words only move,
  // never fade or scale: they are the thing being taken. The empty place for the made image
  // settles in once they have nearly landed. A state loaded cold is simply there.
  if (!still && (work.classList.contains("looking") || stage === "looking")) {
    flip([$("given"), document.querySelector(".writing")], apply);
    if (stage !== "looking") appear(document.querySelector(".new-block"), { delay: MOTION.hand * 0.6 });
  } else {
    apply();
  }
}
function setStatus(msg, isError = false) {
  $("status").textContent = msg || "";
  $("status").classList.toggle("error", isError);
}
function growTextarea() {
  const t = $("prompt");
  t.style.height = "auto";
  t.style.height = `${t.scrollHeight}px`;
}

// New images take the format of the given image (nearest supported ratio).
function aspectForGiven() {
  const img = $("given");
  const ratios = (state && state.aspect_ratios) || ["1:1"];
  if (!img.naturalWidth) return "1:1";
  const r = img.naturalWidth / img.naturalHeight;
  return ratios.reduce((best, a) => {
    const [w, h] = a.split(":").map(Number);
    const [bw, bh] = best.split(":").map(Number);
    return Math.abs(Math.log(w / h / r)) < Math.abs(Math.log(bw / bh / r)) ? a : best;
  });
}

function updateGenerateButton() {
  const hasText = $("prompt").value.trim().length > 0;
  const deciding = $("work").classList.contains("deciding");
  $("btn-generate").classList.toggle("hidden", !hasText);
  $("btn-generate").textContent = deciding ? "Try again" : "Make an image";
  // once there is an image, asking for another is a quiet text link; "Pass it on" is the one solid object
  $("btn-generate").classList.toggle("link", deciding);
  $("btn-generate").disabled = busy || (state && state.drafts_left === 0);
}

function selectTry(id) {
  selected = id;
  // the words that made the shown image come back with it: what is shown is what is passed on
  const d = shownDraft();
  if (d) { $("prompt").value = d.prompt || ""; keepWords(); }
  keepShown();
  render(state);
  // the strip was redrawn: keep focus on the try just chosen
  const again = $("tries").querySelector(`[data-id="${id}"]`);
  if (again) again.focus({ preventScroll: true });
}

function render(data) {
  const previous = selected;
  state = data;
  if (!data.given) { show("none"); setBeat("looking"); return; }
  show("work");

  const fresh = $("given").getAttribute("src") !== data.given.url;
  if (fresh) {
    $("given").src = data.given.url;
    const n = data.given.depth || 0;
    $("lineage").textContent = n === 0 ? "Nobody has described this image yet."
      : n === 1 ? "One person looked at this before you." : `${n} people looked at this before you.`;
    selected = null;
    triesOpen = false;
    said = new Set();
    const shown = sessionStorage.getItem(`${promptKey(data.given)}:shown`);
    if (shown && data.drafts.find((x) => x.id === shown)) selected = shown;
  }

  const tries = data.drafts;  // newest first
  if (!selected || !tries.find((d) => d.id === selected)) selected = tries.length ? tries[0].id : null;
  const d = shownDraft();
  // A state loaded cold (an image already made, or words already written) is simply there:
  // only a new given image arrives.
  let still = false;
  if (fresh) {
    // after a refresh: the words being written, or else the words that made the image shown
    const kept = readWords(promptKey());
    $("prompt").value = kept || (d && d.prompt) || "";
    still = !!(d || kept);
    holdUntilSized($("given"));
    if (!still) receive();
  }

  if (!making) setStage(d ? "deciding" : "looking", { still });

  if (d && d.aspect_ratio) {
    const [w, h] = d.aspect_ratio.split(":").map(Number);
    document.querySelector(".new-block").style.setProperty("--pending-r", String(w / h));
  }
  // see: the made image arrives beside the given one; its reading waits until it has settled
  let seen = null;
  if (d && $("draft").getAttribute("src") !== d.url) {
    $("draft").src = d.url;
    if (d.id !== previous && !still) seen = bringImage($("draft"));
  }
  // the act (Try again, Pass it on) comes back once the new image is mostly there, not before it
  if (seen) {
    $("verdict").style.opacity = "0";
    seen.then(() => appear($("verdict"), { delay: motion() ? MOTION.arrive * 0.6 : 0 }));
  }

  const sim = d && d.scores ? d.scores.similarity : null;
  $("rating").classList.toggle("hidden", sim == null);
  if (sim != null) {
    // the reading simply appears (opacity only, no counting up: it is a measurement, not a
    // score), and only once the image it measures has come to rest
    $("rating-value").textContent = sim.toFixed(2);
    if (seen) {
      $("rating").style.opacity = "0";
      seen.then(() => appear($("rating"), { delay: motion() ? MOTION.arrive : 0 }));
    }
  }

  if (tries.length < 2) triesOpen = false;
  $("btn-tries").classList.toggle("hidden", tries.length < 2);
  $("btn-tries").setAttribute("aria-expanded", String(triesOpen));
  $("btn-tries").textContent = triesOpen ? "Fold your tries" : `Your earlier tries (${tries.length})`;
  $("tries").classList.toggle("hidden", tries.length < 2 || !triesOpen);
  $("tries").replaceChildren(...tries.slice().reverse().map((t, i) => el("img", {
    src: t.url, "data-id": t.id, alt: `Try ${i + 1}: ${t.prompt}`, title: t.prompt, tabindex: 0, role: "button",
    "aria-pressed": String(t.id === selected),
    onclick: () => selectTry(t.id),
    onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectTry(t.id); } },
  })));

  // reading: the words are locked while the machine reads them (no spinner; the empty frame waits)
  $("prompt").readOnly = making;
  $("btn-submit").disabled = busy;
  $("btn-skip").disabled = busy;
  if (data.drafts_left === 0 && !busy) setStatus("No more tries for this image. Pass one of your images on, or ask for a different image.");
  updateGenerateButton();
  growTextarea();
  syncBeat();
}

async function load(path = "/api/given", opts = {}) {
  try { render(await api(path, opts)); } catch (e) { setStatus(e.message, true); }
}

async function withBusy(fn) {
  busy = true; render(state); setStatus("");
  try { await fn(); } catch (e) { setStatus(e.message, true); }
  finally { busy = false; making = false; passing = false; if (state) render(state); }
}

// The two images on deciding stand in equal boxes of the given image's format (style.css).
$("given").addEventListener("load", () => {
  const g = $("given");
  if (!g.naturalWidth) return;
  const r = g.naturalWidth / g.naturalHeight;
  $("work").style.setProperty("--given-r", String(r));
  $("work").dataset.format = r > 1.2 ? "landscape" : r < 0.83 ? "portrait" : "square";
});

// ------------------------------------------------------------------ writing on a phone
// The line being written stays above the bottom edge of what is visible: visualViewport shrinks
// with the phone keyboard, and on deciding the sticky act bar can sit over the words. When the
// words are short, aligning their last line to that edge leaves the most of the image (its lower
// part) visible above them.
function visibleBottom() {
  const vv = window.visualViewport;
  let bottom = vv ? vv.offsetTop + vv.height : innerHeight;
  const v = $("verdict").getBoundingClientRect();
  if (getComputedStyle($("verdict")).position === "sticky" && v.height && v.bottom >= bottom - 2 && v.top < bottom) bottom = v.top;
  return bottom;
}
function keepCaretInView() {
  const t = $("prompt");
  if (document.activeElement !== t || t.selectionEnd < t.value.length) return;
  const over = t.getBoundingClientRect().bottom + 12 - visibleBottom();
  if (over > 0) scrollBy(0, over);
}
// on focus and when the keyboard opens: the words in view, and as much of the image above them
function fitWriting() {
  const t = $("prompt");
  if (document.activeElement !== t) return;
  const vv = window.visualViewport;
  const top = vv ? vv.offsetTop : 0;
  const r = t.getBoundingClientRect(), bottom = visibleBottom();
  if (r.bottom + 12 > bottom) scrollBy(0, Math.min(r.bottom + 12 - bottom, r.top - top - 8));
}
$("prompt").addEventListener("focus", () => setTimeout(fitWriting, 60));
if (window.visualViewport) visualViewport.addEventListener("resize", () => requestAnimationFrame(fitWriting));

$("prompt").addEventListener("input", () => {
  growTextarea();
  keepCaretInView();
  updateGenerateButton();
  keepWords();
  syncBeat();
});
$("prompt").addEventListener("keydown", (e) => {
  // Enter makes the image; Shift+Enter starts a new line. On deciding, Enter tries again only
  // when the words have changed, so a try is never spent by a stray Enter.
  // There is deliberately no shortcut for "Pass it on": passing is a click, or Enter on the button.
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (making || $("btn-generate").disabled || $("btn-generate").classList.contains("hidden")) return;
    if (beat === "deciding" && !wordsEdited()) {
      setStatus("Change the words to try again, or use Try again for another image from the same words.");
      return;
    }
    $("btn-generate").click();
  }
});
$("btn-generate").setAttribute("aria-keyshortcuts", "Enter");

// ------------------------------------------------------------------ the acts
$("btn-generate").onclick = () => {
  const prompt = $("prompt").value.trim();
  if (!prompt || busy) return;
  const aspect = aspectForGiven();
  const [aw, ah] = aspect.split(":").map(Number);
  const block = document.querySelector(".new-block");
  block.style.setProperty("--pending-ratio", `${aw} / ${ah}`);
  block.style.setProperty("--pending-r", String(aw / ah));
  making = true;
  said.delete("deciding");  // the new image is said again
  // the sentence is taken: the words dim and lock (style.css, data-beat="reading"). Try again:
  // the image shown first goes away where it is, then the frame is empty until the new one.
  const again = $("work").classList.contains("deciding");
  const cleared = again ? clearDraft().then((anims) => {
    if (making) { setStage("making"); appear($("pending"), { duration: MOTION.quick }); }
    anims.forEach((a) => a.cancel());
  })
    : (setStage("making"), Promise.resolve());
  const hold = wait(HOLD() + (again ? (motion() ? 400 : FADE_RM) : 0));
  // the empty frame where the image will be put holds focus while the words are read
  // (the button that was pressed is hidden in this beat)
  if (document.activeElement === $("btn-generate")) $("new-plate").focus({ preventScroll: true });
  withBusy(async () => {
    selected = null;
    // however fast the machine answers, the made image is not put down before the hold
    const [data] = await Promise.all([api("/api/generate", { json: { prompt, aspect_ratio: aspect } }), hold, cleared]);
    busy = false; making = false;
    render(data);
    keepShown();
    // the new image is now beside the given one: take the reader there
    $("new-plate").focus({ preventScroll: matchMedia("(min-width: 601px)").matches });
  }).catch(() => {});
};

// The hand-over: shows done with every element laid out and both images decoded, then fires
// `beat:done-ready` in the same task (before paint), so the motion can start from the
// rectangle the image left without a frame of the end state. `from` is null after a refresh.
let doneReady = null;
function handOver({ given, made, words, from = null }) {
  $("done-words").textContent = words;
  $("done-img").src = made;
  $("done-given").src = given;
  doneReady = Promise.all([$("done-img").decode(), $("done-given").decode()]).catch(() => {}).then(() => {
    state = null; selected = null;
    show("done");
    $("given").removeAttribute("src"); $("draft").removeAttribute("src");
    scrollTo(0, 0);
    void $("done").offsetHeight;  // layout settled
    setBeat("done");
    announce("");
    // focus on the heading; :focus-visible keeps the ring off after a mouse click. Not after a
    // refresh: there is no hand-over to follow then, and the page simply reads from the top.
    if (from) $("done-title").focus({ preventScroll: true });
    const detail = { from, made: $("done-img"), given: $("done-given"), words: $("done-words"), restored: !from };
    document.dispatchEvent(new CustomEvent("beat:done-ready", { detail }));
    return detail;
  });
  window.tgiDoneReady = doneReady;
  return doneReady;
}
// ------------------------------------------------------------------ let go: the hand-over
// Only the made image travels. The given image and the words do not: what was on the deciding
// page is held where it was (a still copy, `.ghost`) and cross-fades into "Stays here", so the
// words visibly stay. The made image is carried into "Goes on" (flipFrom, MOTION.hand), rests
// there, then leaves: a slow fade with a small drift outward (MOTION.leave, the leave curve),
// to an empty place that is not drawn. "Passed on." settles in after it has gone.
//   0                carried (hand 0.7 s); kept side cross-fades (0.7 s); labels settle at 0.6 s
//   hand + 0.8 s     the image leaves (leave 1.6 s, 24 px to the right)
//   + leave          "Passed on.", the sentence and the ways on settle (0.4 s)
// Restored after a refresh: the image has already gone; everything is simply there.
const DRIFT = 24;  // px: the most a leaving image travels
let ghost = null;
let handing = 0;   // the current hand-over; a later one cancels the timers of an earlier one
function keepInPlace(els) {
  const layer = el("div", { class: "ghost", "aria-hidden": "true" });
  for (const src of els) {
    if (!src || src.classList.contains("hidden")) continue;
    const r = src.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const cs = getComputedStyle(src);
    const c = src.cloneNode(true);
    c.removeAttribute("id");
    c.querySelectorAll("[id]").forEach((n) => n.removeAttribute("id"));
    if (src.tagName === "TEXTAREA") { c.value = src.value; c.readOnly = true; c.tabIndex = -1; }
    Object.assign(c.style, {
      left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px`,
      font: cs.font, letterSpacing: cs.letterSpacing, color: cs.color, padding: cs.padding,
      border: "none", background: cs.backgroundColor, objectFit: cs.objectFit, opacity: cs.opacity,
      whiteSpace: cs.whiteSpace, overflow: "hidden", resize: "none", transition: "none",
    });
    layer.append(c);
  }
  document.body.append(layer);
  return layer;
}
// the rectangle of a contained image inside its box (the made image stood in a box of the given
// image's format), so the carried image starts exactly where its pixels were
function containRect(box, nw, nh) {
  if (!nw || !nh) return box;
  const k = Math.min(box.width / nw, box.height / nh), w = nw * k, h = nh * k;
  return { left: box.left + (box.width - w) / 2, top: box.top + (box.height - h) / 2, width: w, height: h };
}
document.addEventListener("beat:done-ready", ({ detail }) => {
  const id = ++handing;
  const { made, given, words } = detail;
  const layer = ghost; ghost = null;
  made.classList.remove("gone");
  made.style.opacity = "";
  const labels = [...document.querySelectorAll("#done .handover-label, #done .next")];
  const closing = [...document.querySelectorAll("#done .closing > *")];
  if (!detail.from) { made.classList.add("gone"); if (layer) layer.remove(); return; }  // restored: simply there, already gone

  const m = motion();
  const sec = (t) => (m ? t : 0);
  // carried: the one thing that travels
  made.style.position = "relative"; made.style.zIndex = "2";  // above the copy of what stays
  flipFrom(made, containRect(detail.from, made.naturalWidth, made.naturalHeight));
  // what stays: held where it was, cross-fading into where it is kept. Nothing here moves.
  const cross = m ? { duration: MOTION.hand * 1000, easing: css("cross") } : { duration: FADE_RM, easing: "linear" };
  if (layer) layer.animate({ opacity: [1, 0] }, { ...cross, fill: "forwards" }).finished.then(() => layer.remove(), () => layer.remove());
  for (const t of [given, words]) t.animate({ opacity: [0, 1] }, { ...cross, fill: "backwards" });
  appear(labels, { delay: sec(MOTION.hand * 0.85) });
  // closing waits for the image to have gone
  for (const t of closing) t.style.opacity = "0";

  const leaveAt = m ? (MOTION.hand + 0.8) * 1000 : 1200;
  const leaveFor = m ? MOTION.leave * 1000 : FADE_RM;
  setTimeout(() => {
    if (id !== handing) return;
    made.style.position = ""; made.style.zIndex = "";
    const a = made.animate(
      m ? { opacity: [1, 0], transform: ["translateX(0px)", `translateX(${DRIFT}px)`] } : { opacity: [1, 0] },
      { duration: leaveFor, easing: m ? css("leave") : "linear", fill: "forwards" });
    const gone = () => {
      if (id !== handing) return;
      made.classList.add("gone"); a.cancel();
      appear(closing);
    };
    a.finished.then(gone, gone);
  }, leaveAt);
});

$("btn-submit").onclick = () => {
  if (busy || !selected) return;  // never twice: the button is disabled while a request is out
  passing = true;
  withBusy(async () => {
    const chosen = shownDraft();
    const handed = {
      given: $("given").getAttribute("src"),
      made: $("draft").getAttribute("src"),
      words: (chosen && chosen.prompt) || $("prompt").value.trim(),
    };
    const key = promptKey();
    await api("/api/submit", { json: { draft_id: selected } });
    forgetWords(key);
    sessionStorage.setItem(DONE_KEY, JSON.stringify({ ...handed, at: Date.now() }));
    const from = $("draft").getBoundingClientRect();
    // what stays is held where it is, over the page, until it has cross-faded into the done page
    if (ghost) ghost.remove();
    ghost = keepInPlace([$("given"), $("rating"), $("prompt")]);
    await handOver({ ...handed, from });
  });
};

$("btn-skip").onclick = () => withBusy(async () => {
  const key = promptKey();
  const data = await api("/api/skip", { method: "POST" });
  forgetWords(key);
  render(data);
  announce("A different image is given to you.");
}).then(() => { if (!$("btn-skip").disabled) $("btn-skip").focus({ preventScroll: true }); });
$("btn-tries").onclick = () => { triesOpen = !triesOpen; if (state) render(state); };

// Describe another image: no reload. The done page goes, a new image is given, and focus goes
// to it (not to the words: on a phone that would open the keyboard before anything is seen).
$("btn-again").onclick = async () => {
  sessionStorage.removeItem(DONE_KEY);
  beat = null; said = new Set();
  $("prompt").value = "";
  await load();
  const fig = document.querySelector(".plate-given");
  if (state && state.given && fig) {
    fig.setAttribute("tabindex", "-1");
    fig.focus({ preventScroll: true });
    scrollTo(0, 0);
  }
};
$("btn-retry").onclick = () => load();

// ------------------------------------------------------------------ start
(function start() {
  let done = null;
  try { done = JSON.parse(sessionStorage.getItem(DONE_KEY) || "null"); } catch { /* ignore */ }
  if (done && Date.now() - done.at < DONE_KEEP_MS) { handOver(done); return; }
  sessionStorage.removeItem(DONE_KEY);
  load();
})();
// Keep the image held for this person while the page is open.
setInterval(() => { if (state && state.given && !busy && !document.hidden) load(); }, 60_000);
