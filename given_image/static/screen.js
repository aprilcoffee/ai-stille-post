// Installation view: plays each chain from its seed to its newest end, one step at a time, on black.
// Options: /screen?seconds=8  (how long each image is held; the other times scale with it)
//          &chain=<id>         (only one chain)
//          &debug=1            (the timeline in the console; nothing on screen)
//
// One step, the words as the event:
//   1. the image before is held (SECONDS)
//   2. it fades to loss (MOTION.leave on the leave curve) and has gone before anything else comes
//   3. the words that made the next image stand alone (reading time: wordsHoldMs)
//   4. the next image comes up (slower than the words go) while the words fade out over it, so the
//      words have gone before the image has settled
//   5. the new image is held (back to 1)
// The seed comes first, with no words: nobody described it ("seed" in the corner line).
// Every step is played with its words; nothing is skipped or summarised. Between chains: the last image fades to loss, then black, then a seed.
// Every image is loaded and decoded before its step starts: no frame shows a missing image.
// Reduced motion: the same order and holds, with cuts instead of fades.
const params = new URLSearchParams(location.search);
const SECONDS = Number(params.get("seconds")) || 8;
const ONLY = params.get("chain");
const DEBUG = params.get("debug") === "1";
const SCALE = SECONDS / 8;                         // the other holds scale with ?seconds

// How long the words stand alone before the image made from them arrives: reading time,
// about 0.25 s a word, at least 3 s, at most 14 s, scaled by ?seconds (8 is the default).
const WORD_SECONDS = 0.25, WORDS_MIN = 3, WORDS_MAX = 14;
function wordsHoldMs(text) {
  const n = (text || "").trim().split(/\s+/).filter(Boolean).length;
  const s = Math.min(WORDS_MAX, Math.max(WORDS_MIN, n * WORD_SECONDS));
  return s * SCALE * 1000;
}
const RM = REDUCED_MOTION;
const T = {
  leave: RM ? 0 : MOTION.leave * 1000,           // an image fades to loss
  gap: RM ? 400 : 250,                           // black after the loss, before the words (RM: the cut needs a beat)
  wordsIn: RM ? 0 : MOTION.arrive * 1000,        // the words come up
  imageIn: RM ? 0 : MOTION.arrive * 1.5 * 1000,  // the new image comes up...
  wordsOut: RM ? 0 : MOTION.hand * 1000,         // ...while the words go, faster: gone before it settles
  black: 2500,                                   // between two chains: a pause, not scaled by ?seconds
  seed: SECONDS * 1000,                          // the seed is held like any image
  hold: SECONDS * 1000,
};

// ---------------------------------------------------------------- timeline (?debug=1)
const t0 = performance.now();
function log(event, extra = {}) {
  if (!DEBUG) return;
  const t = ((performance.now() - t0) / 1000).toFixed(2);
  console.log(`[screen] ${t}s ${event}`, extra);
  (window.__screenTimeline ||= []).push({ t: +t, event, ...extra });
}

// ---------------------------------------------------------------- the stage
const img = document.getElementById("s-img");
const prompt = document.getElementById("s-prompt");
const label = document.getElementById("s-label");
const where = document.getElementById("s-where");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Opacity is driven here (inline), not by the .fade classes of the template, which only set the
// first state (nothing shown). Under reduced motion style.css turns the transitions off: cuts.
function fadeTo(node, opacity, ms, curve) {
  node.style.transition = ms ? `opacity ${ms}ms ${curve}` : "none";
  node.style.opacity = String(opacity);
}
const CROSS = `cubic-bezier(${MOTION.ease.cross.join(",")})`;
const LEAVE = `cubic-bezier(${MOTION.ease.leave.join(",")})`;
img.classList.remove("fade"); prompt.classList.remove("fade");
fadeTo(img, 0, 0); fadeTo(prompt, 0, 0);
let imageShown = false;

function corner(lab, title) { label.textContent = lab; where.textContent = title || ""; }

// Load and decode an image before it is needed. Resolves to the url, or null if it failed.
async function preload(url) {
  const p = new Image();
  p.src = url;
  try { await p.decode(); return url; } catch { return null; }
}
// Put a decoded image in the stage <img> (while it is invisible).
async function place(url) {
  img.src = url;
  try { await img.decode(); } catch { /* shown as soon as it is there */ }
}

async function loseImage() {
  if (!imageShown) return;
  log("image leaves");
  fadeTo(img, 0, T.leave, LEAVE);
  await sleep(T.leave);
  imageShown = false;
}
async function showImage(url, ms = T.imageIn) {
  await place(url);
  fadeTo(img, 1, ms, CROSS);
  imageShown = true;
}

// ---------------------------------------------------------------- chains
function newestPath(chain) {
  // Follow the branch whose end is newest, so the screen shows what is happening now.
  const kids = childrenMap(chain.nodes);
  const newestBelow = {};
  const visit = (n) => {
    let t = n.created_at;
    for (const c of kids[n.id] || []) t = Math.max(t, visit(c));
    return (newestBelow[n.id] = t);
  };
  const seed = chain.nodes.find((n) => n.id === chain.seed);
  if (!seed) return [];
  visit(seed);
  const path = [seed];
  let cur = seed;
  while ((kids[cur.id] || []).length) {
    cur = kids[cur.id].reduce((a, b) => (newestBelow[b.id] > newestBelow[a.id] ? b : a));
    path.push(cur);
  }
  return path;
}

async function playChain(chain, path) {
  const url = (n) => withToken(n.url);
  const total = path.length - 1;  // steps after the seed
  log("chain", { chain: chain.title, steps: total });

  // the seed: no words; nobody described it. A private seed is not shown: the chain starts at step 1.
  const seedUrl = path[0].private || !path[0].url ? null : await preload(url(path[0]));
  if (seedUrl) {
    corner("seed", chain.title);
    log("seed", { node: path[0].id });
    await showImage(seedUrl);
    await sleep(T.seed);
  }

  for (let i = 1; i < path.length; i++) {
    await playStep(chain, path[i], total, url(path[i]));
  }
}

async function playStep(chain, n, total, src) {
  const ready = await preload(src);        // 0. the next image is there before the step starts
  if (!ready) { log("skip: image failed", { node: n.id }); return; }
  await loseImage();                         // 2. the image before fades to loss, and has gone
  await sleep(T.gap);
  const text = (n.prompt || "").trim();
  corner(`step ${n.depth} of ${total}`, chain.title);
  prompt.textContent = text;
  prompt.classList.toggle("long", text.split(/\s+/).filter(Boolean).length > 60);  // one step smaller
  const hold = wordsHoldMs(text);
  log("words", { step: n.depth, words: text.split(/\s+/).filter(Boolean).length, holdMs: Math.round(hold) });
  fadeTo(prompt, 1, T.wordsIn, CROSS);      // 3. the words stand alone
  await sleep(hold);
  log("image arrives", { step: n.depth });
  await place(ready);                        // 4. the image comes up while the words go
  fadeTo(prompt, 0, T.wordsOut, CROSS);
  fadeTo(img, 1, T.imageIn, CROSS);
  imageShown = true;
  await sleep(T.imageIn);
  log("hold", { step: n.depth, ms: T.hold });
  await sleep(T.hold);                       // 5. held
}

async function archive() {
  try {
    const { chains } = await api("/api/archive");
    return chains.filter((c) => !c.shape && (!ONLY || c.id === ONLY))   // open chains: shape only, nothing to play
      .map((c) => ({ chain: c, path: newestPath(c) }))
      .filter((x) => x.path.length >= 2);  // nothing to show yet beyond the seed
  } catch { return null; }  // server unreachable: try again shortly
}

(async function loop() {
  for (;;) {
    const list = await archive();
    if (!list || !list.length) { log("nothing to show; waiting"); await sleep(10_000); continue; }
    for (const { chain, path } of list) {
      await playChain(chain, path);
      // between chains: the last image fades to loss, then black
      await loseImage();
      corner("", "");
      log("black", { ms: Math.round(T.black) });
      await sleep(T.black);
    }
  }
})();
