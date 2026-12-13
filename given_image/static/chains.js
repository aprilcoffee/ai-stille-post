// All chains, as one slide going down (templates/chains.html, static/slide.css).
//
// Data: the journey API (server.py, journey.py).
//   /api/archive/random                       -> {chain, node}: where to start
//   /api/journey/<cid>?from=&limit=&via=      -> {chain: {id, title, status, steps}, more, path: [step]}
//        step: {id, depth, prompt, url, w, h, score, end, fork, being_described}
//        prompt = the words that MADE this step's image; the path starts at `from` itself
//   /api/journey/elsewhere?cid=&nid=&seen=&forks=&at=end&avoid=
//        -> {chain, node, via: fork|word|random, word?, fork?, lead: image|words, branch?}
// The line is rendered top to bottom: [words that made it] image, [words] image, ...
// Private seeds are never in a path (the server starts those chains at their first words).
(function () {
  const line = document.getElementById("line");
  const chute = document.getElementById("chute");
  const where = document.getElementById("where");
  const hint = document.getElementById("hint");
  const REDUCE = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const PAGE = 12;          // steps asked for at a time
  const KEEP = 160;         // elements kept on the page; older ones above are let go
  const seen = [];          // chain ids visited, oldest first (elsewhere prefers chains not seen)
  const forks = new Set();  // forks whose other path has been taken
  let side = 0;             // 0 left, 1 right: the next element's side
  let tail = null;          // {cid, last, more, chain, word}: where the line goes on from
  let loading = false;
  let gen = 0;              // bumped on every restart / change of chain, so late answers are dropped

  const say = (msg) => { const a = document.getElementById("announce"); a.textContent = ""; setTimeout(() => { a.textContent = msg; }, 50); };
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function words(text, word) {   // the bridge word, where it stands, is marked
    let html = esc(text);
    if (word) {
      const re = new RegExp(`\\b(${word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})\\b`, "i");
      html = html.replace(re, "<em>$1</em>");
    }
    return html;
  }
  function add(html) {
    const t = document.createElement("template");
    t.innerHTML = html.trim();
    const els = [...t.content.children];
    for (const e of els) { if (!REDUCE) e.classList.add("l-new"); line.append(e); }
    return els;
  }

  // ------------------------------------------------------------------ rendering a run of steps
  function stepsHtml(chain, path, { lead = "image", word = null } = {}) {
    let html = "";
    path.forEach((s, i) => {
      if (s.prompt) {   // the words that made it, then the image (a seed has none)
        html += `<p class="l-words ${side ? "r" : "l"}">${words(s.prompt, i <= 1 ? word : null)}</p>`;
        side ^= 1;
      }
      const rot = (((s.depth * 37 + chain.id.charCodeAt(0) * 13) % 7) - 3) * 0.6;
      const alt = s.prompt ? s.prompt : `The first image of ${chain.title}`;
      const label = `${alt}. Step ${s.depth} of ${chain.steps} in ${chain.title}. Opens another chain from here.`;
      html += `<div class="l-img ${side ? "r" : "l"}" data-cid="${esc(chain.id)}" data-nid="${esc(s.id)}" data-step="${s.depth}" data-steps="${chain.steps}" data-title="${esc(chain.title)}">` +
        `<button type="button" style="--rot:${rot}deg" aria-label="${esc(label)}"><img src="${esc(s.url)}" alt="" loading="lazy" style="--ar:${s.w || 4} / ${s.h || 3}">` +
        `<span class="tape"></span><span class="swap">Change chain</span>` +
        (s.score != null ? `<span class="stamp" aria-hidden="true">${s.score.toFixed(2)}</span>` : "") +
        `</button></div>`;
    });
    return html;
  }
  function endHtml(chain, last) {
    let p = `<p>This is where ${esc(chain.title)} is now.</p>`;
    if (chain.status === "closed") p += "<p>This chain was closed here.</p>";
    else if (last && last.being_described) p += "<p>Someone may be describing this image now.</p>";
    return `<div class="l-end">${p}</div>`;
  }
  function jumpHtml(to, why) {
    if (to.via === "fork") return `<p class="l-jump">${why === "click" ? "You took" : "Here is"} another path of this chain, from step ${to.forkDepth ?? ""}.</p>`.replace(" from step .", ".");
    if (to.via === "word") return `<p class="l-jump">${why === "click" ? "You changed chain." : "End of the chain."} It goes on with <b>“${esc(to.word)}”</b></p>`;
    return `<p class="l-jump">${why === "click" ? "You changed chain." : "End of the chain."} It goes on somewhere else.</p>`;
  }

  // ------------------------------------------------------------------ going places
  async function begin(cid, nid, { via = null, lead = "image", word = null, note = "" } = {}) {
    const my = ++gen;
    loading = true;
    try {
      const q = new URLSearchParams({ from: nid || "", limit: PAGE });
      if (via) q.set("via", via);
      const r = await api(`/api/journey/${encodeURIComponent(cid)}?${q}`);
      if (my !== gen) return;
      if (!seen.includes(r.chain.id)) seen.push(r.chain.id);
      if (seen.length > 900) seen.splice(0, seen.length - 900);
      let html = note;
      html += `<p class="l-chain ${side ? "r" : ""}">${esc(r.chain.title)}</p>`;
      html += stepsHtml(r.chain, r.path, { lead, word });
      add(html);
      tail = { cid: r.chain.id, last: r.path[r.path.length - 1], more: r.more, chain: r.chain, word };
      say(`${r.chain.title}, step ${r.path[0].depth} of ${r.chain.steps}.`);
    } finally { if (my === gen) loading = false; }
    afterAdd();
  }

  async function more() {
    if (loading || !tail) return;
    const my = gen;
    loading = true;
    try {
      if (tail.more) {
        const r = await api(`/api/journey/${encodeURIComponent(tail.cid)}?${new URLSearchParams({ from: tail.last.id, limit: PAGE + 1 })}`);
        if (my !== gen) return;
        const path = r.path.slice(1);
        if (path.length) add(stepsHtml(r.chain, path));
        tail = { ...tail, last: path.length ? path[path.length - 1] : tail.last, more: r.more && path.length > 0, chain: r.chain };
      } else {
        const end = endHtml(tail.chain, tail.last);
        const q = new URLSearchParams({ cid: tail.cid, nid: tail.last.id, seen: seen.slice(-300).join(","), forks: [...forks].join(","), at: "end" });
        if (tail.word) q.set("avoid", tail.word);
        const to = await api(`/api/journey/elsewhere?${q}`);
        if (my !== gen) return;
        add(end);
        loading = false;
        await go(to, "end");
        return;
      }
    } catch (e) {
      if (my === gen) add(`<p class="l-end">${esc(e.message)}</p>`);
      tail = null;
    } finally { if (my === gen) loading = false; }
    afterAdd();
  }

  async function go(to, why) {
    if (to.via === "fork") forks.add(to.fork);
    const forkEl = to.via === "fork" ? line.querySelector(`.l-img[data-nid="${CSS.escape(to.fork)}"]`) : null;
    to.forkDepth = forkEl ? forkEl.dataset.step : null;
    await begin(to.chain, to.node, { via: to.branch || null, lead: to.lead || "image", word: to.word || null, note: jumpHtml(to, why) });
  }

  // a click on an image: what came after it goes, and the line carries on elsewhere from this picture
  line.addEventListener("click", async (e) => {
    const b = e.target.closest(".l-img button");
    if (!b) return;
    const it = b.parentElement;
    gen++;
    let n = it.nextElementSibling;
    while (n) { const x = n.nextElementSibling; n.remove(); n = x; }
    side = it.classList.contains("r") ? 0 : 1;
    const q = new URLSearchParams({ cid: it.dataset.cid, nid: it.dataset.nid, seen: seen.slice(-300).join(","), forks: [...forks].join(",") });
    try { await go(await api(`/api/journey/elsewhere?${q}`), "click"); }
    catch (err) { add(`<p class="l-end">${esc(err.message)}</p>`); }
  });

  async function restart(note = "") {
    gen++; tail = null; side = 0;
    for (const e of [...line.children]) if (e !== chute) e.remove();
    scrollTo({ top: 0 });
    try {
      const at = await api("/api/archive/random");
      await begin(at.chain, at.node, { note });
    } catch (e) {
      add(`<p class="l-empty">${esc(e.message)}</p>`);
    }
  }

  // ------------------------------------------------------------------ the chute through every image
  let drawQueued = false;
  function drawChute() {
    if (drawQueued) return;
    drawQueued = true;
    requestAnimationFrame(() => {
      drawQueued = false;
      const box = line.getBoundingClientRect();
      const pts = [...line.querySelectorAll(".l-img button")].map((b) => {
        const r = b.getBoundingClientRect();
        return [r.left - box.left + r.width / 2, r.top - box.top + r.height / 2];
      });
      chute.style.height = line.scrollHeight + "px";
      chute.style.setProperty("--w", Math.round(Math.min(box.width * 0.13, 120)) + "px");
      let d = "";
      if (pts.length > 1) {
        d = `M ${pts[0][0]} ${pts[0][1]}`;
        for (let i = 1; i < pts.length; i++) {
          const [x0, y0] = pts[i - 1], [x1, y1] = pts[i], my = (y0 + y1) / 2;
          d += ` C ${x0} ${my}, ${x1} ${my}, ${x1} ${y1}`;
        }
      }
      for (const p of chute.querySelectorAll("path")) p.setAttribute("d", d);
    });
  }
  new ResizeObserver(drawChute).observe(line);

  // let go of what is far above, keeping what is in view where it is
  function trim() {
    const kids = [...line.children].filter((e) => e !== chute);
    if (kids.length <= KEEP) return;
    const cut = kids.slice(0, kids.length - KEEP + 30);
    const anchor = kids[kids.length - KEEP + 30];
    const before = anchor.getBoundingClientRect().top;
    cut.forEach((e) => e.remove());
    scrollBy(0, anchor.getBoundingClientRect().top - before);
  }
  function afterAdd() { trim(); drawChute(); line.append(sentinel); here(); }

  // ------------------------------------------------------------------ endless: the next run is joined on before you reach the end
  const sentinel = document.createElement("div");
  sentinel.setAttribute("aria-hidden", "true");
  new IntersectionObserver((es) => { if (es.some((x) => x.isIntersecting)) more(); }, { rootMargin: "0px 0px 1400px 0px" }).observe(sentinel);

  // ------------------------------------------------------------------ where you are (and the address)
  let lastPlace = "";
  function here() {
    const mid = innerHeight * 0.45;
    let at = null;
    for (const e of line.querySelectorAll(".l-img")) { if (e.getBoundingClientRect().bottom > mid) { at = e; break; } }
    if (!at) return;
    where.textContent = `${at.dataset.title}, step ${at.dataset.step} of ${at.dataset.steps}`;
    const place = `/chains/${at.dataset.cid}/${at.dataset.nid}`;
    if (place !== lastPlace) { lastPlace = place; try { history.replaceState(null, "", place + location.search); } catch { /* ignore */ } }
  }
  let ticking = false;
  addEventListener("scroll", () => {
    if (scrollY > 200) hint.classList.add("gone");
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(() => { ticking = false; here(); });
  }, { passive: true });
  addEventListener("resize", drawChute);

  document.getElementById("die").onclick = () => restart();
  document.getElementById("copy").onclick = async (e) => {
    const b = e.currentTarget;
    try { await navigator.clipboard.writeText(location.href); b.classList.add("done"); say("Link copied."); setTimeout(() => b.classList.remove("done"), 2000); }
    catch { say(location.href); }
  };

  // ------------------------------------------------------------------ exhibition drift (?drift=1): it scrolls by itself until touched
  if (new URLSearchParams(location.search).get("drift") && !REDUCE) {
    document.body.classList.add("drifting");
    let t0 = 0, acc = 0;
    const step = (t) => {
      if (!document.body.classList.contains("drifting")) return;
      if (t0) { acc += (t - t0) * 0.035; const px = Math.floor(acc); if (px) { scrollBy(0, px); acc -= px; } }
      t0 = t; requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
    const stop = () => document.body.classList.remove("drifting");
    for (const ev of ["wheel", "pointerdown", "keydown", "touchstart"]) addEventListener(ev, stop, { once: true, passive: true });
  }

  // ------------------------------------------------------------------ start: the address, else somewhere at random
  (async function start() {
    const m = location.pathname.match(/^\/chains\/([^/]+)(?:\/([^/]+))?/);
    if (m) {
      try {
        const r = await api(`/api/journey/${encodeURIComponent(m[1])}?${new URLSearchParams({ from: m[2] || "", limit: 1, soft: 1 })}`);
        if (!r.missing) { await begin(m[1], m[2] || null); return; }
      } catch { /* fall through */ }
      hint.innerHTML = `<span class="l-missing">That place is not in the archive.</span>${hint.innerHTML}`;
    }
    await restart();
  })();
})();
