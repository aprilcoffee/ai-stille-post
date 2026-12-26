// The chutes in /chains (the first view): every chain is a red line going down, one step = one unit, so all
// chains share one vertical axis. A chain still open is its shape only: a bare red line, its forks and its
// ends (dashed square: waiting; red dot: someone is describing it now). Nothing on an open chain looks
// finished: no ticks, and an end that has reached its length (node.full) gets no marker at all.
// A closed chain is public whole: its images sit on the line, and a click reads it beside the field.
// How a closed chain stopped is drawn at each end: a short red bar (it reached its length) or a
// short grey bar (stopped on the way: by age, by hand, or when the work ended).
// page: what chains.js shares (the chains, the chain being read, the reading shown, the addresses).
function chainsChutes(page) {
  const { esc, gone, day, stopped, thumbUrl } = page;
  const $ = (id) => document.getElementById(id);
  const U = 92;                       // px per step, the same for every chain
  const LANE = { full: 136, shape: 34 }, GAP = 56, TOP = 150;
  const plane = $("plane");
  function since(t) {
    const h = (Date.now() / 1000 - t) / 3600;
    return h < 1 ? "under an hour" : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`;
  }
  // stopped on the way (chain.closed_by): a level grey bar
  const CUT_TITLE = { days: "Cut by age: closed before it reached its length", hand: "Closed by hand before it reached its length", all: "Closed when the work ended" };

  const div = (cls, css, html = "") => { const d = document.createElement("div"); d.className = cls; d.style.cssText = css; d.innerHTML = html; return d; };

  // the chains on the field: all of them, or those with a kept branch in the reading
  const shown = () => page.lens ? page.chains.filter((c) => page.lens.kept.has(c.id)) : page.chains;
  // news (chains.js live): what happened since the last drawing. grown: ids of new steps, their line is seen
  // growing; revealed: ids of chains that have just closed, their images light from the top down.
  function drawField(news = { grown: new Set(), revealed: new Set() }) {
    const field = $("field"), left = (col) => parseFloat(col.style.left);
    const first = [...plane.children].find((col) => left(col) + parseFloat(col.style.width) > field.scrollLeft);   // stays where it is on the screen
    plane.textContent = "";
    let x = 40, deepest = 0;
    for (const c of shown()) {
      const L = lanes(c.nodes), lw = c.shape ? LANE.shape : LANE.full;
      const out = (n) => !page.inLens(c.id, n.id);
      const col = div(`col${c.shape ? " shape" : " full"}`, `left:${x}px;width:${L.count * lw}px`);
      col.dataset.id = c.id;
      const lx = (n) => L.at.get(n.id) * lw, ly = (n) => TOP + n.depth * U;
      for (const n of c.nodes) {
        const p = c.nodes.find((m) => m.id === n.parent);
        if (!p) continue;
        const fork = L.at.get(p.id) !== L.at.get(n.id), grow = news.grown.has(n.id);
        const seg = (out(n) ? "seg out" : "seg") + (grow ? fork ? " grow late" : " grow" : "");
        if (fork) col.append(div(grow ? "seg grow across" : seg, `left:${lx(p)}px;top:${ly(p)}px;width:${lx(n) - lx(p) + 2}px;height:2px`));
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
          const lit = news.revealed.has(c.id);
          b.innerHTML = `<img src="${esc(thumbUrl(c.id, n.id, 240))}" alt="" ${lit ? `class="lit" style="animation-delay:${n.depth * .5}s"` : 'loading="lazy"'}>`;
          col.append(b);
        } else if (!c.shape && gone(n, "image")) col.append(div("shot gone", `left:${lx(n) + 12}px;top:${ly(n) - 34}px`, "Image taken down."));
        else if (!c.shape && n.private) col.append(div("hush", `left:${lx(n) - 5}px;top:${ly(n) - 6}px`));
        else if (!end && !c.shape) col.append(div("tick", `left:${lx(n) - 3}px;top:${ly(n)}px`));
        if (end && !(c.shape && n.full)) {   // a full end on an open chain says nothing until the chain is revealed
          const kind = c.shape ? (n.being_described ? "now" : "wait") : CUT_TITLE[c.closed_by] ? "cut" : "bar";
          const e = div(`end ${kind}`, `left:${lx(n)}px;top:${ly(n) + (c.shape ? 0 : 40)}px`);
          if (news.grown.has(n.id)) e.classList.add("lands");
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
    const same = first && plane.querySelector(`.col[data-id="${CSS.escape(first.dataset.id)}"]`);
    if (same) field.scrollLeft += left(same) - left(first);
    markColumn();
  }
  function markColumn() {
    for (const c of plane.querySelectorAll(".col.on")) c.classList.remove("on");
    for (const b of plane.querySelectorAll(".shot.on")) b.classList.remove("on");
    if (!page.reading) return;
    const col = plane.querySelector(`.col[data-id="${CSS.escape(page.reading.id)}"]`);
    if (col) col.classList.add("on");
    if (page.reading.focus && col) { const b = col.querySelector(`.shot[data-nid="${CSS.escape(page.reading.focus)}"]`); if (b) b.classList.add("on"); }
  }
  function toColumn(nid, cid = page.reading && page.reading.id) {
    markColumn();
    const col = cid && plane.querySelector(`.col[data-id="${CSS.escape(cid)}"]`);
    const b = nid && col ? col.querySelector(`.shot[data-nid="${CSS.escape(nid)}"]`) : null;
    (b || col)?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: page.REDUCE ? "auto" : "smooth" });
  }
  plane.addEventListener("click", (e) => {
    const col = e.target.closest(".col.full");
    if (!col) return;
    const o = e.target.closest(".outr");
    if (o) { page.setLens(null).then(() => { page.readChain(col.dataset.id, o.dataset.nid).then(() => page.markFocus(o.dataset.nid, true)); toColumn(o.dataset.nid, col.dataset.id); }); return; }
    const b = e.target.closest(".shot");
    page.readChain(col.dataset.id, b ? b.dataset.nid : null).then(() => { if (b) page.markFocus(b.dataset.nid, true); });
  });

  return { draw: drawField, mark: markColumn, to: toColumn, shown };
}
