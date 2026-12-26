// All chains (templates/chains.html, static/slide.css, atlas.py). Two ways of looking:
//
// The chutes (first, chains-chutes.js): every chain is a red line going down.
// The map (second, ?view=map, chains-map.js): closed chains, placed by how the machine sees each image.
// This file: what both share. The chain read beside them, the address, the readings, the start.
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
//   /api/map/chain/<cid>     -> {id, title, status, steps, private_seed, items: [step in reading order]}
//   /api/readings            -> {readings: [{id, title, fixed_at, chains, branches}]}, newest first
//   /api/reading/<id>        -> {id, title, intro, fixed_at, branches: [{chain, end}]}
(function () {
  const $ = (id) => document.getElementById(id);
  const read = $("reader"), stepsEl = $("steps");
  const REDUCE = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Every address this page reads goes through these two, so a static export can map them.
  const api = (path) => fetch(STATIC ? staticPath(path) : path).then((r) => r.ok ? r.json() : Promise.reject(new Error(r.status)));
  const asset = (path) => (STATIC ? staticPath(path) : path);
  const params = new URLSearchParams(location.search);
  let mode = params.get("view") === "map" ? "map" : "field";

  // what the two views share with this file
  const page = {
    chains: [],             // from /api/archive, oldest first
    reading: null,          // {id, focus}: the chain read beside the field or the map
    lens: null,             // the reading shown: {id, title, intro, fixed_at, kept: Map chain id -> Set of step ids}; null: the whole archive
  };
  let readings = [];        // /api/readings
  let defaultReading = null; // static.json default_reading (the static copy only)
  const inLens = (cid, nid) => !page.lens || (page.lens.kept.get(cid) || new Set()).has(nid);

  const say = (msg) => { const a = $("announce"); a.textContent = ""; setTimeout(() => { a.textContent = msg; }, 50); };
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const thumbUrl = (cid, nid, w = 160) => asset(`/img/${cid}/${nid}.png?w=${w}`);
  const day = (t) => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  // how a closed chain stopped (chain.closed_by, when the archive gives it). Only "depth" walked to its end:
  // "days", "hand" and "all" stopped it on the way, drawn as a level grey bar (chains-chutes.js)
  const stopped = (c) => c.shape ? "open" : c.closed_by === "days" ? `cut on ${day(c.closed_at || c.updated_at)}` : `closed ${day(c.closed_at || c.updated_at || c.created_at)}`;
  // a step taken down (part of it): its place stays, in grey; the chain goes on below it
  const gone = (n, what) => Array.isArray(n.redacted) && n.redacted.includes(what);
  Object.assign(page, { REDUCE, api, thumbUrl, esc, gone, day, stopped, inLens, readChain, markFocus, close, setLens });
  const map = chainsMap(page), chutes = chainsChutes(page);

  // ------------------------------------------------------------------ reading a chain
  // the chain read straight down beside the field or the map
  async function readChain(cid, nid = null) {
    page.reading = { id: cid, focus: nid };
    map.choose(cid, nid);
    read.hidden = false;
    document.body.classList.add("reading");
    map.resize();
    chutes.mark();
    const known = page.chains.find((c) => c.id === cid);
    $("read-title").textContent = known ? known.title || "" : "";
    $("read-meta").textContent = "";
    stepsEl.innerHTML = "";
    place();
    try {
      const d = await api(`/api/map/chain/${encodeURIComponent(cid)}`);
      if (!page.reading || page.reading.id !== cid) return;
      $("read-title").textContent = d.title;
      const inIt = d.items.filter((s) => inLens(cid, s.id)).length;
      $("read-meta").textContent = `${d.steps} ${d.steps === 1 ? "step" : "steps"}${known ? `, ${stopped(known)}` : ""}` +
        (page.lens ? `; ${inIt} of ${d.items.length} in this reading` : "") +
        (d.private_seed ? ". The first image is private: the chain starts with words about it." : "");
      // in a reading, each run of steps not in it is folded into one line that opens it
      const steps = new Map(d.items.map((s) => [s.id, s])), walked = new Set(d.items.map((s) => s.parent));
      const row = (s) => rowHtml(s, steps, walked);
      let html = "", run = [];
      const flush = () => {
        if (!run.length) return;
        html += `<li class="r-more"><button type="button">${run.length} more ${run.length === 1 ? "step" : "steps"}, not in this reading</button></li>` +
          run.map((s) => row(s).replace('class="r-step', 'hidden class="r-out r-step')).join("");
        run = [];
      };
      for (const s of d.items) { if (inLens(cid, s.id)) { flush(); html += row(s); } else run.push(s); }
      flush();
      stepsEl.innerHTML = html;
      say(`${d.title}, ${d.steps} steps.`);
      if (nid) markFocus(nid, true);
    } catch (e) {
      $("read-meta").textContent = "This chain could not be read.";
    }
  }
  // one step: the words, then the image they made, below the image they describe (the step above).
  // A branch starts elsewhere in the list, so the image its words describe is shown again, small.
  // steps: id -> step; walked: the ids that have a step after them (the line ends at the others)
  function rowHtml(s, steps, walked) {
    const from = s.branch && steps.get(s.parent), ratio = (x) => `style="aspect-ratio:${x.w || 4} / ${x.h || 3}"`;
    const again = from ? `<div class="r-again">${from.url ? `<img src="${esc(asset(`${from.url}?w=320`))}" alt="" loading="lazy" ${ratio(from)}>` : ""}<span>Step ${from.depth} again: someone else wrote this about it.</span></div>` : "";
    const words = s.prompt ? esc(s.prompt) : gone(s, "text") ? `<span class="r-gone">Words taken down.</span>` : s.depth ? "" : `<span class="r-seed">The first image.</span>`;
    const score = s.score != null ? `<span class="r-score" title="How alike the machine finds this image and the one it was made from">${s.score.toFixed(2)}</span>` : "";
    return `<li class="r-step${s.branch ? " branch" : ""}${walked.has(s.id) ? "" : " end"}" data-nid="${esc(s.id)}">` + again +
      `<p class="r-words">${words}</p><span class="r-n">${s.depth}</span>` +
      (s.url ? `<button class="r-img" type="button" aria-label="Show step ${s.depth} on the map"><img src="${esc(asset(`${s.url}?w=960`))}" alt="" loading="lazy" ${ratio(s)}></button>`
        : `<span class="r-img gone" ${ratio(s)}>${gone(s, "image") ? "Image taken down." : ""}</span>`) + score +
      `</li>`;
  }
  function markFocus(nid, scroll) {
    map.focus(nid);
    if (page.reading) page.reading.focus = nid;
    for (const li of stepsEl.querySelectorAll(".r-step.on")) li.classList.remove("on");
    const li = stepsEl.querySelector(`.r-step[data-nid="${CSS.escape(nid)}"]`);
    if (li) { li.classList.add("on"); if (scroll) li.querySelector(".r-img").scrollIntoView({ block: "center", behavior: REDUCE ? "auto" : "smooth" }); }
    place();
  }
  function close() {
    map.clear(); page.reading = null;
    chutes.mark();
    read.hidden = true;
    document.body.classList.remove("reading");
    map.resize();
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
    markFocus(li.dataset.nid, false);
    map.look(li.dataset.nid);
    if (mode === "field") chutes.to(li.dataset.nid);
  });
  stepsEl.addEventListener("pointerover", (e) => {
    const li = e.target.closest(".r-step");
    if (li) map.hover(li.dataset.nid);
  });
  stepsEl.addEventListener("pointerleave", () => map.leave());
  $("close").onclick = close;
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !read.hidden) close();
  });

  // ------------------------------------------------------------------ the address
  let lastPlace = "";
  function place() {
    const where = page.reading ? `/${page.reading.id}${page.reading.focus ? `/${page.reading.focus}` : ""}` : "";
    const q = new URLSearchParams();
    if (mode === "map") q.set("view", "map");
    if (page.lens) q.set("reading", page.lens.id);
    else if (defaultReading) q.set("reading", "");   // the copy opens with a reading: keep "the whole archive" on reload
    const query = q.toString() ? `?${q}` : "";
    // the static copy has one page: the place goes after # (index.html#/<chain>/<step>)
    const path = STATIC ? `${location.pathname}${query}${where ? `#${where}` : ""}` : `/chains${where}${query}`;
    if (path !== lastPlace) { lastPlace = path; try { history.replaceState(null, "", path); } catch { /* ignore */ } }
  }

  // ------------------------------------------------------------------ buttons
  $("random").onclick = () => {
    if (mode === "map") { map.random(); return; }
    const closed = chutes.shown().filter((c) => !c.shape);
    if (closed.length) { const c = closed[Math.floor(Math.random() * closed.length)]; readChain(c.id); chutes.to(null, c.id); }
  };
  $("copy").onclick = async (e) => {
    const b = e.currentTarget;
    try { await navigator.clipboard.writeText(location.href); b.classList.add("done"); say("Link copied."); setTimeout(() => b.classList.remove("done"), 2000); }
    catch { say(location.href); }
  };

  // ------------------------------------------------------------------ the two views
  function setMode(m) {
    mode = m;
    document.body.classList.toggle("view-map", m === "map");
    document.body.classList.toggle("view-field", m === "field");
    $("view").setAttribute("aria-pressed", String(m === "map"));
    $("view").title = $("view").ariaLabel = m === "map" ? "Show the chutes" : "Show the map: closed chains, placed by how the machine sees each image";
    if (m === "map") { map.load(); map.resize(); }
    place();
  }
  $("view").onclick = () => setMode(mode === "map" ? "field" : "map");

  // ------------------------------------------------------------------ readings
  async function setLens(id) {
    page.lens = null;
    let missing = false;
    if (id) {
      try {
        const r = await api(`/api/reading/${encodeURIComponent(id)}`);
        const kept = new Map();
        for (const b of r.branches || []) {
          const c = page.chains.find((x) => x.id === b.chain);
          const byId = new Map(((c && !c.shape && c.nodes) || []).map((n) => [n.id, n]));
          if (!byId.has(b.end)) continue;   // no longer in the archive (hidden since it was fixed): skipped
          const s = kept.get(c.id) || new Set();
          for (let n = byId.get(b.end); n; n = byId.get(n.parent)) s.add(n.id);
          kept.set(c.id, s);
        }
        page.lens = { id: r.id, title: r.title, intro: r.intro, fixed_at: r.fixed_at, kept };
      } catch { missing = true; }
    }
    const pick = $("lens");
    if (pick) pick.value = page.lens ? page.lens.id : "";
    document.body.classList.toggle("in-reading", !!page.lens);
    drawKey();
    if (missing) warn("That reading is not here: this is the whole archive.");
    chutes.draw();
    map.reset();
    if (mode === "map") map.load();
    if (page.reading) readChain(page.reading.id, page.reading.focus);
    place();
  }
  // once no chain is open (the finished archive, the static copy) the texts no longer speak of open ones
  const fieldKey = $("field-key").innerHTML, fieldLabel = $("field").ariaLabel;
  const anyOpen = () => page.chains.some((c) => c.shape);
  function drawKey() {
    const open = anyOpen();
    $("field").ariaLabel = open ? fieldLabel : "Every chain, as a line going down, with its images.";
    $("key").querySelector(".only")?.toggleAttribute("hidden", !open);
    $("field-key").classList.toggle("lens", !!page.lens);
    $("field-key").innerHTML = page.lens
      ? `<b>${esc(page.lens.title || "A reading")}</b><span class="when">, ${esc(new Date(page.lens.fixed_at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }))}</span>` +
        (page.lens.intro ? `<span class="intro">${esc(page.lens.intro)}</span>` +
          (page.lens.intro.length > 240 ? `<button type="button" class="more" aria-expanded="false">Read the introduction</button>` : "") : "") +
        `<span class="how">Red: the branches kept in this reading. Grey: the rest of their chains. Its end shows the whole archive there.</span>`
      : open ? fieldKey
      : `Each red line is a chain, going down one step at a time. Every image after the first was made only from the words someone wrote about the one above it.<br><span class="how">Click a chain to read it.</span>`;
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
  // ------------------------------------------------------------------ while the chains run
  // Ask every 15 s, while the page is seen, whether anything changed; only then load the archive again.
  // Every chain keeps its place, so one that closes lights up where its line was; a new chain comes last.
  let changed = null;
  const latest = async () => (await api("/api/latest")).changed;
  async function live() {
    if (document.hidden) return;
    try {
      const now = await latest();
      if (now === changed) return;
      const { chains } = await api("/api/archive");
      changed = now;
      if (!page.chains.length) { if (chains.length) location.reload(); return; }
      const old = new Map(page.chains.map((c) => [c.id, c])), next = new Map(chains.map((c) => [c.id, c]));
      const news = { grown: new Set(), revealed: new Set() };
      for (const c of chains) {
        const was = old.get(c.id), had = new Set(was ? was.nodes.map((n) => n.id) : []);
        if (!was) continue;
        if (was.shape && !c.shape) news.revealed.add(c.id);
        else for (const n of c.nodes) if (!had.has(n.id)) news.grown.add(n.id);
      }
      const open = anyOpen();
      page.chains = [...page.chains.filter((c) => next.has(c.id)).map((c) => next.get(c.id)), ...chains.filter((c) => !old.has(c.id))];
      chutes.draw(news);
      if (anyOpen() !== open) drawKey();
      // shortcut: a map that is open now takes in the closed chain only after a reload, redraw it here if it is ever left running
      if (news.revealed.size && mode === "field" && !page.reading) map.reset();
      if (news.revealed.size) say(news.revealed.size === 1 ? "A chain has closed. It can be read now." : "Chains have closed. They can be read now.");
    } catch { /* asked again in a moment */ }
  }

  (async function start() {
    const m = STATIC ? location.hash.match(/^#\/([^/]+)(?:\/([^/]+))?/)        // read before setMode rewrites the address
      : location.pathname.match(/^\/chains\/([^/]+)(?:\/([^/]+))?/);
    setMode(mode);
    let data;
    if (!STATIC) {
      changed = await latest().catch(() => null);   // before the archive: what happens in between is then not missed
      setInterval(live, 15_000);
    }
    try { data = await api("/api/archive"); }
    catch { changed = null; $("field-key").textContent = "The chains could not be loaded."; return; }   // live tries again
    page.chains = data.chains.slice().sort((a, b) => !!b.shape - !!a.shape || a.created_at - b.created_at);   // open chains first; open ends say being_described themselves
    if (!page.chains.length) { $("field-key").textContent = "No chain has started yet."; return; }
    try { readings = (await api("/api/readings")).readings || []; } catch { readings = []; }
    let rid = params.get("reading");
    if (rid === null && STATIC) {   // the copy may open with one reading
      try { rid = defaultReading = (await fetch("static.json").then((r) => r.json())).default_reading || null; } catch { /* the whole archive */ }
    }
    drawPick();
    await setLens(rid);
    if (m) {
      const c = page.chains.find((x) => x.id === m[1]);
      if (c && !c.shape) { await readChain(c.id, m[2] || null); if (m[2]) markFocus(m[2], true); chutes.to(m[2], c.id); }
      else { if (c) chutes.to(null, c.id); $("field-key").insertAdjacentHTML("afterbegin", `<span class="warn">${c ? "That chain is still open: it can be read once it has closed." : "That place is not in the archive."}</span><br>`); }
    }
  })();
})();
