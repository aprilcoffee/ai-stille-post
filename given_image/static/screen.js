// The installation (templates/screen.html, static/screen.css): closed chains only, one at a time,
// as a chute going down. An open chain is never played: its images belong to whoever is given them.
// Options: /screen?seconds=8  (how long each image is held; the other holds scale with it)
//          &chain=<id>         (only one chain)
//          &reading=<id>       (only the branches kept in that reading; see chains.js)
//          &debug=1            (the timeline in the console; nothing on screen)
//
// A chain is laid out like the chutes on /chains, larger: one step = one unit down, a branch in its
// own lane to the right of where it forks. The view stops on:
//   the seed image (none if the seed is private)
//   then for every step, depth first: the words, with the image they describe above them, held for
//   their reading time; then the image those words made, held (?seconds)
//   at the end of a branch, the view travels back up to the fork and down the next branch.
// An image is dark until the view sets off to it: while its words are read, nobody sees yet what they made.
// Every move goes from rest to rest along the line (one curve, --move in screen.css). Between chains
// the track goes dark and the next chain is put in place. Newly closed chains are played first.
// Every image is loaded and decoded before the view travels to it.
const params = new URLSearchParams(location.search);
const SECONDS = Number(params.get("seconds")) || 8;
const ONLY = params.get("chain");
const READING = params.get("reading");
const DEBUG = params.get("debug") === "1";
const SCALE = SECONDS / 8;
const RM = REDUCED_MOTION;

// Every address this page reads goes through these two, so a static export can map them.
const getJSON = (path) => (STATIC ? fetch(staticPath(path)).then((r) => r.ok ? r.json() : Promise.reject(new Error(r.status))) : api(path));
const asset = (path) => (STATIC ? staticPath(path) : withToken(path));

// Reading time for the words: about 0.25 s a word, 3 to 14 s, scaled by ?seconds.
function wordsHoldMs(text) {
  const n = (text || "").trim().split(/\s+/).filter(Boolean).length;
  return Math.min(14, Math.max(3, n * 0.25)) * SCALE * 1000;
}
const T = {
  move: RM ? 0 : 1400,   // screen.css --move
  back: 1600,            // held on the fork before going down the next branch
  dark: 2500,            // between two chains
  hold: SECONDS * 1000,
  gone: 3000 * SCALE,    // a step taken down: its place, briefly
};
const gone = (n, what) => Array.isArray(n.redacted) && n.redacted.includes(what);

const t0 = performance.now();
function log(event, extra = {}) {
  if (!DEBUG) return;
  const t = ((performance.now() - t0) / 1000).toFixed(2);
  console.log(`[screen] ${t}s ${event}`, extra);
  (window.__screenTimeline ||= []).push({ t: +t, event, ...extra });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const track = document.getElementById("track");

// ---------------------------------------------------------------- layout, in px of this screen
function units() {
  const vw = innerWidth / 100, vh = innerHeight / 100;
  if (innerHeight > innerWidth)   // a standing screen (9:16): wider images, a taller place for the words
    return { lane: 112 * vw, imgW: 80 * vw, imgH: 42 * vh, wordsH: 36 * vh, lineX: -5 * vw, step: 36 * vh + 42 * vh };
  return { lane: 112 * vw, imgW: 46 * vw, imgH: 54 * vh, wordsH: 30 * vh, lineX: -2.4 * vw, step: 30 * vh + 54 * vh };
}
// The words fill their place: set by word count from the screen's long side, then made smaller
// until they fit the box (up to 1000 characters). Sizes in px of this screen.
function fitWords(box, text) {
  const p = box.firstElementChild, L = Math.max(innerWidth, innerHeight);
  const w = text.trim().split(/\s+/).length;
  let size = Math.min(64, L * (w > 90 ? 0.0135 : w > 45 ? 0.017 : 0.021));
  p.style.fontSize = `${size}px`;
  while (size > 12 && (p.scrollHeight > box.clientHeight || p.scrollWidth > box.clientWidth)) { size -= 1; p.style.fontSize = `${size}px`; }
}
function lanes(nodes) {
  const kids = {}, lane = new Map();
  for (const n of nodes) (kids[n.parent] ||= []).push(n);
  for (const k in kids) kids[k].sort((a, b) => a.created_at - b.created_at);
  const root = nodes.find((n) => !n.parent || !nodes.some((m) => m.id === n.parent));
  let next = 0;
  const order = [];
  const walk = (n, l) => { lane.set(n.id, l); order.push(n); (kids[n.id] || []).forEach((k, i) => walk(k, i ? ++next : l)); };
  if (root) walk(root, 0);
  return { kids, lane, order, root };
}
const put = (cls, css, html = "") => { const d = document.createElement("div"); d.className = cls; d.style.cssText = css; d.innerHTML = html; return d; };
const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Build one chain's track; returns the stops in playing order.
function build(chain) {
  const u = units(), L = lanes(chain.nodes);
  track.textContent = "";
  const X = (n) => L.lane.get(n.id) * u.lane, imgY = (n) => n.depth * u.step + u.wordsH, wordsY = (n) => n.depth * u.step;
  const byId = new Map(chain.nodes.map((n) => [n.id, n])), pics = new Map();
  for (const n of chain.nodes) {
    const p = byId.get(n.parent);
    if (p) {   // the line: from the middle of the parent image down to the middle of this one
      if (X(p) !== X(n)) track.append(put("seg", `left:${X(p) + u.lineX}px;top:${imgY(p) + u.imgH / 2}px;width:${X(n) - X(p) + 2}px;height:2px`));
      track.append(put("seg", `left:${X(n) + u.lineX}px;top:${imgY(p) + u.imgH / 2}px;width:2px;height:${u.step}px`));
    }
    const pic = (cls, html) => { const d = put(`pic unseen${cls}`, `left:${X(n)}px;top:${imgY(n)}px;width:${u.imgW}px;height:${u.imgH}px`, html); pics.set(n.id, d); track.append(d); };
    if (n.url) pic("", `<img alt="" src="${esc(asset(n.url))}">`);
    else if (gone(n, "image")) pic(" gone", "Image taken down.");
    else track.append(put("hush", `left:${X(n) + u.lineX - 8}px;top:${imgY(n) + u.imgH / 2 - 9}px`));
    if (n.prompt) {
      const box = put("words", `left:${X(n)}px;top:${wordsY(n)}px;width:${u.imgW}px;height:${u.wordsH}px`, `<p>${esc(n.prompt)}</p>`);
      track.append(box);
      fitWords(box, n.prompt);
    } else if (gone(n, "text")) track.append(put("words gone", `left:${X(n)}px;top:${wordsY(n)}px;width:${u.imgW}px;height:${u.wordsH}px`, "<p>Words taken down.</p>"));
    if (!(L.kids[n.id] || []).length) {   // how this end stopped
      const cut = ["days", "hand", "all"].includes(chain.closed_by);   // stopped on the way: a level grey bar (chains.js)
      track.append(put(`end${cut ? " cut" : ""}`, `left:${X(n) + u.lineX - 9}px;top:${imgY(n) + u.imgH / 2 + 24}px;width:20px;height:2px`));
    }
  }
  // the stops: centre of the view on (x, y)
  const stops = [], cx = (n) => X(n) + u.imgW / 2;
  let prev = null;
  for (const n of L.order) {
    if (prev && n.parent !== prev.id) {   // a new branch: back up to the fork first
      const f = byId.get(n.parent);
      stops.push({ kind: "fork", x: cx(f), y: imgY(f) + u.imgH / 2, hold: T.back, node: f });
    }
    // a part taken down keeps its stop, held briefly: the chain went on from it
    if (n.prompt) stops.push({ kind: "words", x: cx(n), y: wordsY(n) + u.wordsH / 2, hold: wordsHoldMs(n.prompt), node: n });
    else if (gone(n, "text")) stops.push({ kind: "words gone", x: cx(n), y: wordsY(n) + u.wordsH / 2, hold: T.gone, node: n });
    if (n.url) stops.push({ kind: "image", x: cx(n), y: imgY(n) + u.imgH / 2, hold: T.hold, node: n, url: asset(n.url), pic: pics.get(n.id) });
    else if (gone(n, "image")) stops.push({ kind: "image gone", x: cx(n), y: imgY(n) + u.imgH / 2, hold: T.gone, node: n, pic: pics.get(n.id) });
    prev = n;
  }
  return stops;
}
function go(s) { s.pic?.classList.remove("unseen"); look(s.x, s.y); }
function look(x, y) { track.style.transform = `translate(${Math.round(innerWidth / 2 - x)}px, ${Math.round(innerHeight / 2 - y)}px)`; }
async function ready(url) { const p = new Image(); p.src = url; try { await p.decode(); } catch { /* shown when it comes */ } }

// ---------------------------------------------------------------- playing
function when(c) {
  const t = c.closed_at || c.updated_at || c.created_at;
  const d = new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
  return c.closed_by === "days" ? `cut on ${d}` : `closed ${d}`;
}
async function play(chain) {
  track.classList.add("cut", "away");
  await sleep(RM ? 0 : 800);
  const stops = build(chain);
  if (!stops.length) return;
  await Promise.all(stops.filter((s) => s.url).slice(0, 2).map((s) => ready(s.url)));
  go(stops[0]);
  document.getElementById("s-title").textContent = chain.title || "";
  document.getElementById("s-when").textContent = when(chain);
  void track.offsetWidth;
  track.classList.remove("away");
  log("chain", { chain: chain.title, stops: stops.length });
  await sleep(RM ? 0 : 800);
  track.classList.remove("cut");
  for (let i = 0; i < stops.length; i++) {
    const s = stops[i];
    if (i) { if (s.url) await ready(s.url); go(s); log(`to ${s.kind}`, { depth: s.node.depth }); await sleep(T.move); }
    const next = stops.slice(i + 1).find((x) => x.url);
    if (next) ready(next.url);   // decode the next image while this one is held
    await sleep(s.hold);
  }
}

async function closedChains() {
  try {
    const { chains } = await getJSON("/api/archive");
    let list = chains.filter((c) => !c.shape && c.status === "closed" && (!ONLY || c.id === ONLY));
    if (READING) {   // only the steps on a kept branch; an end no longer in the archive is skipped
      const r = await getJSON(`/api/reading/${encodeURIComponent(READING)}`), kept = new Map();
      for (const b of r.branches || []) {
        const c = list.find((x) => x.id === b.chain), byId = new Map((c ? c.nodes : []).map((n) => [n.id, n]));
        if (!byId.has(b.end)) continue;
        const s = kept.get(c.id) || new Set();
        for (let n = byId.get(b.end); n; n = byId.get(n.parent)) s.add(n.id);
        kept.set(c.id, s);
      }
      list = list.filter((c) => kept.has(c.id)).map((c) => ({ ...c, nodes: c.nodes.filter((n) => kept.get(c.id).has(n.id)) }));
    }
    return list
      .sort((a, b) => (b.closed_at || b.updated_at || 0) - (a.closed_at || a.updated_at || 0));   // newest closed first
  } catch { return null; }   // server unreachable: try again shortly
}

(async function loop() {
  for (;;) {
    const list = await closedChains();
    if (!list || !list.length) { log("nothing closed yet; waiting"); await sleep(10_000); continue; }
    for (const c of list) {
      await play(c);
      track.classList.add("away");
      document.getElementById("s-title").textContent = ""; document.getElementById("s-when").textContent = "";
      log("dark", { ms: T.dark });
      await sleep(T.dark);
    }
  }
})();
