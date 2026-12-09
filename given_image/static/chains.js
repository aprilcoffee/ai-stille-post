// All chains as trees. Used by /chains and, with admin controls, by /admin.
const ADMIN = document.body.dataset.admin === "1";
// A lock: a run of steps in which the picture stayed nearly the same. SigLIP 2 alone cannot
// tell (it reads meaning: "a boy on a slide" stays "a boy on a slide" while the slide turns from
// beige to yellow and the boy turns to the camera), so two measurements must agree:
//  - SigLIP 2: each step at least LOCK_SIM to the image before (one dip allowed, not the last);
//  - the pictures themselves: every image of the run drawn at 24x18 in CIE Lab, and every pair
//    of them within a mean colour difference (ΔE76) of LOCK_DE: colour and layout.
// At least LOCK_MIN_STEPS steps. Calibrated on the demo (ui/LOG.md, round 2): it finds 1999 · I
// 23-40 and nothing else. The margin is narrow (I's own run needs ΔE 47; the next false run
// appears at 49), so treat it as a draft. When in doubt there is no band: a false band hides
// people's words behind a click.
const LOCK_SIM = 0.91;
const LOCK_DIPS = 1;
const LOCK_DE = 48;
const LOCK_MIN_STEPS = 10;
// The turn: the step whose image moved furthest away from the seed in one step (the largest
// single drop in similarity to the seed, scores.to_seed). Step 1 is left out: the seed is a
// photograph and every first step drops (the particular becomes generic), so it would win in
// every chain and say nothing about it. Without to_seed there is no turn.
const TURN_MIN_SCORED = 3;   // need at least this many measured steps to call one the turn
// The ruler: each step's distance from the seed, 1 - to_seed, on one scale for every chain,
// so a chain that travels far is seen to travel far. 0.55 is beyond anything measured so far.
const RULER_MAX = 0.55;
const RULER_W = 132;         // px, the width of the margin ruler (all branch columns together)

let lastSig = "";
let seenIds = null;  // node ids already shown, to spot new arrivals
const chainSigs = new Map();     // chain id -> JSON of its data, to re-render only what changed
const chainEls = new Map();      // chain id -> rendered <section>
let chainOrder = null;           // order of chains, fixed at first load so nothing moves under the reader
const expandedLocks = new Set(); // first node id of each lock band the reader opened
const index = new Map();         // chain id -> { chain, kids, runs, nextOf, addrOf }
const byAddr = new Map();        // step address -> { chainId, nodeId }

function words(n) {
  return n.kind === "seed" ? (n.note || "Seed image") : n.prompt;
}

// ---------- read view: a chain read forwards ----------
// The chain is laid out as a thread: one line per step, read top to bottom like lines of
// a text. Each line is the words one person wrote about the image above, then the image made
// from those words. The longest line of descent is the main thread; where the chain split,
// the other branches follow it, each starting from the step where two people were given the
// same image. The seed stays pinned in the chain's margin, so every image is seen against
// where the chain began.
function depthOf(kids, n) {
  const c = kids[n.id] || [];
  return c.length ? 1 + Math.max(...c.map((x) => depthOf(kids, x))) : 0;
}
function threadRuns(kids, seed) {
  const runs = [];
  const queue = [{ start: seed, from: null }];
  while (queue.length) {
    const r = queue.shift();
    const nodes = [];
    let n = r.start;
    for (;;) {
      nodes.push(n);
      const c = (kids[n.id] || []).slice().sort((a, b) => depthOf(kids, b) - depthOf(kids, a) || a.created_at - b.created_at);
      if (!c.length) break;
      for (const other of c.slice(1)) queue.push({ start: other, from: n });
      n = c[0];
    }
    runs.push({ from: r.from, nodes });
  }
  return runs;
}

function stepLabel(n) { return n.kind === "seed" ? "seed" : `step ${n.depth}`; }
const simOf = (n) => (n && n.scores && !n.scores.fake && n.scores.similarity != null ? n.scores.similarity : null);  // fake scorer: not a measurement

// ---------- the lock: measured from the images ----------
// Each image is measured once (drawn small on a canvas, same origin) and the measurement is kept
// in memory and in localStorage, so the 15 s refresh and the next visit do not measure again.
const LAB_W = 24, LAB_H = 18, LAB_KEY = "tgi_lab_v2";
const labCache = new Map();    // node id -> Uint8Array(LAB_W*LAB_H*3): L*2.55, a+128, b+128
const labPending = new Map();  // node id -> Promise
try {
  localStorage.removeItem("tgi_lab_v1");  // measured from the full images; v2 measures the 96px copy
  const stored = JSON.parse(localStorage.getItem(LAB_KEY) || "{}");
  for (const [id, b64] of Object.entries(stored)) labCache.set(id, Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));
} catch (e) { /* no stored measurements */ }
let labSaveTimer = 0;
function saveLabs() {
  clearTimeout(labSaveTimer);
  labSaveTimer = setTimeout(() => {
    const o = {};
    for (const [id, a] of labCache) o[id] = btoa(String.fromCharCode(...a));
    try { localStorage.setItem(LAB_KEY, JSON.stringify(o)); } catch (e) { /* full: keep it in memory */ }
  }, 500);
}
function toLab(rgba) {
  const out = new Uint8Array(LAB_W * LAB_H * 3);
  const lin = (c) => { c /= 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
  const f = (t) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  for (let i = 0, j = 0; i < rgba.length; i += 4, j += 3) {
    const r = lin(rgba[i]), g = lin(rgba[i + 1]), b = lin(rgba[i + 2]);
    const x = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047);
    const y = f(0.2126 * r + 0.7152 * g + 0.0722 * b);
    const z = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883);
    out[j] = Math.round((116 * y - 16) * 2.55);
    out[j + 1] = Math.max(0, Math.min(255, Math.round(500 * (x - y) + 128)));
    out[j + 2] = Math.max(0, Math.min(255, Math.round(200 * (y - z) + 128)));
  }
  return out;
}
function measureImage(n) {
  if (labCache.has(n.id)) return Promise.resolve(labCache.get(n.id));
  if (labPending.has(n.id)) return labPending.get(n.id);
  const p = (async () => {
    const img = new Image();
    img.src = withToken(`${n.url}?w=96`);  // a 96px copy from the server, not the full image
    await img.decode();
    // two steps down (to 96x72, then 24x18), so every pixel of the image counts
    const mid = document.createElement("canvas"); mid.width = LAB_W * 4; mid.height = LAB_H * 4;
    const mc = mid.getContext("2d"); mc.imageSmoothingQuality = "high"; mc.drawImage(img, 0, 0, mid.width, mid.height);
    const small = document.createElement("canvas"); small.width = LAB_W; small.height = LAB_H;
    const sc = small.getContext("2d", { willReadFrequently: true }); sc.imageSmoothingQuality = "high";
    sc.drawImage(mid, 0, 0, LAB_W, LAB_H);
    const lab = toLab(sc.getImageData(0, 0, LAB_W, LAB_H).data);
    labCache.set(n.id, lab);
    saveLabs();
    return lab;
  })().catch(() => null).finally(() => labPending.delete(n.id));
  labPending.set(n.id, p);
  return p;
}
// mean ΔE76 between two measured images
function labDist(a, b) {
  let sum = 0;
  for (let i = 0; i < a.length; i += 3) {
    const dl = (a[i] - b[i]) / 2.55, da = a[i + 1] - b[i + 1], db = a[i + 2] - b[i + 2];
    sum += Math.sqrt(dl * dl + da * da + db * db);
  }
  return sum / (a.length / 3);
}

// Runs where SigLIP 2 holds (each step >= LOCK_SIM to the one before, LOCK_DIPS dips allowed,
// never at the end) and that are long enough: [a, b] index pairs. Only these images get measured.
function simRuns(nodes) {
  const ok = (i) => nodes[i].kind !== "seed" && simOf(nodes[i]) != null && simOf(nodes[i]) >= LOCK_SIM;
  const out = [];
  for (let a = 0; a < nodes.length; a++) {
    if (nodes[a].kind === "seed") continue;
    let dips = 0, b = a;
    for (let i = a + 1; i < nodes.length; i++) {
      if (simOf(nodes[i]) == null) break;
      if (!ok(i) && ++dips > LOCK_DIPS) break;
      if (ok(i)) b = i;
    }
    if (b - a + 1 >= LOCK_MIN_STEPS) out.push([a, b]);
  }
  return out;
}
function lockCandidates(nodes) {
  const want = new Set();
  for (const [a, b] of simRuns(nodes)) for (let i = a; i <= b; i++) want.add(nodes[i]);
  return [...want];
}

// Lock runs inside one line of descent: [startIndex, endIndex] pairs, inclusive. The longest
// run that passes both tests is taken first, then the parts before and after it are searched.
// Images not measured yet cannot be part of a band (no band until the measurement says so).
function findLocks(nodes) {
  const n = nodes.length;
  const labs = nodes.map((x) => labCache.get(x.id) || null);
  const ok = (i) => simOf(nodes[i]) != null && simOf(nodes[i]) >= LOCK_SIM;
  const dist = new Map();
  const d = (i, j) => { const k = i * n + j; if (!dist.has(k)) dist.set(k, labDist(labs[i], labs[j])); return dist.get(k); };
  const search = (lo, hi) => {
    let best = null;
    for (let a = Math.max(lo, 0); a <= hi; a++) {
      if (nodes[a].kind === "seed" || !labs[a]) continue;
      let dips = 0, end = -1;
      for (let b = a + 1; b <= hi; b++) {
        if (!labs[b] || simOf(nodes[b]) == null) break;
        let close = true;
        for (let j = a; j < b && close; j++) close = d(j, b) <= LOCK_DE;
        if (!close) break;
        if (!ok(b) && ++dips > LOCK_DIPS) break;
        if (ok(b)) end = b;  // a run never ends on a dip
      }
      if (end >= 0 && end - a + 1 >= LOCK_MIN_STEPS && (!best || end - a > best[1] - best[0])) best = [a, end];
    }
    if (!best) return [];
    return [...search(lo, best[0] - 1), best, ...search(best[1] + 1, hi)];
  };
  return search(0, n - 1);
}

// Measure what a chain's locks need, then redraw that chain if its bands changed.
async function measureLocks(chainId) {
  const ix = index.get(chainId);
  if (!ix) return;
  const todo = ix.runs.flatMap((r) => lockCandidates(r.nodes)).filter((x) => !labCache.has(x.id));
  if (!todo.length) return;
  for (let i = 0; i < todo.length; i += 3) await Promise.all(todo.slice(i, i + 3).map(measureImage));
  const now = index.get(chainId);
  if (!now) return;
  const fresh = now.runs.map((r) => findLocks(r.nodes));
  if (JSON.stringify(fresh) !== JSON.stringify(now.locks)) rerenderChain(chainId);
}

// The step where the chain turned: the largest single drop in similarity to the seed.
// Numbers from the fake scorer (scores.fake, demo/dev only) are not measurements: they never make
// a turn or a point on the ruler.
const seedSimOf = (n) => (n && n.scores && !n.scores.fake && n.scores.to_seed != null ? n.scores.to_seed : null);
function findTurn(chain) {
  const byId = new Map(chain.nodes.map((n) => [n.id, n]));
  const drops = chain.nodes.filter((n) => n.kind !== "seed" && n.depth > 1 && seedSimOf(n) != null && seedSimOf(byId.get(n.parent)) != null)
    .map((n) => ({ id: n.id, drop: seedSimOf(byId.get(n.parent)) - seedSimOf(n) }));
  if (drops.length < TURN_MIN_SCORED) return null;
  const best = drops.reduce((a, b) => (b.drop > a.drop ? b : a));
  return best.drop > 0 ? best.id : null;
}

// Every step has an address: /chains#<chain>-<depth> on the main thread, and
// /chains#<chain>-<depth>-<node> on a branch (depth alone is not unique there).
function buildIndex(chain, kids, runs) {
  const nextOf = new Map(), addrOf = new Map(), runOf = new Map();
  runs.forEach((r, ri) => r.nodes.forEach((n, i) => {
    runOf.set(n.id, ri);
    if (i + 1 < r.nodes.length) nextOf.set(n.id, r.nodes[i + 1]);
    const addr = ri === 0 ? `${chain.id}-${n.depth}` : `${chain.id}-${n.depth}-${n.id}`;
    addrOf.set(n.id, addr);
    byAddr.set(addr, { chainId: chain.id, nodeId: n.id });
    byAddr.set(n.id, { chainId: chain.id, nodeId: n.id });
  }));
  // what the thread folds and marks, decided once, so the thread and the ruler agree
  const locks = runs.map((r) => findLocks(r.nodes));
  const turnId = findTurn(chain);
  index.set(chain.id, { chain, kids, runs, nextOf, addrOf, runOf, locks, turnId });
}

function threadLine(chain, n, isEnd, turnId) {
  const sim = simOf(n);
  const addr = index.get(chain.id).addrOf.get(n.id);
  const seed = n.kind === "seed";
  const img = el("button", { class: "thumb", type: "button", "aria-label": `Open ${seed ? "the seed image" : "step " + n.depth}`,
                 onclick: (e) => openDetail(chain, n, e.currentTarget.querySelector("img")) },
    el("img", { src: withToken(n.url), loading: "lazy", alt: words(n) }));
  const turn = n.id === turnId;
  return el("li", { class: `tline ${n.kind}${isEnd ? " end" : ""}${n.hidden ? " is-hidden" : ""}${turn ? " turn" : ""}`,
                    id: `step-${n.id}`, "data-depth": n.depth, "data-sim": sim != null ? sim : null, "data-addr": addr },
    el("p", { class: "meta" }, el("a", { class: "addr", href: `#${addr}`,
        onclick: (e) => { e.preventDefault(); openDetail(chain, n, img.querySelector("img")); } }, stepLabel(n)),
      sim != null ? el("span", {}, " · ", el("span", { class: "num" }, sim.toFixed(2))) : null,
      turn ? el("span", { class: "visually-hidden" }, ", the step that moved furthest from the seed") : null),
    // the seed has no words: only the image, with a one-line label (the chain's note, if any)
    seed ? null : el("p", { class: "words" }, n.prompt),
    el("div", { class: "pic" }, img,
      seed ? el("p", { class: "seed-label" }, n.note || "the seed image, which nobody described") : null),
    ADMIN && !seed ? el("div", { class: "admin" },
      el("button", { class: "small quiet", type: "button", onclick: () => setHidden(chain, n, !n.hidden) },
        n.hidden ? "Show again" : "Hide")) : null);
}

// A lock band: N steps in which the image barely changed, set like a printed run. The range in
// mono, the first and the last words whole at reading size, the images as a deck at the size of
// one step's image; a hairline bracket at the left spans the band, and stays when it is opened,
// with the N lines indented under it.
function lockBand(chain, nodes, isEnd, turnId) {
  const first = nodes[0], last = nodes[nodes.length - 1];
  const key = first.id;
  const listId = `lock-${first.id}`;
  const open = expandedLocks.has(key);
  // what was measured, stated as measured: the lowest SigLIP 2 value inside the band (the
  // first step's value is to an image outside it), any dip, and the widest colour difference
  const inside = nodes.slice(1).map(simOf).filter((x) => x != null);
  const held = inside.filter((x) => x >= LOCK_SIM), dips = inside.filter((x) => x < LOCK_SIM);
  const lo = held.length ? Math.min(...held) : LOCK_SIM;
  let widest = 0;
  nodes.forEach((a, i) => nodes.slice(0, i).forEach((b) => {
    const la = labCache.get(a.id), lb = labCache.get(b.id);
    if (la && lb) widest = Math.max(widest, labDist(la, lb));
  }));
  const inner = el("ol", { class: "thread lock-steps", id: listId, hidden: open ? null : "" },
    nodes.map((n) => threadLine(chain, n, isEnd && n === last, turnId)));
  const deckImgs = nodes.length > 7 ? nodes.filter((_, i) => i % Math.ceil(nodes.length / 7) === 0 || i === nodes.length - 1) : nodes;
  const label = (now) => (now ? `Fold the ${nodes.length} steps` : `Read all ${nodes.length} steps`);
  const toggle = el("button", { class: "link lock-toggle", type: "button", "aria-expanded": String(open), "aria-controls": listId,
    // Only the reader's own click (or key) moves the deck; a band opened for them (an address,
    // a tick on the ruler) opens at once, because the movement they asked for is the scroll.
    onclick: (e) => setBandOpen(band, toggle.getAttribute("aria-expanded") !== "true", e.isTrusted) }, label(open));
  const band = el("li", { class: `tline lock${open ? " is-open" : ""}${isEnd ? " end" : ""}`, id: `lock-band-${first.id}`,
                          "data-from": first.depth, "data-to": last.depth, "data-steps": nodes.length },
    el("p", { class: "meta" }, el("span", { class: "range" }, `steps ${first.depth}–${last.depth}`),
      el("span", { class: "lock-measure" }, `${nodes.length} steps, nearly the same picture (colour and layout within ΔE ${Math.ceil(widest)}; `
        + `SigLIP 2 ≥${lo.toFixed(2)} to the image before${dips.length ? `, once ${dips[0].toFixed(2)}` : ""})`)),
    el("div", { class: "lock-summary" },
      el("p", { class: "lock-label" }, stepLabel(first)),
      el("p", { class: "words" }, first.prompt),
      el("p", { class: "lock-gap", "aria-hidden": "true" }, "⋮"),
      el("p", { class: "lock-label" }, stepLabel(last)),
      el("p", { class: "words" }, last.prompt)),
    el("div", { class: "pic deck", "aria-hidden": "true", style: `--n:${deckImgs.length}` },
      deckImgs.map((n, i) => el("img", { src: withToken(n.url), alt: "", style: `--i:${i}`, "data-node": n.id }))),
    toggle,
    inner);
  band.lockKey = key;
  band.lockLabel = label;
  return band;
}

// Open or fold a lock band. The band's head never moves on screen: whatever the change does to
// the page below it, the scroll is corrected by the same amount in the same frame.
// Opening deals the deck: each card is carried to a line (MOTION.hand on the arrive curve,
// a stagger of 40 ms), then the steps' words come to rest (MOTION.settle) once the cards have
// mostly landed. Folding is the reverse and shorter (MOTION.settle): the lines' images on screen
// are carried back into the deck, as a deck is put down, not rewound. Text never scales.
const DECK_STAGGER = 0.04, DECK_MOVED = 8;
function setBandOpen(band, now, animate = false) {
  const toggle = band.querySelector(":scope > .lock-toggle"), inner = band.querySelector(":scope > .lock-steps");
  if (!toggle || !inner) return;
  const m = animate ? motion() : null;
  // card i of the deck is dealt to line i of the band (a lock's pictures are nearly the same, so
  // the deck reads as the first lines' images stacked)
  const cards = [...band.querySelectorAll(":scope > .deck img")].slice(0, DECK_MOVED);
  const lines = [...inner.children];
  const lineImg = (card) => lines[cards.indexOf(card)]?.querySelector(":scope > .pic img");
  const onScreen = (r) => r && r.width && r.bottom > 0 && r.top < innerHeight;
  // where each card is now: in the deck (opening) or as its line's image (folding)
  const before = m ? cards.map((c) => { const r = (now ? c : lineImg(c))?.getBoundingClientRect(); return onScreen(r) ? r : null; }) : [];
  const headTop = band.getBoundingClientRect().top;
  // The browser's own scroll anchoring would pick a line inside the band (it vanishes on open)
  // and move the page a frame later; the correction below is the only one, so it is held off.
  const root = document.scrollingElement;
  root.style.overflowAnchor = "none";
  requestAnimationFrame(() => requestAnimationFrame(() => { root.style.overflowAnchor = ""; }));
  toggle.setAttribute("aria-expanded", String(now));
  inner.hidden = !now;
  band.classList.toggle("is-open", now);
  toggle.textContent = band.lockLabel(now);
  if (now) expandedLocks.add(band.lockKey); else expandedLocks.delete(band.lockKey);
  const dy = band.getBoundingClientRect().top - headTop;
  if (Math.abs(dy) >= 0.5) window.scrollBy(0, dy);
  if (!m) return;
  if (now) {
    const moved = new Set();
    cards.forEach((c, i) => {
      const img = lineImg(c);
      if (!img || !before[i]) return;
      const after = img.getBoundingClientRect();
      if (after.top > innerHeight) return;  // its line is below the screen: it is simply there
      img.loading = "eager";
      flipFrom(img, before[i], { duration: MOTION.hand, delay: i * DECK_STAGGER, ease: ease("arrive") });
      moved.add(img.closest(".pic"));
    });
    // everything else in the lines (the words, the numbers, the images not carried) comes to rest
    const rest = [...inner.querySelectorAll(":scope > .tline > *")].filter((x) => !moved.has(x));
    settleIn(rest, { delay: 0.6 * MOTION.hand });
  } else {
    cards.forEach((c, i) => {
      if (before[i]) flipFrom(c, before[i], { duration: MOTION.settle, ease: ease("arrive") });
    });
    settleIn([band.querySelector(":scope > .lock-summary")]);
  }
}

function threadItems(chain, run, locks, turnId) {
  const nodes = run.nodes, last = nodes[nodes.length - 1];
  const items = [];
  let i = 0;
  for (const [a, b] of locks) {
    for (; i < a; i++) items.push(threadLine(chain, nodes[i], nodes[i] === last, turnId));
    items.push(lockBand(chain, nodes.slice(a, b + 1), nodes[b] === last, turnId));
    i = b + 1;
  }
  for (; i < nodes.length; i++) items.push(threadLine(chain, nodes[i], nodes[i] === last, turnId));
  return items;
}

function renderThread(chain, kids, seed) {
  const { runs, locks, turnId } = index.get(chain.id);
  const open = chain.status === "open";
  return el("div", { class: "thread-view" }, runs.map((run, i) => {
    const last = run.nodes[run.nodes.length - 1];
    const list = el("ol", { class: "thread" },
      threadItems(chain, run, locks[i], turnId),
      open && !last.hidden ? el("li", { class: "tline waiting-line" },
        el("p", { class: "meta" }, `step ${last.depth + 1}`),
        // the next person is absent: said in words, never drawn as an empty slot (DIRECTION §11)
        el("p", { class: "words next-words" }, "Given to whoever comes next.")) : null);
    if (i === 0) return list;
    return el("section", { class: "thread-branch", "aria-label": `Branch from ${stepLabel(run.from)}`, "data-run": i },
      el("p", { class: "branch-head" },
        el("img", { src: withToken(run.from.url), loading: "lazy", alt: "" }),
        el("span", {}, `Branch from ${stepLabel(run.from)}: a second person was given the same image.`)),
      list);
  }));
}

// ---------- the ruler ----------
// The chain's drift as one quiet instrument in the margin: a line drawn down the steps, top to
// bottom (y = depth), its distance from the baseline the distance of that step's image from the
// seed (1 - to_seed, SigLIP 2) on one scale for all chains. A bracket marks a folded run (lock), a notch the turn,
// a short ink rule the step being read. Branches get their own column of ticks. On a phone the
// same ruler lies down: a strip of upright ticks under the chain's title (main line only).
const SVGNS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
}
const distOf = (n) => (n.kind === "seed" ? 0 : seedSimOf(n) != null ? Math.max(0, 1 - seedSimOf(n)) : null);

function ruler(chain) {
  const { runs, locks, turnId } = index.get(chain.id);
  const maxDepth = Math.max(1, ...runs.flatMap((r) => r.nodes.map((n) => n.depth)));
  const cols = runs.length, gap = cols > 1 ? 8 : 0;
  const colW = (RULER_W - gap * (cols - 1)) / cols;
  const x0 = (ri) => ri * (colW + gap);
  const len = (d) => Math.max(1.5, Math.min(1, d / RULER_MAX) * colW);
  const turn = chain.nodes.find((n) => n.id === turnId);

  // upright: x in px, y in steps (the svg is stretched to the height CSS gives it).
  // Drawn, not ticked: one hairline joins the ends of where the ticks would be (the coastline of
  // drift); short ticks only where something is to be found: the seed and the turn (the stretch
  // into the turn is drawn in ink). The bracket marks a folded run, the r-now rule the reader.
  const v = svgEl("svg", { class: "ruler-v", viewBox: `-14 -0.5 ${RULER_W + 14} ${maxDepth + 1}`, preserveAspectRatio: "none", "aria-hidden": "true" });
  const pt = (n, x) => { const d = distOf(n); return d == null ? null : [x + len(d), n.depth]; };
  v.append(svgEl("line", { class: "r-tick r-seed", x1: x0(0), x2: x0(0) + 6, y1: 0, y2: 0 }));
  runs.forEach((r, ri) => {
    const x = x0(ri);
    const top = r.from ? r.from.depth : 0, bottom = r.nodes[r.nodes.length - 1].depth;
    v.append(svgEl("line", { class: "r-base", x1: x, x2: x, y1: top, y2: bottom }));
    if (r.from) v.append(svgEl("line", { class: "r-base", x1: x0(runs.findIndex((q) => q.nodes.includes(r.from))), x2: x, y1: top, y2: top }));
    const seq = (r.from ? [r.from] : []).concat(r.nodes);
    let seg = [];
    const flush = () => { if (seg.length > 1) v.append(svgEl("polyline", { class: "r-drift", points: seg.map((q) => q.join(",")).join(" ") })); seg = []; };
    seq.forEach((n, i) => {
      const q = n.kind === "seed" ? [x, n.depth] : pt(n, x);
      if (!q) { flush(); return; }
      seg.push(q);
      if (n.id === turnId && i > 0) {
        const prev = seq[i - 1].kind === "seed" ? [x, seq[i - 1].depth] : pt(seq[i - 1], x);
        if (prev) v.append(svgEl("polyline", { class: "r-drift is-turn", points: `${prev.join(",")} ${q.join(",")}` }));
        v.append(svgEl("line", { class: "r-tick is-turn", x1: x, x2: x + 6, y1: n.depth, y2: n.depth }));
      }
    });
    flush();
    for (const [a, b] of locks[ri]) {
      const y1 = r.nodes[a].depth - 0.35, y2 = r.nodes[b].depth + 0.35, bx = x - (ri ? 4 : 9);
      v.append(svgEl("path", { class: "r-lock", d: `M${bx + 4} ${y1} H${bx} V${y2} H${bx + 4}` }));
    }
  });
  const box = el("div", { class: "ruler", style: `--steps:${maxDepth}` }, v);
  const yPct = (depth) => `${((depth + 0.5) / (maxDepth + 1)) * 100}%`;
  if (turn) box.append(el("span", { class: "r-notch", style: `top:${yPct(turn.depth)};left:${14 + x0(runs.findIndex((q) => q.nodes.includes(turn)))}px` }));
  box.append(el("span", { class: "r-now", hidden: "" }));
  // The ruler is also the chain's table of contents: every tick is a link to its step.
  const rowPct = 100 / (maxDepth + 1);
  box.append(el("ol", { class: "r-links", "aria-label": `Steps of ${chain.title}` },
    runs.flatMap((r, ri) => r.nodes.map((n) => el("li", {}, rulerLink(chain, n, locks[ri], r.nodes,
      `top:${n.depth * rowPct}%;height:${rowPct}%;left:${14 + x0(ri)}px;width:${colW}px`))))));

  // lying down, for the phone band: main line only, x in steps, y in px (0 = baseline at the bottom)
  const H = 12, main = runs[0];
  const h = svgEl("svg", { class: "ruler-h", viewBox: `-0.5 ${-H} ${maxDepth + 1} ${H + 1}`, preserveAspectRatio: "none", "aria-hidden": "true" });
  h.append(svgEl("line", { class: "r-base", x1: 0, x2: main.nodes[main.nodes.length - 1].depth, y1: 0, y2: 0 }));
  const hy = (n) => { const d = distOf(n); return d == null ? null : -Math.max(1, Math.min(1, d / RULER_MAX) * H); };
  let hseg = [];
  const hflush = () => { if (hseg.length > 1) h.append(svgEl("polyline", { class: "r-drift", points: hseg.join(" ") })); hseg = []; };
  main.nodes.forEach((n, i) => {
    const y = n.kind === "seed" ? 0 : hy(n);
    if (y == null) { hflush(); return; }
    hseg.push(`${n.depth},${y}`);
    if (n.id === turnId && i > 0) {
      const p0 = main.nodes[i - 1], y0 = p0.kind === "seed" ? 0 : hy(p0);
      if (y0 != null) h.append(svgEl("polyline", { class: "r-drift is-turn", points: `${p0.depth},${y0} ${n.depth},${y}` }));
      h.append(svgEl("line", { class: "r-tick is-turn", x1: n.depth, x2: n.depth, y1: 0, y2: -3 }));
    }
  });
  hflush();
  for (const [a, b] of locks[0]) h.append(svgEl("line", { class: "r-lock", x1: main.nodes[a].depth - 0.3, x2: main.nodes[b].depth + 0.3, y1: 0.8, y2: 0.8 }));
  const strip = el("div", { class: "ruler-strip", style: `--steps:${maxDepth}` }, h, el("span", { class: "r-now", hidden: "" }),
    el("ol", { class: "r-links", "aria-label": `Steps of ${chain.title}` },
      main.nodes.map((n) => el("li", {}, rulerLink(chain, n, locks[0], main.nodes, `left:${n.depth * rowPct}%;width:${rowPct}%`)))));

  const measured = chain.nodes.some((n) => n.kind !== "seed" && seedSimOf(n) != null);
  return el("figure", { class: "ruler-fig" + (cols > 1 ? " branched" : "") + (measured ? "" : " unmeasured") },
    box, strip,
    el("figcaption", { class: "ruler-legend" },
      measured ? "distance from the seed, SigLIP 2" : "not measured yet",
      el("span", { class: "legend-2" }, "the number on a line: similarity to the image before")));
}

// One tick as a link: its href is the step's address (open it in a new tab and the step opens),
// a click lands on the step in the thread, opening the band it is folded into.
function rulerLink(chain, n, locks, nodes, style) {
  const ix = index.get(chain.id);
  const addr = ix.addrOf.get(n.id);
  const ts = seedSimOf(n);
  const i = nodes.indexOf(n);
  const band = locks.find(([a, b]) => i >= a && i <= b);
  const label = n.kind === "seed" ? "the seed"
    : `${stepLabel(n)}${ts != null ? `, ${ts.toFixed(2)} similarity to the seed` : ""}`
      + `${n.id === ix.turnId ? ", the turn" : ""}${band ? `, in steps ${nodes[band[0]].depth}–${nodes[band[1]].depth}` : ""}`;
  return el("a", { class: "r-link", href: `#${addr}`, style, "aria-label": label, title: label, "data-node": n.id,
    onclick: (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;  // new tab: the address
      e.preventDefault();
      revealStep(n.id, true);
    } });
}

// Mark the step being read on the chain's ruler: a short ink rule just beyond the end of that
// step's tick (on the phone strip, just above it). Called with the node id of the line in view;
// the interaction layer decides which line that is (null hides the mark).
function markRuler(chainId, nodeId) {
  const sec = document.getElementById(`chain-${chainId}`);
  const ix = index.get(chainId);
  if (!sec || !ix) return;
  const ri = nodeId ? ix.runOf.get(nodeId) : null;
  const n = ri != null ? ix.chain.nodes.find((x) => x.id === nodeId) : null;
  const maxDepth = Math.max(1, ...ix.runs.flatMap((r) => r.nodes.map((x) => x.depth)));
  const cols = ix.runs.length, gap = cols > 1 ? 8 : 0, colW = (RULER_W - gap * (cols - 1)) / cols;
  const d = n ? distOf(n) : null;
  const frac = d == null ? 0 : Math.min(1, d / RULER_MAX);
  for (const m of sec.querySelectorAll(".r-now")) {
    m.hidden = !n;
    if (!n) continue;
    const pos = `${((n.depth + 0.5) / (maxDepth + 1)) * 100}%`;
    if (m.parentElement.classList.contains("ruler-strip")) { m.style.left = pos; m.style.bottom = `${Math.max(1, frac * 12) + 2}px`; }
    else { m.style.top = pos; m.style.left = `${14 + ri * (colW + gap) + Math.max(1.5, frac * colW) + 3}px`; }
  }
}

// The reading position: the line that crosses a thin band at 40% of the viewport height, seen
// by an IntersectionObserver (no layout read on scroll). A line folded into a closed band is not
// displayed and so never crosses; the band does.
let lineObserver = null;
const crossing = new Map();  // chain id -> Set of line elements now crossing the band
function observeLines() {
  if (!("IntersectionObserver" in window)) return;
  if (!lineObserver) {
    lineObserver = new IntersectionObserver((entries) => {
      const touched = new Set();
      for (const e of entries) {
        const sec = e.target.closest("section.chain");
        if (!sec) continue;
        const id = sec.id.slice(6);
        if (!crossing.has(id)) crossing.set(id, new Set());
        if (e.isIntersecting) crossing.get(id).add(e.target); else crossing.get(id).delete(e.target);
        touched.add(id);
      }
      for (const id of touched) {
        // the innermost line wins (an open band contains its lines); keep the mark between lines
        const hit = [...crossing.get(id)].filter((li) => li.isConnected).sort((a, b) => (a.contains(b) ? 1 : b.contains(a) ? -1 : 0))[0];
        if (hit) markRuler(id, hit.id.replace(/^(step|lock-band)-/, ""));
      }
    }, { rootMargin: "-40% 0px -59% 0px" });
  }
  lineObserver.disconnect();
  crossing.clear();
  for (const li of document.querySelectorAll("section.chain .tline[id]")) lineObserver.observe(li);
}

// The newest end of the chain (the leaf added last), for the "go to the current end" link.
function newestEnd(chain, kids) {
  const leaves = chain.nodes.filter((n) => !(kids[n.id] || []).length);
  return leaves.reduce((a, b) => (b.created_at > a.created_at ? b : a), leaves[0]);
}

function renderChain(chain) {
  const kids = childrenMap(chain.nodes);
  const seed = chain.nodes.find((n) => n.id === chain.seed);
  if (seed) buildIndex(chain, kids, threadRuns(kids, seed));
  const end = seed ? newestEnd(chain, kids) : null;
  const steps = chain.nodes.filter((n) => n.kind !== "seed").length;
  const ends = chain.leaves;
  const facts = [`${steps} ${steps === 1 ? "step" : "steps"}`];
  if (ends > 1) facts.push(`split into ${ends} branches`);
  facts.push(chain.status === "open" ? "open" : "closed");
  return el("section", { class: `chain${chain.status === "closed" ? " closed" : ""}`, id: `chain-${chain.id}` },
    el("div", { class: "chain-head" },
      el("div", { class: "head-inner" },
        seed ? el("img", { class: "seed-pin", src: withToken(seed.url), alt: "The seed image of this chain", loading: "lazy" }) : null,
        el("div", {},
          el("h2", {}, chain.title),
          el("p", {}, facts.join(", ")),
          end && end.kind !== "seed" ? el("p", { class: "to-end" }, el("a", { href: `#step-${end.id}`,
            onclick: (e) => { e.preventDefault(); revealStep(end.id, true); } }, "go to the current end")) : null),
        seed ? ruler(chain) : null,
        ADMIN ? adminChainControls(chain) : null)),
    seed ? renderThread(chain, kids, seed) : null);
}

// ---------- one step, as an address ----------
// The detail shows the image the writer was given and the image their words made, at the
// same size, with the words, whole, beneath. Previous / next walk along the chain (buttons
// and the arrow keys). Opening a step puts its address in the URL; Back closes it again.
let detailState = null;   // { chainId, nodeId, pushed }

function stepNeighbours(chainId, nodeId) {
  const ix = index.get(chainId);
  const n = ix.chain.nodes.find((x) => x.id === nodeId);
  const prev = n && n.parent ? ix.chain.nodes.find((x) => x.id === n.parent) : null;
  const next = ix.nextOf.get(nodeId) || null;
  // other people who were given this same image: the first step of each branch from here
  const cont = next ? next.id : null;
  const others = (ix.kids[nodeId] || []).filter((c) => c.id !== cont);
  return { ix, n, prev, next, others };
}

function detailFigure(node, caption, cls) {
  return el("figure", { class: `d-fig ${cls}`, "data-node": node.id },
    el("img", { src: withToken(node.url), alt: cls === "d-before" ? `The image before: ${words(node)}` : words(node) }),
    el("figcaption", {}, caption));
}

function renderDetail(chainId, nodeId) {
  const { ix, n, prev, next, others } = stepNeighbours(chainId, nodeId);
  const chain = ix.chain;
  const d = document.getElementById("detail");
  const s = n.scores;
  const addr = ix.addrOf.get(n.id);
  const seed = n.kind === "seed";
  const go = (x) => () => showStep(chainId, x.id, { replace: true });
  const prevBtn = el("button", { class: "link d-prev", type: "button", disabled: prev ? null : "",
    "aria-label": prev ? `Previous: ${stepLabel(prev)}` : "No previous step", onclick: prev ? go(prev) : null },
    "← ", prev ? stepLabel(prev) : "");
  const nextBtn = el("button", { class: "link d-next", type: "button", disabled: next ? null : "",
    "aria-label": next ? `Next: ${stepLabel(next)}` : "No next step", onclick: next ? go(next) : null },
    next ? stepLabel(next) : (chain.status === "open" ? "given to whoever comes next" : "the chain ends here"), next ? " →" : "");
  const nWords = seed ? 0 : n.prompt.trim().split(/\s+/).length;
  d.replaceChildren(
    el("div", { class: "detail-bar" },
      // focus lands here when a step opens, so nothing carries a focus ring until the reader moves
      el("p", { class: "where", tabindex: "-1", autofocus: "" }, el("span", {}, chain.title), " · ", el("span", { class: "d-step" }, stepLabel(n)),
        el("a", { class: "d-addr", href: `#${addr}` }, `#${addr}`)),
      el("nav", { class: "d-nav", "aria-label": "Along the chain" }, prevBtn, nextBtn,
        el("button", { class: "link detail-close", type: "button", onclick: () => d.close() }, "Close"))),
    // in the order of the act: the image this person was given, the words they wrote, the image
    // their words made
    el("div", { class: `detail-body${seed ? " is-seed" : ""}${nWords > 60 ? " long" : ""}` },
      prev ? detailFigure(prev, prev.kind === "seed" ? "the seed image, which this person was given"
                                                     : `${stepLabel(prev)}, the image this person was given`, "d-before") : null,
      el("div", { class: "d-text" },
        seed
          ? el("blockquote", { class: "seed-note" }, n.note || "The seed image. Nobody described it; the chain starts here.")
          : el("blockquote", { class: "d-words" }, n.prompt),
        el("p", { class: "d-meta" },
          s && !s.fake && s.similarity != null ? el("span", {}, el("span", { class: "rating-value" }, s.similarity.toFixed(2)),
            "image-to-image similarity to the image before, SigLIP 2") : null,
          seedSimOf(n) != null ? el("span", {}, el("span", { class: "num" }, seedSimOf(n).toFixed(2)), "similarity to the seed") : null,
          el("span", {}, fmtTime(n.created_at)),
          ADMIN && n.drafts_made != null ? el("span", {}, `${n.drafts_made} ${n.drafts_made === 1 ? "try" : "tries"}, ${Math.max(1, Math.round(n.seconds_spent / 60))} min`) : null),
        others.length ? el("p", { class: "d-branches" }, "This image was also given to ",
          others.length === 1 ? "another person: " : `${others.length} other people: `,
          others.map((o, i) => [i ? ", " : "", el("a", { href: `#${ix.addrOf.get(o.id)}`,
            onclick: (e) => { e.preventDefault(); showStep(chainId, o.id, { replace: true }); } }, `${stepLabel(o)} on a branch`)]), ".") : null),
      detailFigure(n, seed ? "the seed image" : `${stepLabel(n)}, made from these words alone`, "d-after")));
  detailState = { ...(detailState || {}), chainId, nodeId };
  return d;
}

// Open (or move to) a step. `replace` swaps the address in place (walking along the chain);
// otherwise the address is pushed, so Back closes the step.
function showStep(chainId, nodeId, { replace = false, push = true, fromImg = null, fromHistory = false } = {}) {
  if (!index.has(chainId)) return;
  const ix = index.get(chainId);
  const addr = ix.addrOf.get(nodeId);
  const wasOpen = document.getElementById("detail").open;
  const from = fromImg && fromImg.getBoundingClientRect();
  // Opened by Forward: the entry before this one is the thread, so closing can go Back to it.
  if (!wasOpen) detailState = { pushed: fromHistory, returnHash: location.hash };
  const walked = wasOpen && replace ? walkFrom(document.getElementById("detail")) : null;
  // the control used to walk, read before the old one is replaced
  const used = document.activeElement && document.activeElement.classList;
  const want = used && used.contains("d-prev") ? ".d-prev" : used && used.contains("d-next") ? ".d-next" : null;
  const d = renderDetail(chainId, nodeId);
  if (addr && location.hash !== `#${addr}`) {
    if (replace || !push) history.replaceState({ step: addr }, "", `#${addr}`);
    else { history.pushState({ step: addr }, "", `#${addr}`); detailState.pushed = true; }
  }
  if (!wasOpen) d.showModal();
  if (wasOpen && replace) {
    // keep focus on the control that was used, so the walk can continue from the keyboard
    const target = (want && d.querySelector(`${want}:not([disabled])`)) || d.querySelector(".d-nav button:not([disabled])");
    target.focus();
  }
  if (walked) walkTo(d, walked);
  // Grow the image out of the thumbnail that was clicked.
  const big = d.querySelector(".d-after img");
  if (from) flipFrom(big, from, { duration: MOTION.settle, ease: ease("arrive") });
  // The rest of the step comes up quickly around it. The flying image is left out of the fade:
  // fading the whole body hid it for its first frames (round 2 frame check: 2 blank frames).
  if (!wasOpen) {
    const body = d.querySelector(".detail-body");
    const rest = from ? [...body.children].flatMap((c) => (c.classList.contains("d-after") ? [...c.children].filter((x) => x !== big) : [c])) : [body];
    settleIn(rest, { duration: MOTION.quick });
  }
}

// Walking along the chain is the handing itself: the image step N made is the image step N+1
// was given. So on → that image is carried from the right ("made") to the left ("given"), on ←
// the given image goes back to being the one made; any image shown before and after the walk
// is carried, by node, from where it was. The words cross-fade (MOTION.settle); the image that
// is new arrives (arriveImage) after the words, in the order of the act. Where the step is
// stacked (a phone) the page goes back to its top, so the carried image rises from below to
// the top: the same handing, turned upright.
function walkFrom(d) {
  const body = d.querySelector(".detail-body");
  if (!body || !motion()) return null;
  const rects = new Map([...body.querySelectorAll(".d-fig")].map((f) => [f.dataset.node, f.querySelector("img").getBoundingClientRect()]));
  const text = body.querySelector(".d-text");
  return { rects, text, textRect: text && text.getBoundingClientRect(), bodyClass: body.className };
}
function walkTo(d, was) {
  const m = motion();
  if (!m) return;
  const body = d.querySelector(".detail-body");
  if (d.scrollTop) d.scrollTop = 0;
  const vh = d.clientHeight;
  const seen = (r) => r && r.width && r.bottom > 0 && r.top < vh;
  for (const fig of body.querySelectorAll(".d-fig")) {
    const img = fig.querySelector("img"), r = was.rects.get(fig.dataset.node);
    if (seen(r)) flipFrom(img, r, HAND);
    else arriveImage(img, { delay: MOTION.settle });
  }
  // the old words leave in place while the new ones come to rest
  if (was.text && was.textRect && was.textRect.width) {
    const r = was.textRect;
    const ghost = el("div", { class: was.bodyClass, "aria-hidden": "true", inert: "",
      style: `position:fixed;left:${r.left}px;top:${r.top}px;width:${r.width}px;display:block;margin:0;padding:0;min-height:0;max-width:none;pointer-events:none;z-index:-1` }, was.text);
    d.append(ghost);
    const a = m.animate(ghost, { opacity: [1, 0] }, { duration: MOTION.settle / 2, ease: ease("cross") });
    a.finished.then(() => ghost.remove(), () => ghost.remove());
  }
  settleIn([body.querySelector(".d-text"), ...body.querySelectorAll(".d-fig figcaption")], { delay: MOTION.settle / 4 });
}

function openDetail(chain, n, fromImg) { showStep(chain.id, n.id, { fromImg }); }

// Scroll the thread to a step, opening its lock band if it is folded inside one.
let revealedId = null;  // the step the reader was last sent to (address, ruler, "current end")
let revealedUntil = 0;  // ... and until when the page may still be scrolling there
function revealStep(nodeId, focus = false) {
  revealedId = nodeId;
  revealedUntil = Date.now() + 2500;
  const line = document.getElementById(`step-${nodeId}`);
  if (!line) return;
  const lockList = line.closest(".lock-steps");
  if (lockList && lockList.hidden) setBandOpen(lockList.closest(".tline.lock"), true);
  line.scrollIntoView({ block: "center", behavior: REDUCED_MOTION ? "auto" : "smooth" });
  if (focus) line.querySelector("button.thumb")?.focus({ preventScroll: true });
}

function stepFromHash() {
  const h = decodeURIComponent(location.hash.slice(1));
  return byAddr.get(h) || null;
}

let closingFromHistory = false;
function onDetailClosed() {
  const st = detailState;
  detailState = null;
  // back in the thread at the step last read
  if (st && st.nodeId) revealStep(st.nodeId, true);
  if (closingFromHistory) { closingFromHistory = false; return; }
  // Closed by the reader: put the address back to what it was before the step was opened.
  if (st && st.pushed) history.back();
  else if (stepFromHash()) history.replaceState(null, "", location.pathname + location.search + (st && st.returnHash && !byAddr.has(st.returnHash.slice(1)) ? st.returnHash : ""));
}

function syncFromHash(e) {
  const d = document.getElementById("detail");
  const hit = stepFromHash();
  if (hit) { showStep(hit.chainId, hit.nodeId, { push: false, fromHistory: !!e }); return; }
  if (d.open) { closingFromHistory = true; d.close(); }
}

function initAddresses() {
  const d = document.getElementById("detail");
  d.addEventListener("close", onDetailClosed);
  d.addEventListener("keydown", (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    if (e.target.closest && e.target.closest("input, textarea, select")) return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      const b = d.querySelector(e.key === "ArrowLeft" ? ".d-prev" : ".d-next");
      if (b && !b.disabled) { e.preventDefault(); b.focus(); b.click(); }
    }
  });
  window.addEventListener("popstate", syncFromHash);
  window.addEventListener("hashchange", () => { if (!stepFromHash() && location.hash.startsWith("#step-")) revealStep(location.hash.slice(6)); });
}

// Keep the reader's place while lines above them change (a band folds after its images were
// measured, a chain grows): note the first line in view and where it sits, then scroll so
// that it, or the band it is now folded into, sits there again.
function lineInView() {
  for (const li of document.querySelectorAll("#chains .tline[id]")) {
    if (li.closest("[hidden]")) continue;
    const r = li.getBoundingClientRect();
    if (r.bottom > 0) return { id: li.id, top: r.top };
  }
  return null;
}
function keepPlace(change) {
  const seen = lineInView();
  const anchor = seen && seen.id, top = seen ? seen.top : 0;
  change();
  if (!anchor) return;
  let now = document.getElementById(anchor);
  if (now && now.closest("[hidden]")) now = now.closest(".tline.lock");
  if (!now) return;
  const dy = now.getBoundingClientRect().top - top;
  if (Math.abs(dy) > 1) window.scrollBy(0, dy);
}

function rerenderChain(id) {
  const ix = index.get(id), old = chainEls.get(id);
  if (!ix || !old || !old.parentNode) return;
  // A band that would fold the very line being read (or the step the reader was sent to) is
  // drawn open: the measurement arrives after the reader, and must not take their place away.
  const seen = lineInView(), here = new Set([seen && seen.id.replace(/^step-/, ""), revealedId]);
  ix.runs.forEach((r) => findLocks(r.nodes).forEach(([a, b]) => {
    if (r.nodes.slice(a, b + 1).some((n) => here.has(n.id)) && !old.querySelector(`#lock-band-${r.nodes[a].id}`)) expandedLocks.add(r.nodes[a].id);
  }));
  const draw = () => { const fresh = renderChain(ix.chain); old.replaceWith(fresh); chainEls.set(id, fresh); };
  // still on the way to a step the reader asked for: go on to it instead of holding the place
  const target = Date.now() < revealedUntil && revealedId && old.querySelector(`#step-${revealedId}`);
  if (target) { draw(); document.getElementById(`step-${revealedId}`)?.scrollIntoView({ block: "center" }); }
  else keepPlace(draw);
  observeLines();
}

// Measure the images that a lock could be made of, one chain after another, in the background.
let measuring = false;
async function measureAll(ids) {
  if (measuring) return;
  measuring = true;
  try { for (const id of ids) await measureLocks(id); } finally { measuring = false; }
}

function renderChainsInto(chains) {
  const box = document.getElementById("chains");
  // Keep the order of the first load: a chain that grows does not jump to the top under the
  // reader. Chains that appear later are added at the top.
  if (!chainOrder) chainOrder = chains.slice().sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0)).map((c) => c.id);
  for (const c of chains) if (!chainOrder.includes(c.id)) chainOrder.unshift(c.id);
  const byId = new Map(chains.map((c) => [c.id, c]));
  chainOrder = chainOrder.filter((id) => byId.has(id));
  const out = [];
  for (const id of chainOrder) {
    const c = byId.get(id);
    const sig = JSON.stringify(c);
    if (chainSigs.get(id) !== sig || !chainEls.has(id)) {
      const fresh = renderChain(c);
      const old = chainEls.get(id);
      if (old && old.parentNode) old.replaceWith(fresh);
      chainEls.set(id, fresh); chainSigs.set(id, sig);
    }
    out.push(chainEls.get(id));
  }
  // Only move what is out of place, so unchanged chains (and the reader's place in them) stay put.
  out.forEach((sec, i) => { if (box.children[i] !== sec) box.insertBefore(sec, box.children[i] || null); });
  while (box.children.length > out.length) box.lastElementChild.remove();
  return chainOrder.map((id) => byId.get(id));
}

let firstLoad = true;
async function loadChains() {
  const data = await api("/api/archive");
  const sig = JSON.stringify(data);
  if (sig === lastSig) return;  // nothing new: keep everything as it is
  if (!lastSig) { chainSigs.clear(); }  // admin asked for a full refresh
  lastSig = sig;
  let chains;
  keepPlace(() => { chains = renderChainsInto(data.chains); });
  observeLines();
  measureAll(chains.map((c) => c.id));
  // Steps that arrived since the last refresh (someone just added them) fade in.
  const ids = new Set(chains.flatMap((c) => c.nodes.map((n) => n.id)));
  if (seenIds) {
    for (const c of chains) for (const n of c.nodes) {
      if (!seenIds.has(n.id)) {
        const line = document.getElementById(`step-${n.id}`);
        // opacity only, and held at 0 from the first frame (animateIn showed it whole for one frame)
        if (line) settleIn(line, { duration: MOTION.arrive });
      }
    }
  }
  seenIds = ids;
  // An open step stays open across a refresh; its content is redrawn from the new data.
  const d = document.getElementById("detail");
  if (d.open && detailState && index.has(detailState.chainId)) renderDetail(detailState.chainId, detailState.nodeId);
  const list = document.getElementById("chain-list");
  if (list) list.replaceChildren(...chains.map((c) => el("li", {}, el("a", { href: `#chain-${c.id}` }, c.title))));
  const images = chains.reduce((n, c) => n + c.nodes.length, 0);
  const count = document.getElementById("count");
  if (count) count.textContent = `${chains.length} ${chains.length === 1 ? "chain" : "chains"}, ${images} images in the archive.`;
  document.getElementById("empty").textContent = chains.length ? "" : "No chains yet.";
  if (firstLoad) {
    firstLoad = false;
    if (stepFromHash()) syncFromHash();
    else if (location.hash.startsWith("#step-")) revealStep(location.hash.slice(6));
    else if (location.hash.startsWith("#chain-")) document.getElementById(location.hash.slice(1))?.scrollIntoView();
  }
}

function initChains() {
  // There is one view. "Images only" (a grid of thumbnails per chain) was removed in round 2:
  // the ruler gives the overview, and a grid shows a lock as N events (ui/LOG.md).
  localStorage.removeItem("tgi_view");
  document.getElementById("detail").addEventListener("click", (e) => { if (e.target.id === "detail") e.target.close(); });
  initAddresses();
  loadChains();
  setInterval(loadChains, 15000);
}
