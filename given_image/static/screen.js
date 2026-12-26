// The installation (templates/screen.html, static/screen.css): closed chains only, one at a time,
// as a chute going down. An open chain is never played: its images belong to whoever is given them.
// Options: /screen?seconds=8  (how long each image is held; the other holds scale with it)
//          &chain=<id>         (only one chain)
//          &reading=<id>       (only the branches kept in that reading; see chains.js)
//          &debug=1            (the timeline in the console; nothing on screen)
//
// A chain is laid out like the chutes on /chains, larger: one step = one unit down, a branch in its
// own lane to the right of where it forks. The view:
//   holds the seed image (none if the seed is private), then goes down on the words alone, each held
//   for its reading time. The images stay dark: whoever stands here has to make them up;
//   holds the last image at the end, the first one lit since the seed;
//   then rises along the line without stopping, and every image lights as it comes into view: to the
//   fork, from where it goes down the next branch in words, or after the last branch to the seed.
// The moves down go from rest to rest (one curve, --move in screen.css). Between chains
// the track goes dark and the next chain is put in place. Newly closed chains are played first.
// Every image is loaded and decoded before it is lit.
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
  rise: SECONDS * 500,   // up, per step
  top: SECONDS * 500,    // the seed again, before the dark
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
const put = (cls, css, html = "") => { const d = document.createElement("div"); d.className = cls; d.style.cssText = css; d.innerHTML = html; return d; };
const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Build one chain's track; returns the stops in playing order.
function build(chain) {
  const u = units(), L = lanes(chain.nodes);
  track.textContent = "";
  const X = (n) => L.at.get(n.id) * u.lane, imgY = (n) => n.depth * u.step + u.wordsH, wordsY = (n) => n.depth * u.step;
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
  const stops = [], at = (n) => ({ x: X(n) + u.imgW / 2, y: imgY(n) + u.imgH / 2, node: n, pic: pics.get(n.id), url: n.url && asset(n.url) });
  const image = (n) => {
    if (n.url) stops.push({ kind: "image", hold: T.hold, ...at(n) });
    else if (gone(n, "image")) stops.push({ kind: "image gone", hold: T.gone, ...at(n) });
  };
  L.order.forEach((n, i) => {
    // a part taken down keeps its stop, held briefly: the chain went on from it
    const words = { x: X(n) + u.imgW / 2, y: wordsY(n) + u.wordsH / 2, node: n };
    if (n.prompt) stops.push({ kind: "words", hold: wordsHoldMs(n.prompt), ...words });
    else if (gone(n, "text")) stops.push({ kind: "words gone", hold: T.gone, ...words });
    const end = !(L.kids[n.id] || []).length;
    if (!n.parent || end) image(n);
    if (!n.parent || !end) return;
    const next = L.order[i + 1], path = [at(n)];   // up to where the next branch forks, or to the seed
    for (let c = n, p; (p = byId.get(c.parent)); c = p) {
      if (X(p) !== X(c)) path.push({ x: at(c).x, y: at(p).y });   // the line's corner
      path.push(at(p));
      if (next && p.id === next.parent) break;
    }
    stops.push({ kind: "rise", hold: next ? T.back : T.top, node: n, path });
  });
  return stops;
}
function go(s) { s.pic?.classList.remove("unseen"); look(s.x, s.y); }
const view = (x, y) => `translate(${Math.round(innerWidth / 2 - x)}px, ${Math.round(innerHeight / 2 - y)}px)`;
function look(x, y) { track.style.transform = view(x, y); }
// Up the line in one move; an image lights when its middle has come into view.
async function rise({ path }) {
  await Promise.all(path.filter((p) => p.url).map((p) => ready(p.url)));
  if (RM) { for (const p of path.slice(1)) if (p.node) { go(p); await sleep(T.rise); } return; }
  const top = path[path.length - 1];
  track.classList.add("cut");   // the move below is the only one
  look(top.x, top.y);
  const move = track.animate(path.map((p) => ({ transform: view(p.x, p.y) })), { duration: T.rise * (path.length - 1), easing: "cubic-bezier(.25, 0, .75, 1)" });
  let up = true;
  (function light() {
    const m = new DOMMatrix(getComputedStyle(track).transform);
    for (const p of path) if (p.pic && Math.abs(p.x + m.e - innerWidth / 2) < innerWidth * .45 && Math.abs(p.y + m.f - innerHeight / 2) < innerHeight * .45) p.pic.classList.remove("unseen");
    if (up) requestAnimationFrame(light);
  })();
  await sleep(T.rise * (path.length - 1));   // by the clock: a hidden page still goes on
  up = false;
  move.cancel();   // it has arrived where look() put it
  for (const p of path) p.pic?.classList.remove("unseen");
  void track.offsetWidth;
  track.classList.remove("cut");
}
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
    if (s.kind === "rise") { log("rise", { from: s.node.depth, steps: s.path.length - 1 }); await rise(s); log("up"); await sleep(s.hold); continue; }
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
  } catch { return null; }   // server unreachable
}

(async function loop() {
  const played = new Set();   // in this round
  let list = [];
  for (;;) {
    list = await closedChains() || list;   // looked up again after every chain; unreachable: go on with the last list
    if (!list.length) { log("nothing closed yet; waiting"); await sleep(10_000); continue; }
    let c = list.find((x) => !played.has(x.id));   // newest first: one that has just closed is next
    if (!c) { played.clear(); c = list[0]; }
    played.add(c.id);
    await play(c);
    track.classList.add("away");
    document.getElementById("s-title").textContent = ""; document.getElementById("s-when").textContent = "";
    log("dark", { ms: T.dark });
    await sleep(T.dark);
  }
})();
