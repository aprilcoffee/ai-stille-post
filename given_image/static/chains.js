// All chains, as a map (templates/chains.html, static/slide.css, atlas.py).
//
// Data:
//   /api/map                 -> {measured, model, chains: [{id, title, status, nodes: [node]}]}
//        node: [id, depth, parent index in this chain (-1: none shown), x, y, z, tx, ty, tz]
//        x y z: the image's place (SigLIP image embedding, projected to 3 axes, about -1..1)
//        tx ty tz: the place of the words that made it (same axes), or null
//   /api/map/chain/<cid>     -> {id, title, status, steps, private_seed, items: [step in reading order]}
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

  const say = (msg) => { const a = $("announce"); a.textContent = ""; setTimeout(() => { a.textContent = msg; }, 50); };
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const thumbUrl = (cid, nid, w = 160) => `/img/${cid}/${nid}.png?w=${w}`;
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
    read.hidden = false;
    document.body.classList.add("reading");
    resize();
    $("read-title").textContent = ch.title;
    $("read-meta").textContent = "";
    stepsEl.innerHTML = "";
    place();
    try {
      const d = await fetch(`/api/map/chain/${encodeURIComponent(ch.id)}`).then((r) => r.ok ? r.json() : Promise.reject(new Error(r.status)));
      if (sel !== ci) return;
      detail = d;
      $("read-meta").textContent = `${d.steps} ${d.steps === 1 ? "step" : "steps"}${d.status === "closed" ? ", closed" : ""}` +
        (d.private_seed ? ". The first image is private: the chain starts with words about it." : "");
      stepsEl.innerHTML = d.items.map(rowHtml).join("");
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
      `<p class="r-words">${s.prompt ? esc(s.prompt) : `<span class="r-seed">The first image.</span>`}</p>` +
      `<button class="r-img" type="button" aria-label="Show step ${s.depth} on the map"><img src="${esc(s.url)}?w=320" alt="" loading="lazy" style="aspect-ratio:${s.w || 4} / ${s.h || 3}">${score}</button>` +
      `</li>`;
  }
  function markFocus(nid, scroll) {
    focus = nid; dirty = true;
    for (const li of stepsEl.querySelectorAll(".r-step.on")) li.classList.remove("on");
    const li = stepsEl.querySelector(`.r-step[data-nid="${CSS.escape(nid)}"]`);
    if (li) { li.classList.add("on"); if (scroll) li.scrollIntoView({ block: "nearest", behavior: REDUCE ? "auto" : "smooth" }); }
    place();
  }
  function close() {
    sel = null; focus = null; detail = null; dirty = true;
    read.hidden = true;
    document.body.classList.remove("reading");
    resize();
    place();
  }
  stepsEl.addEventListener("click", (e) => {
    const li = e.target.closest(".r-step");
    if (!li) return;
    const p = byNode.get(li.dataset.nid);
    markFocus(li.dataset.nid, false);
    if (p) lookAt(p.x, p.y, p.z);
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
    const ch = sel !== null ? chains[sel] : null;
    const path = ch ? `/chains/${ch.id}${focus ? `/${focus}` : ""}` : "/chains";
    if (path !== lastPlace) { lastPlace = path; try { history.replaceState(null, "", path + location.search); } catch { /* ignore */ } }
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
  $("random").onclick = () => { if (chains.length) select(Math.floor(Math.random() * chains.length)); };
  $("copy").onclick = async (e) => {
    const b = e.currentTarget;
    try { await navigator.clipboard.writeText(location.href); b.classList.add("done"); say("Link copied."); setTimeout(() => b.classList.remove("done"), 2000); }
    catch { say(location.href); }
  };
  let drift = !!new URLSearchParams(location.search).get("drift") && !REDUCE;
  if (drift) document.body.classList.add("drifting");

  // ------------------------------------------------------------------ start
  new ResizeObserver(resize).observe(canvas);
  (async function start() {
    resize();
    let data;
    try { data = await fetch("/api/map").then((r) => r.ok ? r.json() : Promise.reject(new Error(r.status))); }
    catch { $("key").textContent = "The map could not be loaded."; return; }
    chains = data.chains.filter((ch) => !ch.shape);   // open chains come as shape only (no places); not drawn yet
    if (!chains.length) { $("key").textContent = "Nothing has been passed on yet."; return; }
    if (!data.measured) $("key").insertAdjacentHTML("beforeend", `<br><span class="warn">Not measured here: without the embedding model, chains are laid out by order and depth only.</span>`);
    chains.forEach((ch, c) => {
      ch.pts = ch.nodes.map(([id, depth, , x, y, z, tx, ty, tz], i) => ({ c, i, id, depth, x, y, z, tx, ty, tz }));
      ch.nodes.forEach((n, i) => { ch.pts[i].parent = n[2] >= 0 ? ch.pts[n[2]] : null; });
      for (const p of ch.pts) { pts.push(p); byNode.set(p.id, p); }
    });
    dirty = true;
    requestAnimationFrame(loop);
    const m = location.pathname.match(/^\/chains\/([^/]+)(?:\/([^/]+))?/);
    if (m) {
      const ci = chains.findIndex((c) => c.id === m[1]);
      if (ci >= 0) select(ci, m[2] && byNode.has(m[2]) ? m[2] : null);
      else $("key").insertAdjacentHTML("afterbegin", `<span class="warn">That place is not in the archive.</span><br>`);
    }
  })();
})();
