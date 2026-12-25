// Curating a reading (templates/curate.html). Admin only; the session holds the token.
// The chutes are drawn as in chains.js (copied here, so that file stays the engineer's): one step one
// unit down, a first child keeps its parent's lane, every other child opens a new one.
// A branch is the path from the seed to one end, named by that end: {chain, end}. Marks belong to the
// draft reading (/api/admin/reading/draft): "keep", "out", or no value (undecided). Notes belong to the
// curator and stay across readings: curator_note on a step, branch_note on the end of a branch.
// No filter and no order uses the machine's score.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const img = (cid, nid, w) => `/img/${cid}/${nid}.png?w=${w}`;
  const gone = (n, what) => Array.isArray(n.redacted) && n.redacted.includes(what);
  const day = (t) => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const say = (t) => { const a = $("announce"); a.textContent = ""; setTimeout(() => { a.textContent = t; }, 40); };
  const STOP = { depth: "reached its length", days: "cut by age", hand: "closed by hand", all: "closed with all" };

  const U = 92, LANE = { full: 136, shape: 34 }, GAP = 56, TOP = 104;   // the filters take the room chains.js leaves above its heads
  const plane = $("plane"), strip = $("strip");
  let chains = [];               // every chain, oldest first; closed ones carry .L (lanes), .ends, .byId
  let draft = { title: "", intro: "", marks: {} };
  let branches = [];             // [{c, end}] in the order the field shows them (the arrow keys)
  let sel = null;                // the branch laid out in the strip
  let stepAt = 0;                // the step the strip is at (J / L)

  // ------------------------------------------------------------------ data
  const mark = (cid, end) => (draft.marks[cid] || {})[end] || "none";
  function prepare(c) {
    if (c.shape) return c;
    const all = new Map(c.nodes.map((n) => [n.id, n]));
    const hiddenUp = (n) => { for (let m = n; m; m = all.get(m.parent)) if (m.hidden) return true; return false; };
    c.nodes = c.nodes.filter((n) => !hiddenUp(n));   // as the public sees it: a hidden step and what came after it are gone
    c.byId = new Map(c.nodes.map((n) => [n.id, n]));
    c.L = lanes(c.nodes);
    c.ends = c.nodes.filter((n) => !(c.L.kids[n.id] || []).length).sort((a, b) => c.L.at.get(a.id) - c.L.at.get(b.id));
    c.below = new Map();           // node id -> the ends under it (itself, if an end)
    const walk = (n) => { const e = (c.L.kids[n.id] || []).flatMap(walk); const out = e.length ? e : [n]; c.below.set(n.id, out); return out; };
    if (c.L.root) walk(c.L.root);
    return c;
  }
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
  const path = (c, end) => { const out = []; for (let n = c.byId.get(end); n; n = c.byId.get(n.parent)) out.unshift(n); return out; };
  // a step's state: kept if a kept branch runs through it, out if every branch through it is out
  function state(c, n) {
    const ms = c.below.get(n.id).map((e) => mark(c.id, e.id));
    return ms.includes("keep") ? "keep" : ms.every((m) => m === "out") ? "out" : "none";
  }

  // ------------------------------------------------------------------ filters
  const form = $("filters");
  function filters() {
    const f = new FormData(form), d = (s, end) => s ? new Date(s + (end ? "T23:59:59" : "T00:00:00")).getTime() / 1000 : null;
    return { chain: f.get("chain"), steps: +f.get("steps") || 0, from: d(f.get("from")), to: d(f.get("to"), true),
             by: new Set(f.getAll("by")), mark: f.get("mark"), notes: f.get("notes") === "on", gone: f.get("gone") === "on" };
  }
  function chainShown(c, F) {
    if (F.chain && c.id !== F.chain) return false;
    if (c.shape) return !F.chain && !F.from && !F.to;      // open chains: shape only, never marked
    const t = c.closed_at || c.updated_at || c.created_at;
    if ((F.from && t < F.from) || (F.to && t > F.to)) return false;
    return !c.closed_by || F.by.has(c.closed_by);
  }
  function branchShown(c, end, F) {
    if (end.depth < F.steps) return false;
    if (F.mark && mark(c.id, end.id) !== F.mark) return false;
    const p = path(c, end.id);
    if (F.notes && !(end.branch_note || p.some((n) => n.curator_note))) return false;
    if (F.gone && !p.some((n) => n.redacted && n.redacted.length)) return false;
    return true;
  }
  const filtering = () => { const F = filters(); return !!(F.chain || F.steps || F.from || F.to || F.by.size < 4 || F.mark || F.notes || F.gone); };

  // ------------------------------------------------------------------ the field
  const div = (cls, css, html = "") => { const d = document.createElement("div"); d.className = cls; d.style.cssText = css; d.innerHTML = html; return d; };
  function draw() {
    const F = filters();
    plane.textContent = ""; branches = [];
    let x = 40, deepest = 0;
    for (const c of chains) {
      if (!chainShown(c, F)) continue;
      const L = c.L || lanes(c.nodes), lw = c.shape ? LANE.shape : LANE.full;
      const col = div(`col${c.shape ? " shape" : " full"}${sel && sel.c === c ? " sel" : ""}`, `left:${x}px;width:${L.count * lw}px`);
      col.dataset.id = c.id;
      const lx = (n) => L.at.get(n.id) * lw, ly = (n) => TOP + n.depth * U;
      const shownEnds = c.shape ? [] : c.ends.filter((e) => branchShown(c, e, F));
      const onPath = new Set(sel && sel.c === c ? path(c, sel.end).map((n) => n.id) : []);
      const cls = (n) => {
        if (c.shape) return "";
        const k = [state(c, n)];
        if (!c.below.get(n.id).some((e) => shownEnds.includes(e))) k.push("faded");
        if (onPath.size && !onPath.has(n.id)) k.push("off");
        return " " + k.join(" ");
      };
      for (const n of c.nodes) {
        const p = c.nodes.find((m) => m.id === n.parent);
        if (!p) continue;
        if (L.at.get(p.id) !== L.at.get(n.id)) col.append(div(`seg${cls(n)}`, `left:${lx(p)}px;top:${ly(p)}px;width:${lx(n) - lx(p) + 2}px;height:2px`));
        col.append(div(`seg${cls(n)}`, `left:${lx(n)}px;top:${ly(p)}px;width:2px;height:${ly(n) - ly(p)}px`));
      }
      for (const n of c.nodes) {
        deepest = Math.max(deepest, n.depth);
        const end = !(L.kids[n.id] || []).length;
        if (c.shape) {
          if (end) col.append(div(`end ${n.being_described ? "now" : "wait"}`, `left:${lx(n)}px;top:${ly(n)}px`));
          else col.append(div("tick", `left:${lx(n) - 3}px;top:${ly(n)}px`));
          continue;
        }
        const at = `left:${lx(n) + 12}px;top:${ly(n) - 34}px`;
        if (gone(n, "image")) col.append(div(`shot gone${cls(n)}`, at, "Image taken down."));
        else if (n.private && !n.url) col.append(div(`hush${cls(n)}`, `left:${lx(n) - 5}px;top:${ly(n) - 6}px`));
        else {
          const b = document.createElement("button");
          b.type = "button"; b.className = `shot${cls(n)}${sel && sel.c === c && n.id === sel.end ? " on" : ""}`; b.dataset.nid = n.id;
          b.style.cssText = at; b.tabIndex = -1;
          b.setAttribute("aria-label", `${c.title}, step ${n.depth}`);
          b.innerHTML = `<img src="${esc(img(c.id, n.id, 160))}" alt="" loading="lazy">`;
          col.append(b);
        }
        if (end) {
          const m = mark(c.id, n.id), b = document.createElement("button");
          b.type = "button"; b.className = `mark ${m}${cls(n).replace(/ (keep|out|none)/, "")}${sel && sel.c === c && sel.end === n.id ? " cur" : ""}`;
          b.dataset.end = n.id;
          b.style.cssText = `left:${lx(n)}px;top:${ly(n) + 40}px`;
          b.setAttribute("aria-label", `${c.title}, branch ending at step ${n.depth}: ${{ keep: "kept", out: "out", none: "undecided" }[m]}. Choose to change.`);
          col.append(b);
        }
      }
      for (const e of shownEnds) branches.push({ c, end: e.id });
      col.append(div("col-head", "", c.shape
        ? `<span>Open since ${day(c.created_at)}</span><span>nothing to mark yet</span>`
        : `<b>${esc(c.title || "")}</b><span>${esc(`closed ${day(c.closed_at || c.updated_at || c.created_at)}`)}${c.closed_by ? ` · ${STOP[c.closed_by] || c.closed_by}` : ""}</span>`));
      plane.append(col);
      x += Math.max(L.count * lw, c.shape ? 120 : 190) + GAP;
    }
    plane.style.width = `${x}px`;
    plane.style.height = `${TOP + (deepest + 1) * U + 60}px`;
    count();
  }
  function count() {
    let keep = 0, out = 0, none = 0; const kc = new Set();
    for (const c of chains) if (!c.shape) for (const e of c.ends) {
      const m = mark(c.id, e.id);
      if (m === "keep") { keep++; kc.add(c.id); } else if (m === "out") out++; else none++;
    }
    const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "es"}`;
    $("count").innerHTML = `<b>Kept ${plural(keep, "branch")}</b> in ${kc.size} chain${kc.size === 1 ? "" : "s"} · ${none} undecided · ${out} out` +
      (filtering() ? ` <span class="showing">· showing ${branches.length}</span>` : "");
    return { keep, chains: kc.size };
  }

  plane.addEventListener("click", (e) => {
    const col = e.target.closest(".col.full"); if (!col) return;
    const c = chains.find((x) => x.id === col.dataset.id);
    const m = e.target.closest(".mark");
    if (m) { const next = { none: "keep", keep: "out", out: "none" }[mark(c.id, m.dataset.end)]; open(c, m.dataset.end); setMark(next); return; }
    const s = e.target.closest(".shot");
    if (s) { const n = c.byId.get(s.dataset.nid); open(c, c.below.get(n.id)[0].id, n.depth); return; }   // its first branch down
    open(c, c.ends[0].id);
  });

  // ------------------------------------------------------------------ marks
  async function setMark(m) {
    if (!sel) return;
    const { c, end } = sel, before = mark(c.id, end);
    if (m === before) return;
    const put = (v) => { draft.marks[c.id] ||= {}; if (v === "none") delete draft.marks[c.id][end]; else draft.marks[c.id][end] = v; };
    put(m); draw(); drawMarks();
    say(`Branch ${{ keep: "kept", out: "left out", none: "undecided" }[m]}.`);
    try { await api("/api/admin/reading/draft/mark", { json: { chain: c.id, end, mark: m === "none" ? null : m } }); }
    catch (err) { put(before); draw(); drawMarks(); say(`Not saved: ${err.message}`); }
  }
  for (const b of strip.querySelectorAll(".marks button")) b.onclick = () => setMark(b.dataset.mark);
  function drawMarks() {
    const m = sel ? mark(sel.c.id, sel.end) : "";
    for (const b of strip.querySelectorAll(".marks button")) b.setAttribute("aria-checked", String(b.dataset.mark === m));
    strip.dataset.mark = m;
  }

  // ------------------------------------------------------------------ the strip: one branch, left to right
  function open(c, end, depth = 0) {
    sel = { c, end }; strip.hidden = false; document.body.classList.add("stripping");
    const p = path(c, end), e = p[p.length - 1];
    $("strip-title").innerHTML = `${esc(c.title)} <span>branch ending at step ${e.depth}, ${c.ends.length} branch${c.ends.length === 1 ? "" : "es"} in this chain</span>`;
    const words = (n) => n.kind === "seed" ? `<p class="w seed">The first image.</p>`
      : gone(n, "text") ? `<p class="w gone">Words taken down.</p>` : `<p class="w">${esc(n.prompt)}</p>`;
    const pic = (n) => gone(n, "image") ? `<div class="p gone">Image taken down.</div>`
      : n.private && !n.url ? `<div class="p gone">A private seed.</div>`
      : `<img class="p" src="${esc(img(c.id, n.id, 320))}" alt="Step ${n.depth}" loading="lazy">`;
    $("steps").innerHTML = p.map((n) => `<li data-nid="${n.id}"><span class="d">${n.depth}</span><div class="pair">${words(n)}${pic(n)}</div>` +
      `<textarea data-k="curator_note" rows="2" placeholder="Note on this step" aria-label="Note on step ${n.depth}">${esc(n.curator_note || "")}</textarea></li>`).join("") +
      `<li class="bn" data-nid="${e.id}"><span class="d">Branch</span><textarea data-k="branch_note" rows="6" placeholder="Note on this branch" aria-label="Note on this branch">${esc(e.branch_note || "")}</textarea></li>`;
    stepAt = Math.max(0, p.findIndex((n) => n.depth === depth));
    drawMarks(); draw(); toStep(stepAt, false);
    plane.querySelector(".col.sel .mark.cur")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  function toStep(i, smooth = true) {
    const li = $("steps").children; if (!li.length) return;
    stepAt = Math.max(0, Math.min(li.length - 1, i));
    li[stepAt].scrollIntoView({ block: "nearest", inline: "start", behavior: smooth ? "smooth" : "auto" });
  }
  $("strip-close").onclick = () => { sel = null; strip.hidden = true; document.body.classList.remove("stripping"); draw(); };
  $("steps").addEventListener("change", async (e) => {
    const t = e.target.closest("textarea"); if (!t || !sel) return;
    const nid = t.closest("li").dataset.nid, n = sel.c.byId.get(nid), k = t.dataset.k, v = t.value.trim();
    try { await api(`/api/admin/nodes/${sel.c.id}/${nid}`, { json: { [k]: v } }); n[k] = v; t.classList.add("saved"); setTimeout(() => t.classList.remove("saved"), 1200); }
    catch (err) { say(`Note not saved: ${err.message}`); t.classList.add("error"); }
  });

  // ------------------------------------------------------------------ keys
  addEventListener("keydown", (e) => {
    if (e.target.closest?.("input, textarea, select, dialog") || e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === "escape" && sel) return $("strip-close").click();
    if (["arrowleft", "arrowright"].includes(k) && branches.length) {
      const i = sel ? branches.findIndex((b) => b.c === sel.c && b.end === sel.end) : -1;
      const b = branches[(i + (k === "arrowright" ? 1 : -1) + branches.length) % branches.length];
      e.preventDefault(); return open(b.c, b.end);
    }
    if (!sel) return;
    if (k === "k") setMark("keep"); else if (k === "o") setMark("out"); else if (k === "u") setMark("none");
    else if (k === "j") toStep(stepAt - 1); else if (k === "l") toStep(stepAt + 1);
  });

  // ------------------------------------------------------------------ fixing the reading
  const dlg = $("fix");
  $("btn-fix").onclick = () => {
    const { keep, chains: n } = count();
    $("fix-count").textContent = keep ? `${keep} kept branch${keep === 1 ? "" : "es"} in ${n} chain${n === 1 ? "" : "s"}. Undecided and left-out branches are not in it.` : "No branch is kept yet.";
    dlg.querySelector("[name=title]").value = draft.title || "";
    dlg.querySelector("[name=intro]").value = draft.intro || "";
    dlg.querySelector("[value=fix]").disabled = !keep;
    dlg.showModal();
  };
  dlg.addEventListener("close", async () => {
    if (dlg.returnValue !== "fix") return;
    const title = dlg.querySelector("[name=title]").value.trim(), intro = dlg.querySelector("[name=intro]").value.trim();
    try {
      await api("/api/admin/reading/draft", { json: { title, intro } });
      Object.assign(draft, { title, intro });
      const r = await api("/api/admin/reading/draft/fix", { method: "POST" });
      say(`Fixed as the reading of ${r.id}.`);
      $("btn-fix").textContent = `Fixed: ${r.id} · fix again`;
    } catch (err) { say(`Not fixed: ${err.message}`); }
  });

  form.addEventListener("input", draw);
  form.addEventListener("reset", () => setTimeout(draw));

  // ------------------------------------------------------------------ start
  (async () => {
    try {
      const [a, d] = await Promise.all([api("/api/archive"), api("/api/admin/reading/draft")]);
      draft = { title: "", intro: "", marks: {}, ...d };
      chains = a.chains.sort((x, y) => x.created_at - y.created_at).map(prepare);
      const sel = form.querySelector("[name=chain]");
      for (const c of chains) if (!c.shape) sel.append(new Option(c.title || c.id, c.id));
      draw();
    } catch (err) { $("count").textContent = `Could not load: ${err.message}`; }
  })();
})();
