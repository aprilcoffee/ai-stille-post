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
// A request to make an image that is out: kept so a refresh while the words are read comes
// back to the reading beat and waits for the image (polled every READ_POLL_MS) instead of
// dropping the visitor back to writing until the next 60 s refresh.
const MAKING_KEY = "tgi_making";
const MAKING_KEEP_MS = 3 * 60 * 1000;  // longer than any generation; after that, back to writing
const READ_POLL_MS = 3000;
function readMaking() {
  try { return JSON.parse(sessionStorage.getItem(MAKING_KEY) || "null"); } catch { return null; }
}
// which try is shown, so a refresh on deciding shows the same image with the same words
function keepShown() { const k = promptKey(); if (k && selected) sessionStorage.setItem(`${k}:shown`, selected); }

// ------------------------------------------------------------------ motion
// The four moments, with the tokens of common.js (MOTION, arriveImage, flipFrom, settleIn):
//   receive  the given image arrives once (MOTION.arrive, opacity and a 3 px rise), then holds
//            still; the caption (the rules) settles in 300 ms after it.
//   read     the words are carried with the given image into the two-column layout, dim and lock
//            (style.css); at least HOLD passes before the made image arrives, however fast the
//            machine answers. Nothing loops while it takes longer.
//   see      the made image arrives (arriveImage); the reading settles only once it has.
//   let go   see the hand-over below.
// A state loaded cold (refresh on deciding, on done, or with words kept) is simply there.
// Under reduced motion every beat is an instant change or a plain 150 ms cross-fade, in the same
// order, so the order of appearance still says what follows what.
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const FADE_RM = 150;                                   // ms: the only fade under reduced motion (style.css --m-rm)
const css = (name) => `cubic-bezier(${MOTION.ease[name].join(",")})`;
// Carrying the words and the given image together (telling -> reading): MOTION.hand on the cross
// curve, one gesture that starts and lands softly, so the words are never seen to snap into place.
const CARRY = () => ({ duration: MOTION.hand, ease: [...MOTION.ease.cross] });
// ms from the press to the image, however fast the machine is: the words are carried (hand), the
// reading line settles under them once they have landed (settle), and rests a moment (settle)
// before the image can come, so it never flickers. (A real machine takes longer: the line simply
// stays.) The same hold under reduced motion (cuts, same time).
const HOLD = () => (MOTION.hand + 2 * MOTION.settle) * 1000;
// Words or a reading come to rest (opacity only). Reduced motion: a plain 150 ms fade, same order.
function appear(targets, { duration = MOTION.settle, delay = 0 } = {}) {
  targets = [].concat(targets).filter(Boolean);
  if (motion()) { settleIn(targets, { duration, delay }); return; }
  for (const t of targets) {
    t.style.opacity = "";
    t.animate({ opacity: [0, 1] }, { duration: FADE_RM, delay: delay * 1000, fill: "backwards", easing: css("cross") });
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
  // the act goes with it (it comes back once the new image is there), instead of greying out
  const els = [$("draft"), $("rating"), $("verdict")].filter((e) => !e.classList.contains("hidden"));
  const opts = motion() ? { duration: MOTION.settle * 1000, easing: css("leave"), fill: "forwards" } : { duration: FADE_RM, easing: css("leave"), fill: "forwards" };
  const anims = els.map((e) => e.animate({ opacity: [1, 0] }, opts));
  return Promise.all(anims.map((a) => a.finished)).catch(() => {}).then(() => anims);
}

// ------------------------------------------------------------------ announce / beats
// One thing is said at a time: a later announcement replaces one not yet said.
let annTimer = 0;
function announce(msg) {
  const a = $("announce");
  clearTimeout(annTimer);
  a.textContent = "";
  if (msg) annTimer = setTimeout(() => { a.textContent = msg; }, 50);
}
// Said once, and only once, per beat. Where focus is moved to the thing itself (the made image,
// the given image, the hand-over), the focus says it: the beat's announcement is then hushed, so
// a screen reader never hears the same moment twice.
//   looking     "You are given an image." + the rules (the caption); after "Describe another
//               image" the focused image and its caption say it instead
//   telling     how Enter works (the act it names, "Make an image", is on the page)
//   reading     the status line under the words (role=status), the visible sentence itself
//   deciding    focus on the made image ("The image made from your words"); said here only on
//               a page loaded cold, or when focus is already on that place (Try again)
//   letting-go  focus on the hand-over ("Passing it on")
//   done        focus on "Passed on."
let hushed = new Set();
const hush = (b) => hushed.add(b);
const rulesText = () => $("rules").textContent;
const SAY = {
  looking: () => `You are given an image. ${rulesText()}`,
  telling: () => "Enter makes an image from your words; Shift and Enter starts a new line.",
  deciding: () => "The image made from your words.",
};
function setBeat(next) {
  if (beat === next) return;
  const from = beat;
  beat = next;
  page.dataset.beat = next;
  // looking <-> telling flips as the line empties and fills: say each only once per image
  if (hushed.delete(next)) said.add(next);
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
// final copy (round 5): said once, under the locked words, while the image is made
const READING_LINE = "An image is being made from your words alone.";
function syncBeat() {
  setBeat(currentBeat());
  const edited = beat === "deciding" && wordsEdited();
  page.toggleAttribute("data-edited", edited);
  // reading: one line in the interface voice under the words, in place of a spinner or a frame;
  // it goes when the image comes
  if (beat === "reading") setStatus(READING_LINE);
  else if ($("status").textContent === READING_LINE) setStatus("");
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
    flip([$("given"), document.querySelector(".writing")], apply, CARRY());
    if (stage !== "looking") appear(document.querySelector(".new-block"), { delay: MOTION.hand * 0.6 });
  } else {
    apply();
  }
}
function setStatus(msg, isError = false) {
  $("status").textContent = msg || "";
  $("status").classList.toggle("error", isError);
}
// The words are sized by their length, not by the beat (style.css): one step smaller past ~40 words.
function markLength(host, text) {
  host.dataset.words = (text || "").trim().split(/\s+/).filter(Boolean).length > 40 ? "long" : "short";
}
function growTextarea() {
  const t = $("prompt");
  markLength($("work"), t.value);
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
  if (!data.given) { show("none"); hush("looking"); setBeat("looking"); announce($("none").querySelector("h1").textContent); return; }
  show("work");

  const fresh = $("given").getAttribute("src") !== data.given.url;
  if (fresh) {
    $("given").src = data.given.url;
    selected = null;
    said = new Set();
    const shown = sessionStorage.getItem(`${promptKey(data.given)}:shown`);
    if (shown && data.drafts.find((x) => x.id === shown)) selected = shown;
  }

  const tries = data.drafts;  // newest first
  // a refresh while the words were being read: still reading until the new image is there
  const out = readMaking();
  if (out) {
    const live = out.given === data.given.url && Date.now() - out.at < MAKING_KEEP_MS;
    if (live && tries.length <= out.n) {
      if (fresh && !busy) {
        making = true;
        awaitMade();
        // the place the image will be put takes the format asked for, as after the press
        sized($("given")).then(() => {
          const [aw, ah] = aspectForGiven().split(":").map(Number);
          const block = document.querySelector(".new-block");
          block.style.setProperty("--pending-ratio", `${aw} / ${ah}`);
          block.style.setProperty("--pending-r", String(aw / ah));
        });
      }
    } else {
      sessionStorage.removeItem(MAKING_KEY);
      if (live && !busy) { making = false; selected = tries[0].id; keepShown(); }  // the image made from those words
      else if (!busy) making = false;
    }
  }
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
  else if (fresh) setStage("making", { still: true });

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
  // (and is not usable before it is seen: inert until it has come to rest, so a click or Tab on
  // an invisible "Pass it on" cannot pass an image nobody has looked at)
  // Choosing an earlier try is not a new arrival: the act and the strip stay where they are.
  if (seen && previous == null) {
    const v = $("verdict"), at = motion() ? MOTION.arrive * 0.6 : 0;
    v.style.opacity = "0";
    v.inert = true;
    seen.then(() => {
      appear(v, { delay: at });
      setTimeout(() => { v.inert = false; }, at * 1000 + (motion() ? MOTION.settle * 500 : 0));
    });
  }

  // The machine's number: at most one small line, and only when it was measured. In demo mode
  // (the fake scorer, or a score the API marks as fake) it is not a measurement: not shown at all.
  const measured = d && d.scores && !d.scores.fake && data.scorer !== "fake";
  // the line is reserved (reading, done) only where a number can be shown, so the words never
  // jump by a line that stays empty (style.css: [data-scored])
  $("work").toggleAttribute("data-scored", data.scorer !== "fake");
  const sim = measured ? d.scores.similarity : null;
  $("rating").classList.toggle("hidden", sim == null);
  if (sim != null) {
    // the reading simply appears (opacity only, no counting up), once the image it measures has
    $("rating-value").textContent = sim.toFixed(2);
    if (seen) {
      $("rating").style.opacity = "0";
      seen.then(() => appear($("rating"), { delay: motion() ? MOTION.arrive : 0 }));
    }
  }

  // the tries: a quiet row under the act once there are two; with one try there is nothing to
  // choose. One stop in the Tab order (the chosen try); the arrow keys move between tries, Enter,
  // Space or a click chooses one. The chosen try is the one "Pass it on" passes.
  $("tries").classList.toggle("hidden", tries.length < 2);
  const n = tries.length;
  $("tries").replaceChildren(...tries.slice().reverse().map((t, i) => el("img", {
    src: t.url, "data-id": t.id, alt: "", role: "button", tabindex: t.id === selected ? 0 : -1,
    "aria-label": `Try ${i + 1} of ${n}${t.id === selected ? ", chosen" : ""}`,
    ...(t.id === selected ? { "data-chosen": "" } : {}),
    onclick: () => selectTry(t.id),
    onkeydown: tryKey,
  })));

  // reading: the words are locked while the machine reads them (no spinner; the empty frame waits)
  $("prompt").readOnly = making;
  // while it is being passed, "Pass it on" keeps the focus it was given by the press (it fades with
  // the act, without a ring: style.css); it does nothing a second time (busy), it is only not
  // disabled, which would drop focus to the page
  $("btn-submit").disabled = busy && !passing;
  $("btn-submit").toggleAttribute("aria-disabled", busy);
  $("btn-skip").disabled = busy;
  if (data.drafts_left === 0 && !busy) setStatus("No more tries for this image. Pass one of your images on, or ask for a different image.");
  updateGenerateButton();
  growTextarea();
  syncBeat();
}

function tryKey(e) {
  const all = [...$("tries").querySelectorAll("img")], i = all.indexOf(e.currentTarget);
  const to = { ArrowLeft: i - 1, ArrowUp: i - 1, ArrowRight: i + 1, ArrowDown: i + 1, Home: 0, End: all.length - 1 }[e.key];
  if (to != null) {
    e.preventDefault();
    const next = all[Math.max(0, Math.min(all.length - 1, to))];
    all.forEach((t) => { t.tabIndex = t === next ? 0 : -1; });
    next.focus();
  } else if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    selectTry(e.currentTarget.dataset.id);
  }
}

// reading after a refresh: ask every READ_POLL_MS whether the image has been made
let readPoll = 0;
function awaitMade() {
  clearTimeout(readPoll);
  const tick = async () => {
    if (!making || busy || beat === "done") return;
    if (!readMaking()) { making = false; if (state) render(state); return; }
    if (!document.hidden) {
      const before = selected;
      hush("deciding");  // if the image is there, focus on it says so
      await load();
      // the image arrived: take the reader to it, as after a press
      if (!making && state && state.given && selected && selected !== before) $("new-plate").focus({ preventScroll: matchMedia("(min-width: 601px)").matches });
      if (!making) return;
      hushed.delete("deciding");
    }
    readPoll = setTimeout(tick, READ_POLL_MS);
  };
  readPoll = setTimeout(tick, READ_POLL_MS);
}

async function load(path = "/api/given", opts = {}) {
  try { render(await api(path, opts)); } catch (e) { setStatus(e.message, true); }
}

async function withBusy(fn) {
  busy = true; setStatus(""); render(state);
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
// Tab never leaves the page for want of anything to reach: while the act cannot be used yet (the
// words are being read, or the new image has not come to rest), Tab from the words stays on them;
// while the made image leaves on done, Tab stays on the hand-over until the closing is open.
// (Shift+Tab still goes back.)
$("prompt").addEventListener("keydown", (e) => {
  if (e.key === "Tab" && !e.shiftKey && (making || $("verdict").inert)) e.preventDefault();
});
$("done").addEventListener("keydown", (e) => {
  if (e.key === "Tab" && !e.shiftKey && document.querySelector("#done .closing").inert) e.preventDefault();
});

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
  said.delete("deciding");  // the new image is said again (by focus on it, or below)
  // the sentence is taken: the words dim and lock (style.css, data-beat="reading"). Try again:
  // the image shown first goes away where it is, then the frame is empty until the new one.
  const again = $("work").classList.contains("deciding");
  // The reading line (the status under the words) is said once the words have landed, not while
  // they travel: after the carry (MOTION.hand), or, on Try again, once the old image has gone.
  if (again) $("status").style.opacity = "0";
  const cleared = again ? clearDraft().then((anims) => {
    if (making) { setStage("making"); appear($("pending"), { duration: MOTION.quick }); appear($("status")); }
    else $("status").style.opacity = "";  // refused: the message is said at once
    anims.forEach((a) => a.cancel());
  })
    : (setStage("making"), appear($("status"), { delay: motion() ? MOTION.hand : 0 }), Promise.resolve());
  const hold = wait(HOLD() + (again ? (motion() ? MOTION.settle * 1000 : FADE_RM) : 0));
  // the words hold focus while they are read (the button that was pressed is hidden in this
  // beat): locked first, so a phone does not open its keyboard; nothing draws a ring on them
  if (document.activeElement === $("btn-generate")) { $("prompt").readOnly = true; $("prompt").focus({ preventScroll: true }); }
  sessionStorage.setItem(MAKING_KEY, JSON.stringify({ given: state.given.url, n: state.drafts.length, at: Date.now() }));
  withBusy(async () => {
    selected = null;
    // however fast the machine answers, the made image is not put down before the hold
    const [data] = await Promise.all([api("/api/generate", { json: { prompt, aspect_ratio: aspect } }), hold, cleared]);
    sessionStorage.removeItem(MAKING_KEY);
    busy = false; making = false;
    // the new image is now beside the given one: take the reader there, and let that say it;
    // if focus is already on that place (Try again), it is said instead
    const there = document.activeElement === $("new-plate");
    if (!there) hush("deciding");
    render(data);
    keepShown();
    if (there) announce(SAY.deciding());
    else $("new-plate").focus({ preventScroll: matchMedia("(min-width: 601px)").matches });
  }).catch(() => {}).finally(() => { if (!making) sessionStorage.removeItem(MAKING_KEY); });
};

// The hand-over: shows done with every element laid out and both images decoded, then fires
// `beat:done-ready` in the same task (before paint), so the motion can start from the
// rectangle the image left without a frame of the end state. `from` is null after a refresh.
let doneReady = null;
function handOver({ given, made, words, scored = false, from = null }) {
  $("done-words").textContent = words;
  $("done").toggleAttribute("data-scored", !!scored);  // the machine's line was there: keep its place
  $("done-img").src = made;
  $("done-given").src = given;
  markLength($("done"), words);
  doneReady = Promise.all([$("done-img").decode(), $("done-given").decode()]).catch(() => {}).then(() => {
    // done is the deciding grid: the same boxes, from the given image's format (style.css)
    const g = $("done-given");
    if (g.naturalWidth) {
      const r = g.naturalWidth / g.naturalHeight;
      $("done").style.setProperty("--given-r", String(r));
      $("done").dataset.format = r > 1.2 ? "landscape" : r < 0.83 ? "portrait" : "square";
    }
    state = null; selected = null;
    show("done");
    // the act faded aside (actAside) stays at rest for the next image, not held at 0
    for (const e of [$("verdict"), $("rating"), document.querySelector("#work .other")]) e && e.getAnimations().forEach((a) => a.cancel());
    $("given").removeAttribute("src"); $("draft").removeAttribute("src");
    scrollTo(0, 0);
    void $("done").offsetHeight;  // layout settled
    setBeat("done");
    announce("");
    // focus: on the done section ("Passing it on") while the image leaves; the hand-over moves
    // it to "Passed on." once that is visible. Not after a refresh: there is no hand-over to
    // follow then, and the page simply reads from the top.
    if (from) $("done").focus({ preventScroll: true });
    const detail = { from, made: $("done-img"), given: $("done-given"), words: $("done-words"), restored: !from };
    document.dispatchEvent(new CustomEvent("beat:done-ready", { detail }));
    return detail;
  });
  window.tgiDoneReady = doneReady;
  return doneReady;
}
// ------------------------------------------------------------------ let go: the hand-over
// Done is the deciding grid (style.css), so nothing that stays moves and nothing is copied: the
// given image and the words are simply where they were. The labels settle in; the made image
// holds where it stood, then leaves (a slow fade with a small drift outward, MOTION.leave on the
// leave curve); the closing is set in its place once it has gone.
//   0                done is shown, identical to deciding minus the reading and the act
//   hand * 0.85      "Stays here, in the archive" / "Goes on" settle (0.4 s)
//   hand + 0.8 s     the image leaves (leave 1.6 s, 24 px to the right)
//   + leave          "Passed on.", the sentence and the ways on settle (0.4 s); then focus
// Focus: until the closing is visible, it sits on the done section itself (tabindex -1, named
// "Passing it on"), and the closing is inert (no focus, no pointer). Once the closing has come
// to rest (or after CLOSE_BY at the latest), it opens and focus moves to "Passed on.".
// `beat:passed` fires on document at that moment. Reduced motion: the image goes in a 150 ms fade
// and the closing is there at once, in the same order.
// Restored after a refresh: the image has already gone; everything is simply there.
const DRIFT = 24;        // px: the most a leaving image travels
const CLOSE_BY = 3600;   // ms: the closing is open by then, whatever the animations did
let handing = 0;         // the current hand-over; a later one cancels the timers of an earlier one
function closingOpen(open) {
  const closing = document.querySelector("#done .closing");
  closing.inert = !open;
  $("done").setAttribute("aria-label", open ? "Passed on" : "Passing it on");
}
document.addEventListener("beat:done-ready", ({ detail }) => {
  const id = ++handing;
  const { made } = detail;
  made.classList.remove("gone");
  made.style.opacity = "";
  made.getAnimations().forEach((a) => a.cancel());
  const labels = [...document.querySelectorAll("#done .handover-label")];
  const closing = [...document.querySelectorAll("#done .closing > *")];
  closing.forEach((t) => { t.style.opacity = ""; t.getAnimations().forEach((a) => a.cancel()); });
  if (!detail.from) { made.classList.add("gone"); closingOpen(true); return; }  // restored: simply there, already gone

  const m = motion();
  closingOpen(false);
  appear(labels, { delay: m ? MOTION.hand * 0.85 : 0 });
  for (const t of closing) t.style.opacity = "0";  // the closing waits for the image to have gone

  let opened = false;
  const open = () => {
    if (id !== handing || opened) return;
    opened = true;
    made.classList.add("gone");
    closing.forEach((t) => { t.style.opacity = ""; });
    closingOpen(true);
    // only if the reader is still where the hand-over put them
    if (document.activeElement === $("done") || document.activeElement === document.body) $("done-title").focus({ preventScroll: true });
    document.dispatchEvent(new CustomEvent("beat:passed"));
  };
  setTimeout(open, m ? CLOSE_BY : CLOSE_BY / 4);  // fallback: never a hidden, unreachable closing

  const leaveAt = m ? (MOTION.hand + 0.8) * 1000 : 0;
  const leaveFor = m ? MOTION.leave * 1000 : FADE_RM;
  setTimeout(() => {
    if (id !== handing) return;
    const a = made.animate(
      m ? { opacity: [1, 0], transform: ["translateX(0px)", `translateX(${DRIFT}px)`] } : { opacity: [1, 0] },
      { duration: leaveFor, easing: css("leave"), fill: "forwards" });
    const gone = () => {
      if (id !== handing) return;
      made.classList.add("gone"); a.cancel();
      // reduced motion: there at once (150 ms fade); focus once it is visible, never on a fading line
      if (!m) { appear(closing); setTimeout(open, FADE_RM); return; }
      appear(closing);
      setTimeout(open, MOTION.settle * 1000);  // open once it has come to rest
    };
    a.finished.then(gone, gone);
  }, leaveAt);
});

// let go, first step: the act ("Try again", "Pass it on", the tries), the machine's line and
// "Show me a different image" fade where they are (MOTION.settle, cross curve; reduced motion: the
// plain 150 ms fade). They are held at 0 until done replaces them; undone if the server says no.
function actAside() {
  const els = [$("verdict"), $("rating"), document.querySelector("#work .other")]
    .filter((e) => e && !e.classList.contains("hidden"));
  const m = motion();
  const anims = els.map((e) => e.animate({ opacity: [getComputedStyle(e).opacity, 0] },
    m ? { duration: MOTION.settle * 1000, easing: css("cross"), fill: "forwards" }
      : { duration: FADE_RM, easing: css("cross"), fill: "forwards" }));
  const done = Promise.all(anims.map((a) => a.finished)).catch(() => {});
  return { done, undo: () => anims.forEach((a) => a.cancel()) };
}
$("btn-submit").onclick = () => {
  if (busy || !selected) return;  // never twice: the button is disabled while a request is out
  passing = true;
  withBusy(async () => {
    const chosen = shownDraft();
    const handed = {
      scored: !$("rating").classList.contains("hidden"),
      given: $("given").getAttribute("src"),
      made: $("draft").getAttribute("src"),
      words: (chosen && chosen.prompt) || $("prompt").value.trim(),
    };
    const key = promptKey();
    // the act and the reading step aside first (the score and the act fade, nothing else moves),
    // so the switch to done (the same grid without them) changes no pixel that is still seen
    const aside = actAside();
    // focus stays on the pressed button while it fades (no ring, not disabled: see render), never
    // on the image that is leaving; the hand-over then takes it (#done, "Passing it on")
    try { await Promise.all([api("/api/submit", { json: { draft_id: selected } }), aside.done]); }
    catch (e) { aside.undo(); throw e; }
    forgetWords(key);
    sessionStorage.setItem(DONE_KEY, JSON.stringify({ ...handed, at: Date.now() }));
    const from = $("draft").getBoundingClientRect();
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

// Describe another image: no reload. The done page goes, a new image is given, and focus goes
// to it (not to the words: on a phone that would open the keyboard before anything is seen).
$("btn-again").onclick = async () => {
  sessionStorage.removeItem(DONE_KEY);
  beat = null; said = new Set();
  $("prompt").value = "";
  hush("looking");  // focus on the new image (and its caption, the rules) says it
  await load();
  const fig = document.querySelector(".plate-given");
  // the page is held hidden until the new image has its size: focus can only go to it then
  if (state && state.given) await sized($("given"));
  $("work").style.visibility = "";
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
