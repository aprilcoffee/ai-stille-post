// All chains (templates/chains.html, static/slide.css, atlas.py). Two ways of looking:
//
// The chutes (first): every chain is a red line going down, one step = one unit, so all chains share
// one vertical axis. A chain still open is its shape only: a bare red line, its forks and its ends
// (dashed square: waiting; red dot: someone is describing it now). Nothing on an open chain looks
// finished: no ticks, and an end that has reached its length (node.full) gets no marker at all.
// A closed chain is public whole: its images sit on the line, and a click reads it beside the field.
// How a closed chain stopped is drawn at each end: a short red bar (it reached its length) or a
// short grey bar (stopped on the way: by age, by hand, or when the work ended).
//
// The map (second, ?view=map): only closed chains, placed by how the machine sees each image.
//
// A reading (?reading=<id>, curated on /admin/curate): only the branches kept in it. A branch is the
// path from the seed to one end, named by that end; a step is in the reading if a kept branch runs
// through it. Steps of those chains that are not are a thin grey line with no images; chains with no
// kept branch are left out; the reader folds the steps not in it. An end that is no longer in the
// archive (hidden since) is skipped. The static copy opens with static.json default_reading, if set.
//
// Data:
//   /api/archive             -> {chains: [chain]}; an open chain has shape: true and nodes of
//                               {id, parent, depth, created_at} only
//   /api/map                 -> {measured, model, chains: [{id, title, status, nodes: [node]}]}
//        node: [id, depth, parent index in this chain (-1: none shown), x, y, z, tx, ty, tz]
//        x y z: the image's place (SigLIP image embedding, projected to 3 axes, about -1..1)
//        tx ty tz: the place of the words that made it (same axes), or null
//   /api/map/chain/<cid>     -> {id, title, status, steps, private_seed, items: [step in reading order]}
//   /api/readings            -> {readings: [{id, title, fixed_at, chains, branches}]}, newest first
//   /api/reading/<id>        -> {id, title, intro, fixed_at, branches: [{chain, end}]}
// Drawn on a 2D canvas with a small perspective projection: no library. Nothing moves by itself
// (except ?drift=1); turning follows the hand. Private seeds are never in the data.
(function () {
  const $ = (id) => document.getElementById(id);
  const canvas = $("map"), ctx = canvas.getContext("2d");
  const tip = $("tip"), read = $("reader"), stepsEl = $("steps");
  const REDUCE = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const INK = "17,17,17", RED = "#D7140C";

  let chains = [];          // from /api/map
  let pts = [];             // flat: {c (chain index), i (node index), x, y, z, tx, ty, tz, sx, sy, sz, f}
  let byNode = new Map();   // node id -> pt
  let sel = null;           // selected chain index
  let focus = null;         // focused node id
  let hover = null;         // hovered pt
  let detail = null;        // /api/map/chain payload of the selected chain
  const view = { yaw: -0.6, pitch: 0.35, zoom: 1, tx: 0, ty: 0, tz: 0 };   // t*: the point looked at
  let W = 0, H = 0, DPR = 1, dirty = true;
  const thumbs = new Map(); // url -> Image

  // Every address this page reads goes through these two, so a static export can map them.
  const api = (path) => fetch(STATIC ? staticPath(path) : path).then((r) => r.ok ? r.json() : Promise.reject(new Error(r.status)));
  const asset = (path) => (STATIC ? staticPath(path) : path);
  const params = new URLSearchParams(location.search);
  let mode = params.get("view") === "map" ? "map" : "field";
  let reading = null;       // {id, focus}: the chain read beside the field or the map
  let lens = null;          // the reading shown: {id, title, intro, fixed_at, kept: Map chain id -> Set of step ids}; null: the whole archive
  let readings = [];        // /api/readings
  let defaultReading = null; // static.json default_reading (the static copy only)
  const inLens = (cid, nid) => !lens || (lens.kept.get(cid) || new Set()).has(nid);

  const say = (msg) => { const a = $("announce"); a.textContent = ""; setTimeout(() => { a.textContent = msg; }, 50); };
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const thumbUrl = (cid, nid, w = 160) => asset(`/img/${cid}/${nid}.png?w=${w}`);
  function thumb(url) {
    let im = thumbs.get(url);
    if (!im) { im = new Image(); im.onload = () => { dirty = true; }; im.src = url; thumbs.set(url, im); }
    return im.complete && im.naturalWidth ? im : null;
  }

  // ------------------------------------------------------------------ projection
  function resize() {
    DPR = Math.min(devicePixelRatio || 1, 2);
    const r = canvas.getBoundingClientRect();
    W = r.width; H = r.height;
    canvas.width = Math.round(W * DPR); canvas.height = Math.round(H * DPR);
    dirty = true;
  }
  function project() {
    const cy = Math.cos(view.yaw), sy = Math.sin(view.yaw), cp = Math.cos(view.pitch), sp = Math.sin(view.pitch);
    const s = Math.min(W, H) * 0.36 * view.zoom, D = 3.2;
    const ox = W / 2, oy = H / 2;
    const one = (x, y, z) => {
      x -= view.tx; y -= view.ty; z -= view.tz;
      const x1 = x * cy - z * sy, z1 = x * sy + z * cy;
      const y1 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
      const f = D / (D + z2);
      return [ox + x1 * s * f, oy - y1 * s * f, z2, f];
    };
    for (const p of pts) {
      [p.sx, p.sy, p.sz, p.f] = one(p.x, p.y, p.z);
      if (p.tx != null) [p.wx, p.wy] = one(p.tx, p.ty, p.tz);
    }
  }

  // ------------------------------------------------------------------ drawing
  function draw() {
    dirty = false;
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    ctx.clearRect(0, 0, W, H);
    if (!pts.length) return;
    project();
    // every chain: a faint line from step to step, far lines fainter
    ctx.lineWidth = 1;
    for (let c = 0; c < chains.length; c++) {
      if (c === sel) continue;
      ctx.beginPath();
      for (const p of chains[c].pts) {
        if (p.parent) { ctx.moveTo(p.parent.sx, p.parent.sy); ctx.lineTo(p.sx, p.sy); }
      }
      ctx.strokeStyle = `rgba(${INK},${sel === null ? 0.16 : 0.07})`;
      ctx.stroke();
    }
    // every image: a dot, smaller and fainter further away
    for (const p of pts) {
      if (p.c === sel) continue;
      const a = Math.max(0.12, Math.min(0.75, 0.55 * p.f)) * (sel === null ? 1 : 0.45);
      const r = Math.max(1, 2.1 * p.f);
      ctx.fillStyle = `rgba(${INK},${a})`;
      ctx.fillRect(p.sx - r / 2, p.sy - r / 2, r, r);
    }
    if (sel !== null) drawChain(chains[sel]);
    if (hover) {
      ctx.strokeStyle = RED; ctx.lineWidth = 1.5;
      ctx.strokeRect(hover.sx - 6, hover.sy - 6, 12, 12);
    }
  }
  function drawChain(ch) {
    // where the words were: a small open circle joined to the image they made
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 3]);
    ctx.strokeStyle = "rgba(215,20,12,.55)";
    ctx.beginPath();
    for (const p of ch.pts) if (p.wx != null) { ctx.moveTo(p.wx, p.wy); ctx.lineTo(p.sx, p.sy); }
    ctx.stroke();
    ctx.setLineDash([]);
    for (const p of ch.pts) if (p.wx != null) { ctx.beginPath(); ctx.arc(p.wx, p.wy, 2.5, 0, 7); ctx.stroke(); }
    // the chain itself: one red line
    ctx.strokeStyle = RED; ctx.lineWidth = 1.5;
    ctx.beginPath();
    for (const p of ch.pts) if (p.parent) { ctx.moveTo(p.parent.sx, p.parent.sy); ctx.lineTo(p.sx, p.sy); }
    ctx.stroke();
    // its images, small, nearest drawn last
    const order = ch.pts.slice().sort((a, b) => b.sz - a.sz);
    for (const p of order) {
      const s = Math.round(Math.max(16, Math.min(44, 30 * p.f * Math.sqrt(view.zoom))));
      const im = thumb(thumbUrl(ch.id, p.id));
      if (im) {
        const r = im.naturalWidth / im.naturalHeight, w = r >= 1 ? s : s * r, h = r >= 1 ? s / r : s;
        ctx.drawImage(im, p.sx - w / 2, p.sy - h / 2, w, h);
        if (p.id === focus) { ctx.strokeStyle = RED; ctx.lineWidth = 2; ctx.strokeRect(p.sx - w / 2 - 3, p.sy - h / 2 - 3, w + 6, h + 6); }
      } else {
        ctx.fillStyle = RED; ctx.fillRect(p.sx - 2, p.sy - 2, 4, 4);
      }
    }
  }
  function loop() {
    if (drift && !REDUCE) { view.yaw += 0.0012; dirty = true; }
    if (glide) glide();
    if (dirty) draw();
    requestAnimationFrame(loop);
  }

  // the view eases to a new point to look at (a cut under reduced motion)
  let glide = null;
  function lookAt(x, y, z, zoom = view.zoom) {
    if (REDUCE) { view.tx = x; view.ty = y; view.tz = z; view.zoom = zoom; dirty = true; return; }
    const from = { tx: view.tx, ty: view.ty, tz: view.tz, zoom: view.zoom }, t0 = performance.now(), T = 700;
    glide = () => {
      const k = Math.min(1, (performance.now() - t0) / T), e = 1 - Math.pow(1 - k, 3);
      view.tx = from.tx + (x - from.tx) * e; view.ty = from.ty + (y - from.ty) * e; view.tz = from.tz + (z - from.tz) * e;
      view.zoom = from.zoom * Math.pow(zoom / from.zoom, e);
      dirty = true;
      if (k >= 1) glide = null;
    };
  }

  // ------------------------------------------------------------------ reading a chain
  async function select(ci, nid = null, { look = true } = {}) {
    sel = ci; focus = nid; dirty = true;
    const ch = chains[ci];
    if (look) {
      // the chain's middle, zoomed so the whole chain fills most of the view
      const ps = ch.pts, n = ps.length || 1;
      const mx = ps.reduce((s, q) => s + q.x, 0) / n, my = ps.reduce((s, q) => s + q.y, 0) / n, mz = ps.reduce((s, q) => s + q.z, 0) / n;
      const rad = Math.max(0.08, ...ps.map((q) => Math.hypot(q.x - mx, q.y - my, q.z - mz)));
      lookAt(mx, my, mz, clampZoom(0.85 / rad));
    }
    await readChain(ch.id, nid);
  }
  // the chain read straight down beside the field or the map
  async function readChain(cid, nid = null) {
    reading = { id: cid, focus: nid };
    const ci = chains.findIndex((c) => c.id === cid);   // the same chain in red on the map, if it is there
    if (ci !== sel) { sel = ci >= 0 ? ci : null; focus = nid; dirty = true; }
    read.hidden = false;
    document.body.classList.add("reading");
    resize();
    markColumn();
    const known = fieldChains.find((c) => c.id === cid);
    $("read-title").textContent = known ? known.title || "" : "";
    $("read-meta").textContent = "";
    stepsEl.innerHTML = "";
    place();
    try {
      const d = await api(`/api/map/chain/${encodeURIComponent(cid)}`);
      if (!reading || reading.id !== cid) return;
      detail = d;
      $("read-title").textContent = d.title;
      const inIt = d.items.filter((s) => inLens(cid, s.id)).length;
      $("read-meta").textContent = `${d.steps} ${d.steps === 1 ? "step" : "steps"}${known ? `, ${stopped(known)}` : ""}` +
        (lens ? `; ${inIt} of ${d.items.length} in this reading` : "") +
        (d.private_seed ? ". The first image is private: the chain starts with words about it." : "");
      // in a reading, each run of steps not in it is folded into one line that opens it
      let html = "", run = [];
      const flush = () => {
        if (!run.length) return;
        html += `<li class="r-more"><button type="button">${run.length} more ${run.length === 1 ? "step" : "steps"}, not in this reading</button></li>` +
          run.map((s) => rowHtml(s).replace('class="r-step', 'hidden class="r-out r-step')).join("");
        run = [];
      };
      for (const s of d.items) { if (inLens(cid, s.id)) { flush(); html += rowHtml(s); } else run.push(s); }
      flush();
      stepsEl.innerHTML = html;
      say(`${d.title}, ${d.steps} steps.`);
      if (nid) markFocus(nid, true);
    } catch (e) {
      $("read-meta").textContent = "This chain could not be read.";
    }
  }
  function rowHtml(s) {
    const score = s.score != null ? `<span class="r-score" title="How alike the machine finds this image and the one it was made from">${s.score.toFixed(2)}</span>` : "";
    return `<li class="r-step${s.branch ? " branch" : ""}" data-nid="${esc(s.id)}">` +
      `<span class="r-n">${s.depth}${s.branch ? `<small>branch</small>` : ""}</span>` +
      `<p class="r-words">${s.prompt ? esc(s.prompt) : gone(s, "text") ? `<span class="r-gone">Words taken down.</span>` : `<span class="r-seed">The first image.</span>`}</p>` +
      (s.url ? `<button class="r-img" type="button" aria-label="Show step ${s.depth} on the map"><img src="${esc(asset(`${s.url}?w=320`))}" alt="" loading="lazy" style="aspect-ratio:${s.w || 4} / ${s.h || 3}">${score}</button>`
        : `<span class="r-img gone" style="aspect-ratio:${s.w || 4} / ${s.h || 3}">${gone(s, "image") ? "Image taken down." : ""}</span>`) +
      `</li>`;
  }
  // a step taken down (part of it): its place stays, in grey; the chain goes on below it
  const gone = (n, what) => Array.isArray(n.redacted) && n.redacted.includes(what);
  function markFocus(nid, scroll) {
    focus = nid; dirty = true;
    if (reading) reading.focus = nid;
    for (const li of stepsEl.querySelectorAll(".r-step.on")) li.classList.remove("on");
    const li = stepsEl.querySelector(`.r-step[data-nid="${CSS.escape(nid)}"]`);
    if (li) { li.classList.add("on"); if (scroll) li.scrollIntoView({ block: "nearest", behavior: REDUCE ? "auto" : "smooth" }); }
    place();
  }
  function close() {
    sel = null; focus = null; detail = null; dirty = true; reading = null;
    markColumn();
    read.hidden = true;
    document.body.classList.remove("reading");
    resize();
    place();
  }
  stepsEl.addEventListener("click", (e) => {
    const more = e.target.closest(".r-more");
    if (more) {   // open the folded run
      for (let li = more.nextElementSibling; li && li.classList.contains("r-out"); li = li.nextElementSibling) li.hidden = false;
      more.remove();
      return;
    }
    const li = e.target.closest(".r-step");
    if (!li) return;
    const p = byNode.get(li.dataset.nid);
    markFocus(li.dataset.nid, false);
    if (p) lookAt(p.x, p.y, p.z);
    if (mode === "field") toColumn(li.dataset.nid);
  });
  stepsEl.addEventListener("pointerover", (e) => {
    const li = e.target.closest(".r-step");
    const p = li && byNode.get(li.dataset.nid);
    if (p && p !== hover) { hover = p; dirty = true; }
  });
  stepsEl.addEventListener("pointerleave", () => { hover = null; dirty = true; });
  $("close").onclick = close;
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !read.hidden) close();
    if (e.target.closest && e.target.closest("input, textarea")) return;
    const k = { ArrowLeft: [-0.12, 0], ArrowRight: [0.12, 0], ArrowUp: [0, 0.1], ArrowDown: [0, -0.1] }[e.key];
    if (k && e.target === document.body) { view.yaw += k[0]; view.pitch = clampPitch(view.pitch + k[1]); dirty = true; e.preventDefault(); }
  });

  // ------------------------------------------------------------------ the address
  let lastPlace = "";
  function place() {
    const where = reading ? `/${reading.id}${reading.focus ? `/${reading.focus}` : ""}` : "";
    const q = new URLSearchParams();
    if (mode === "map") q.set("view", "map");
    if (lens) q.set("reading", lens.id);
    else if (defaultReading) q.set("reading", "");   // the copy opens with a reading: keep "the whole archive" on reload
    const query = q.toString() ? `?${q}` : "";
    // the static copy has one page: the place goes after # (index.html#/<chain>/<step>)
    const path = STATIC ? `${location.pathname}${query}${where ? `#${where}` : ""}` : `/chains${where}${query}`;
    if (path !== lastPlace) { lastPlace = path; try { history.replaceState(null, "", path); } catch { /* ignore */ } }
  }

  // ------------------------------------------------------------------ the hand: turn, zoom, point
  const clampPitch = (p) => Math.max(-1.45, Math.min(1.45, p));
  const down = new Map();
  let dragged = 0, pinch0 = 0, zoom0 = 1;
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    down.set(e.pointerId, { x: e.clientX, y: e.clientY });
    dragged = 0; drift = false; document.body.classList.remove("drifting");
    if (down.size === 2) { const [a, b] = [...down.values()]; pinch0 = Math.hypot(a.x - b.x, a.y - b.y); zoom0 = view.zoom; }
  });
  canvas.addEventListener("pointermove", (e) => {
    const d = down.get(e.pointerId);
    if (!d) { hoverAt(e.clientX, e.clientY); return; }
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    d.x = e.clientX; d.y = e.clientY;
    if (down.size === 2) {
      const [a, b] = [...down.values()];
      view.zoom = clampZoom(zoom0 * Math.hypot(a.x - b.x, a.y - b.y) / (pinch0 || 1));
    } else {
      dragged += Math.abs(dx) + Math.abs(dy);
      view.yaw += dx * 0.006; view.pitch = clampPitch(view.pitch + dy * 0.006);
    }
    hideTip(); dirty = true;
  });
  const up = (e) => {
    const wasOne = down.size === 1;
    down.delete(e.pointerId);
    if (wasOne && dragged < 5) clickAt(e.clientX, e.clientY);
  };
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointercancel", (e) => down.delete(e.pointerId));
  canvas.addEventListener("pointerleave", () => { if (!down.size) { hover = null; hideTip(); dirty = true; } });
  const clampZoom = (z) => Math.max(0.5, Math.min(12, z));
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    view.zoom = clampZoom(view.zoom * Math.exp(-e.deltaY * 0.0012));
    dirty = true;
  }, { passive: false });

  function nearest(cx, cy) {
    const r = canvas.getBoundingClientRect(), x = cx - r.left, y = cy - r.top;
    let best = null, bd = 14 * 14;
    for (const p of pts) {
      const d = (p.sx - x) ** 2 + (p.sy - y) ** 2;
      if (d < bd || (best && d === bd && p.sz < best.sz)) { bd = d; best = p; }
    }
    return best;
  }
  function hoverAt(cx, cy) {
    const p = nearest(cx, cy);
    if (p !== hover) { hover = p; dirty = true; }
    canvas.style.cursor = p ? "pointer" : "grab";
    if (!p) { hideTip(); return; }
    const ch = chains[p.c];
    tip.querySelector("img").src = thumbUrl(ch.id, p.id, 320);
    tip.querySelector("span").textContent = `${ch.title} · step ${p.depth}`;
    const r = canvas.getBoundingClientRect();
    tip.style.left = Math.min(r.left + p.sx + 14, innerWidth - 190) + "px";
    tip.style.top = Math.max(60, r.top + p.sy - 150) + "px";
    tip.hidden = false;
  }
  function hideTip() { tip.hidden = true; }
  function clickAt(cx, cy) {
    const p = nearest(cx, cy);
    if (!p) { if (!read.hidden && matchMedia("(max-width: 700px)").matches) close(); return; }
    hideTip();
    if (p.c === sel) { markFocus(p.id, true); lookAt(p.x, p.y, p.z); }
    else select(p.c, p.id);
  }

  // ------------------------------------------------------------------ buttons
  $("random").onclick = () => {
    if (mode === "map") { if (chains.length) select(Math.floor(Math.random() * chains.length)); return; }
    const closed = shown().filter((c) => !c.shape);
    if (closed.length) { const c = closed[Math.floor(Math.random() * closed.length)]; readChain(c.id); toColumn(null, c.id); }
  };
  $("copy").onclick = async (e) => {
    const b = e.currentTarget;
    try { await navigator.clipboard.writeText(location.href); b.classList.add("done"); say("Link copied."); setTimeout(() => b.classList.remove("done"), 2000); }
    catch { say(location.href); }
  };
  let drift = !!params.get("drift") && !REDUCE;
  if (drift) document.body.classList.add("drifting");

  // ------------------------------------------------------------------ the chutes
  const U = 92;                       // px per step, the same for every chain
  const LANE = { full: 136, shape: 34 }, GAP = 56, TOP = 150;
  const field = $("field"), plane = $("plane");
  let fieldChains = [];
  const day = (t) => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  function since(t) {
    const h = (Date.now() / 1000 - t) / 3600;
    return h < 1 ? "under an hour" : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`;
  }
  // how a closed chain stopped (chain.closed_by, when the archive gives it). Only "depth" walked to its end:
  // "days", "hand" and "all" stopped it on the way, drawn as a level grey bar
  const CUT_TITLE = { days: "Cut by age: closed before it reached its length", hand: "Closed by hand before it reached its length", all: "Closed when the work ended" };
  const stopped = (c) => c.shape ? "open" : c.closed_by === "days" ? `cut on ${day(c.closed_at || c.updated_at)}` : `closed ${day(c.closed_at || c.updated_at || c.created_at)}`;

  // the tree as lanes: a first child stays in its parent's lane, every other child opens a new lane
  function lanes(nodes) {
    const kids = {}, at = new Map();
    for (const n of nodes) (kids[n.parent] ||= []).push(n);
    for (const k in kids) kids[k].sort((a, b) => a.created_at - b.created_at);
    const root = nodes.find((n) => !n.parent || !nodes.some((m) => m.id === n.parent));
    let next = 0;
    const walk = (n, lane) => { at.set(n.id, lane); (kids[n.id] || []).forEach((k, i) => walk(k, i ? ++next : lane)); };
    if (root) walk(root, 0);
    return { at, kids, count: next + 1, root };
  }
  const div = (cls, css, html = "") => { const d = document.createElement("div"); d.className = cls; d.style.cssText = css; d.innerHTML = html; return d; };

  // the chains on the field: all of them, or those with a kept branch in the reading
  const shown = () => lens ? fieldChains.filter((c) => lens.kept.has(c.id)) : fieldChains;
  function drawField() {
    plane.textContent = "";
    let x = 40, deepest = 0;
    for (const c of shown()) {
      const L = lanes(c.nodes), lw = c.shape ? LANE.shape : LANE.full;
      const out = (n) => !inLens(c.id, n.id);
      const col = div(`col${c.shape ? " shape" : " full"}`, `left:${x}px;width:${L.count * lw}px`);
      col.dataset.id = c.id;
      const lx = (n) => L.at.get(n.id) * lw, ly = (n) => TOP + n.depth * U;
      for (const n of c.nodes) {
        const p = c.nodes.find((m) => m.id === n.parent);
        if (!p) continue;
        const seg = out(n) ? "seg out" : "seg";
        if (L.at.get(p.id) !== L.at.get(n.id)) col.append(div(seg, `left:${lx(p)}px;top:${ly(p)}px;width:${lx(n) - lx(p) + 2}px;height:2px`));
        col.append(div(seg, `left:${lx(n)}px;top:${ly(p)}px;width:2px;height:${ly(n) - ly(p)}px`));
      }
      for (const n of c.nodes) {
        const end = !(L.kids[n.id] || []).length;
        deepest = Math.max(deepest, n.depth);
        if (out(n)) {   // not in the reading: the line only; its end opens the whole archive here
          if (end) {
            const b = document.createElement("button");
            b.type = "button"; b.className = "end outr"; b.dataset.nid = n.id;
            b.style.cssText = `left:${lx(n)}px;top:${ly(n) + 40}px`;
            b.title = b.ariaLabel = "Not in this reading. Show this chain in the whole archive.";
            col.append(b);
          }
          continue;
        }
        if (!c.shape && n.url) {
          const b = document.createElement("button");
          b.type = "button"; b.className = "shot"; b.dataset.nid = n.id;
          b.style.cssText = `left:${lx(n) + 12}px;top:${ly(n) - 34}px`;
          b.setAttribute("aria-label", `${c.title}, step ${n.depth}`);
          b.innerHTML = `<img src="${esc(thumbUrl(c.id, n.id, 240))}" alt="" loading="lazy">`;
          col.append(b);
        } else if (!c.shape && gone(n, "image")) col.append(div("shot gone", `left:${lx(n) + 12}px;top:${ly(n) - 34}px`, "Image taken down."));
        else if (!c.shape && n.private) col.append(div("hush", `left:${lx(n) - 5}px;top:${ly(n) - 6}px`));
        else if (!end && !c.shape) col.append(div("tick", `left:${lx(n) - 3}px;top:${ly(n)}px`));
        if (end && !(c.shape && n.full)) {   // a full end on an open chain says nothing until the chain is revealed
          const kind = c.shape ? (n.being_described ? "now" : "wait") : CUT_TITLE[c.closed_by] ? "cut" : "bar";
          const e = div(`end ${kind}`, `left:${lx(n)}px;top:${ly(n) + (c.shape ? 0 : 40)}px`);
          e.title = kind === "cut" ? CUT_TITLE[c.closed_by] : { now: "Being described now", wait: "Waiting for someone", bar: "Reached its length" }[kind];
          col.append(e);
        }
      }
      const head = div("col-head", "", c.shape
        ? `<span>Open since ${day(c.created_at)}</span><span>last step ${since(Math.max(...c.nodes.map((n) => n.created_at)))} ago</span>`
        : `<b>${esc(c.title || "")}</b><span>${esc(stopped(c))}</span>`);
      col.append(head);
      if (c.shape) col.title = "Still open: its images and words are seen only by whoever is given them.";
      plane.append(col);
      x += Math.max(L.count * lw, c.shape ? 120 : 190) + GAP;
    }
    plane.style.width = `${x}px`;
    plane.style.height = `${TOP + (deepest + 1) * U + 40}px`;
    markColumn();
  }
  function markColumn() {
    for (const c of plane.querySelectorAll(".col.on")) c.classList.remove("on");
    for (const b of plane.querySelectorAll(".shot.on")) b.classList.remove("on");
    if (!reading) return;
    const col = plane.querySelector(`.col[data-id="${CSS.escape(reading.id)}"]`);
    if (col) col.classList.add("on");
    if (reading.focus && col) { const b = col.querySelector(`.shot[data-nid="${CSS.escape(reading.focus)}"]`); if (b) b.classList.add("on"); }
  }
  function toColumn(nid, cid = reading && reading.id) {
    markColumn();
    const col = cid && plane.querySelector(`.col[data-id="${CSS.escape(cid)}"]`);
    const b = nid && col ? col.querySelector(`.shot[data-nid="${CSS.escape(nid)}"]`) : null;
    (b || col)?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: REDUCE ? "auto" : "smooth" });
  }
  plane.addEventListener("click", (e) => {
    const col = e.target.closest(".col.full");
    if (!col) return;
    const o = e.target.closest(".outr");
    if (o) { setLens(null).then(() => { readChain(col.dataset.id, o.dataset.nid).then(() => markFocus(o.dataset.nid, true)); toColumn(o.dataset.nid, col.dataset.id); }); return; }
    const b = e.target.closest(".shot");
    readChain(col.dataset.id, b ? b.dataset.nid : null).then(() => { if (b) markFocus(b.dataset.nid, true); });
  });

  // ------------------------------------------------------------------ the two views
  function setMode(m) {
    mode = m;
    document.body.classList.toggle("view-map", m === "map");
    document.body.classList.toggle("view-field", m === "field");
    $("view").setAttribute("aria-pressed", String(m === "map"));
    $("view").title = $("view").ariaLabel = m === "map" ? "Show the chutes" : "Show the map: closed chains, placed by how the machine sees each image";
    if (m === "map") { loadMap(); resize(); }
    place();
  }
  $("view").onclick = () => setMode(mode === "map" ? "field" : "map");

  // ------------------------------------------------------------------ start
  new ResizeObserver(resize).observe(canvas);
  let mapLoaded = false, looping = false, mapRun = 0;

  // ------------------------------------------------------------------ readings
  async function setLens(id) {
    lens = null;
    let missing = false;
    if (id) {
      try {
        const r = await api(`/api/reading/${encodeURIComponent(id)}`);
        const kept = new Map();
        for (const b of r.branches || []) {
          const c = fieldChains.find((x) => x.id === b.chain);
          const byId = new Map(((c && !c.shape && c.nodes) || []).map((n) => [n.id, n]));
          if (!byId.has(b.end)) continue;   // no longer in the archive (hidden since it was fixed): skipped
          const s = kept.get(c.id) || new Set();
          for (let n = byId.get(b.end); n; n = byId.get(n.parent)) s.add(n.id);
          kept.set(c.id, s);
        }
        lens = { id: r.id, title: r.title, intro: r.intro, fixed_at: r.fixed_at, kept };
      } catch { missing = true; }
    }
    const pick = $("lens");
    if (pick) pick.value = lens ? lens.id : "";
    document.body.classList.toggle("in-reading", !!lens);
    drawKey();
    if (missing) warn("That reading is not here: this is the whole archive.");
    drawField();
    mapLoaded = false; chains = [];
    if (mode === "map") loadMap();
    if (reading) readChain(reading.id, reading.focus);
    place();
  }
  const fieldKey = $("field-key").innerHTML;
  function drawKey() {
    $("field-key").classList.toggle("lens", !!lens);
    $("field-key").innerHTML = lens
      ? `<b>${esc(lens.title || "A reading")}</b><span class="when">, ${esc(new Date(lens.fixed_at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }))}</span>` +
        (lens.intro ? `<span class="intro">${esc(lens.intro)}</span>` +
          (lens.intro.length > 240 ? `<button type="button" class="more" aria-expanded="false">Read the introduction</button>` : "") : "") +
        `<span class="how">Red: the branches kept in this reading. Grey: the rest of their chains. Its end shows the whole archive there.</span>`
      : fieldKey;
  }
  $("field-key").addEventListener("click", (e) => {   // a long introduction opens in place
    const b = e.target.closest(".more"); if (!b) return;
    const open = $("field-key").classList.toggle("open");
    b.ariaExpanded = String(open); b.textContent = open ? "Fold the introduction" : "Read the introduction";
  });
  function warn(t) { $("field-key").insertAdjacentHTML("afterbegin", `<span class="warn">${esc(t)}</span><br>`); }
  function drawPick() {
    if (!readings.length) return;
    const sel = document.createElement("select");
    sel.id = "lens"; sel.className = "lens"; sel.ariaLabel = "The whole archive, or one reading of it";
    sel.append(new Option("Whole archive", ""));
    for (const r of readings) sel.append(new Option(`${r.title || "A reading"} · ${new Date(r.fixed_at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}`, r.id));
    sel.onchange = () => setLens(sel.value || null);
    $("view").before(sel);
  }
  async function loadMap() {
    if (mapLoaded) return;
    pts = []; byNode = new Map(); sel = null; hover = null; dirty = true;
    mapLoaded = true;
    const run = ++mapRun;   // a reading chosen meanwhile starts a newer run: this one stops
    let data;
    try { data = await api("/api/map"); if (run !== mapRun) return; }
    catch { $("key").textContent = "The map could not be loaded."; return; }
    chains = data.chains.filter((ch) => !ch.shape && (!lens || lens.kept.has(ch.id)));   // no place for an open chain; in a reading, its chains
    if (!chains.length) { $("key").textContent = "No chain has closed yet. The map shows closed chains only."; return; }
    if (!data.measured && !$("key").querySelector(".warn")) $("key").insertAdjacentHTML("beforeend", `<br><span class="warn">Not measured here: without the embedding model, chains are laid out by order and depth only.</span>`);
    chains.forEach((ch, c) => {
      const all = ch.nodes.map(([id, depth, , x, y, z, tx, ty, tz], i) => ({ c, i, id, depth, x, y, z, tx, ty, tz }));
      // an image taken down has no place (x null): the line jumps over it to the next placed step
      // in a reading, a step not in it has no place either
      const on = (p) => p.x != null && inLens(ch.id, p.id);
      const placed = (k) => { while (k >= 0 && !on(all[k])) k = ch.nodes[k][2]; return k >= 0 ? all[k] : null; };
      ch.nodes.forEach((n, i) => { all[i].parent = placed(n[2]); });
      ch.pts = all.filter(on);
      for (const p of ch.pts) { pts.push(p); byNode.set(p.id, p); }
    });
    dirty = true;
    if (!looping) { looping = true; requestAnimationFrame(loop); }
    if (reading) { const ci = chains.findIndex((c) => c.id === reading.id); if (ci >= 0) select(ci, reading.focus); }
  }
  (async function start() {
    const m = STATIC ? location.hash.match(/^#\/([^/]+)(?:\/([^/]+))?/)        // read before setMode rewrites the address
      : location.pathname.match(/^\/chains\/([^/]+)(?:\/([^/]+))?/);
    setMode(mode);
    let data;
    try { data = await api("/api/archive"); }
    catch { $("field-key").textContent = "The chains could not be loaded."; return; }
    fieldChains = data.chains.slice().sort((a, b) => a.created_at - b.created_at);   // open ends say being_described themselves
    if (!fieldChains.length) { $("field-key").textContent = "No chain has started yet."; return; }
    try { readings = (await api("/api/readings")).readings || []; } catch { readings = []; }
    let rid = params.get("reading");
    if (rid === null && STATIC) {   // the copy may open with one reading
      try { rid = defaultReading = (await fetch("static.json").then((r) => r.json())).default_reading || null; } catch { /* the whole archive */ }
    }
    drawPick();
    await setLens(rid);
    if (m) {
      const c = fieldChains.find((x) => x.id === m[1]);
      if (c && !c.shape) { await readChain(c.id, m[2] || null); if (m[2]) markFocus(m[2], true); toColumn(m[2], c.id); }
      else { if (c) toColumn(null, c.id); $("field-key").insertAdjacentHTML("afterbegin", `<span class="warn">${c ? "That chain is still open: it can be read once it has closed." : "That place is not in the archive."}</span><br>`); }
    }
  })();
})();
