// Shared helpers for every page.
const ADMIN_TOKEN = new URLSearchParams(location.search).get("token") || "";
const REDUCED_MOTION = matchMedia("(prefers-reduced-motion: reduce)").matches;

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (ADMIN_TOKEN) headers["X-Admin-Token"] = ADMIN_TOKEN;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    opts = { ...opts, method: opts.method || "POST", body: JSON.stringify(opts.json) };
  }
  const res = await fetch(path, { ...opts, headers });
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
  return data;
}

function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    e.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return e;
}

function fmtTime(ts) {
  return new Date(ts * 1000).toLocaleString(undefined,
    { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function withToken(url) {
  return ADMIN_TOKEN ? `${url}${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(ADMIN_TOKEN)}` : url;
}

function childrenMap(nodes) {
  const kids = {};
  for (const n of nodes) (kids[n.parent] ||= []).push(n);
  for (const k in kids) kids[k].sort((a, b) => a.created_at - b.created_at);
  return kids;
}

// Motion (motion.dev) ships with the app in static/vendor, so it also works
// offline at a venue. With reduced motion turned on, nothing animates.
//
// Motion tokens, named by what the movement means. The same values are CSS custom
// properties in style.css (--m-*, --e-*): change both together. Seconds here, ms there.
// No springs, no overshoot, no bounce: every curve stays inside 0..1.
//   arrive  a thing is put in front of you (the given image, a new image)
//   hand    a thing is carried from one place to another (FLIP moves, the hand-over)
//   settle  words or a reading appear and come to rest
//   quick   the interface answering a touch; nothing interactive is slower than this
//   leave   a thing goes away for good (fade-to-loss on /screen)
const MOTION = Object.freeze({
  arrive: 1.0,
  hand: 0.7,
  settle: 0.4,
  quick: 0.2,
  leave: 1.6,
  shift: 3,                                     // px: the most an arriving thing may travel
  ease: Object.freeze({
    arrive: Object.freeze([0.16, 1, 0.3, 1]),   // expo-out-like: a moved thing reaches its place, long soft rest
    cross: Object.freeze([0.45, 0, 0.55, 1]),   // gentle in-out, for opacity cross-fades
    leave: Object.freeze([0.55, 0, 0.75, 0.4]), // holds, then lets go (ease-in, no undershoot)
    // the arrive family for a long carried move (the archive's jump across a seam): a short gather
    // from rest, then decisive, then the same long soft rest as arrive. No overshoot.
    travel: Object.freeze([0.5, 0, 0.12, 1]),
  }),
});
// Motion wants mutable arrays for cubic-bezier easing.
const ease = (name) => [...MOTION.ease[name]];

function motion() {
  return REDUCED_MOTION ? null : (window.Motion || null);
}
function animateIn(target, keyframes, options) {
  const m = motion();
  if (m && target) return m.animate(target, keyframes, options);
}

// An image is put in front of you: it waits (invisible) until it is decoded, so it never
// flashes in at full strength, then comes up over MOTION.arrive with a settle of a few px.
// Opacity and the small shift share the gentle in-out curve. (Checked frame by frame: on
// the expo-out arrive curve a 3 px shift is 90% done by 300 ms, while the image is still at
// 0.17 opacity, so the settle is never seen. On the in-out curve the last 1.5 px land while
// the image is visible.) The arrive curve is kept for moves: things carried to their place.
// Under reduced motion nothing is hidden and nothing moves.
// Returns a promise that resolves when the image starts to come up (after decoding), so what
// follows it (a caption, a reading) can be timed from the moment the image is actually seen.
function arriveImage(img, { duration = MOTION.arrive, delay = 0, shift = MOTION.shift } = {}) {
  const m = motion();
  if (!m || !img) return Promise.resolve();
  const src = img.getAttribute("src");
  img.style.opacity = "0";
  let started;
  const start = new Promise((r) => { started = r; });
  const go = () => {
    started();
    if (img.getAttribute("src") !== src) return;  // replaced meanwhile: the newer call shows it
    const o = m.animate(img, { opacity: [0, 1] }, { duration, delay, ease: ease("cross") });
    if (shift) m.animate(img, { transform: [`translateY(${shift}px)`, "translateY(0px)"] },
      { duration, delay, ease: ease("cross") });
    o.finished.then(() => { img.style.opacity = ""; img.style.transform = ""; }).catch(() => {});
    // never leave the image hidden if the animation is cancelled
    setTimeout(() => { if (img.getAttribute("src") === src) img.style.opacity = ""; }, (duration + delay) * 1000 + 200);
  };
  (img.decode ? img.decode() : Promise.resolve()).then(go, go);
  return start;
}

// FLIP: let `change()` move elements, then animate each from where it was.
// Images also scale; text only moves, so it never looks stretched.
const HAND = { duration: MOTION.hand, ease: ease("arrive") };
function flip(targets, change, options = HAND) {
  const m = motion();
  targets = targets.filter(Boolean);
  const before = targets.map((t) => t.getBoundingClientRect());
  change();
  if (!m) return;
  targets.forEach((t, i) => flipFrom(t, before[i], options));
}
const flipping = new WeakMap();  // element -> its current FLIP animation
function flipFrom(target, before, options = HAND) {
  const m = motion();
  if (!m || !before || !before.width) return;
  const after = target.getBoundingClientRect();
  if (!after.width) return;
  const dx = before.left - after.left, dy = before.top - after.top;
  const s = target.tagName === "IMG" ? before.width / after.width : 1;  // text never scales
  if (Math.abs(dx) < 1 && Math.abs(dy) < 1 && Math.abs(s - 1) < 0.01) return;
  const start = `translate(${dx}px, ${dy}px) scale(${s})`;
  target.style.transformOrigin = "top left";
  // Held at the start inline, so a delayed move (a stagger) never shows its end place first.
  target.style.transform = start;
  // Explicit end values: Motion can't interpolate to "none", which left elements stuck.
  const a = m.animate(target, { transform: [start, "translate(0px, 0px) scale(1)"] }, options);
  flipping.set(target, a);
  const done = () => { if (flipping.get(target) === a) { flipping.delete(target); target.style.transform = ""; target.style.transformOrigin = ""; } };
  a.finished.then(done, done);
  return a;
}

// Words or a reading come to rest: an opacity fade only (text never moves or scales here).
// Held at 0 inline during a delay, so it never shows before its turn. Nothing under reduced motion.
function settleIn(targets, { duration = MOTION.settle, delay = 0 } = {}) {
  const m = motion();
  if (!m) return;
  for (const t of [].concat(targets).filter(Boolean)) {
    t.style.opacity = "0";
    const a = m.animate(t, { opacity: [0, 1] }, { duration, delay, ease: ease("cross") });
    const done = () => { t.style.opacity = ""; };
    a.finished.then(done, done);
  }
}
