// All chains as trees. Used by /chains and, with admin controls, by /admin.
const ADMIN = document.body.dataset.admin === "1";
// A lock: at least LOCK_MIN_STEPS consecutive steps whose image-to-image similarity to the
// image before is at least LOCK_MIN_SIM. Such a run is shown as one band, not as N lines.
const LOCK_MIN_SIM = 0.93;
const LOCK_MIN_STEPS = 4;
// The turn: the step with the lowest similarity to the image before, i.e. the largest single
// change. Step 1 is left out by default: the seed is a photograph and every first step drops
// (the particular becomes generic), so it would win in every chain and say nothing about it.
const TURN_SKIP_FIRST = true;
const TURN_MIN_SCORED = 3;   // need at least this many scored steps to call one the turn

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

// A step reads left to right as the act happened: the words someone wrote about the
// image before, then the image made from those words. The seed has no words before it.
function stepCard(chain, n, isEnd) {
  const thumb = el("button", { class: "thumb", type: "button", "aria-label": `Open ${n.kind === "seed" ? "seed image" : "step " + n.depth}`,
                   onclick: (e) => openDetail(chain, n, e.currentTarget.querySelector("img")) },
      el("img", { src: withToken(n.url), loading: "lazy", alt: words(n) }));
  const text = el("p", { class: "words" }, words(n));
  return el("div", { class: `step ${n.kind}${isEnd && n.kind !== "seed" ? " end" : ""}${n.hidden ? " is-hidden" : ""}` },
    ...(n.kind === "seed" ? [thumb, n.note ? text : null] : [text, thumb]),
    ADMIN && n.kind !== "seed" ? el("div", { class: "admin" },
      el("button", { class: "small quiet", type: "button", onclick: () => setHidden(chain, n, !n.hidden) },
        n.hidden ? "Show again" : "Hide")) : null);
}

function renderBranch(chain, kids, n) {
  const children = kids[n.id] || [];
  const row = el("div", { class: "branch" }, stepCard(chain, n, children.length === 0));
  if (!children.length) {
    if (chain.status === "open" && !n.hidden) row.append(el("div", { class: "waiting" }, "next person"));
  } else if (children.length === 1) {
    row.append(renderBranch(chain, kids, children[0]));
  } else {
    row.append(el("div", { class: "fork" }, children.map((c) => renderBranch(chain, kids, c))));
  }
  return row;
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
const simOf = (n) => (n && n.scores && n.scores.similarity != null ? n.scores.similarity : null);

// Lock runs inside one line of descent: [startIndex, endIndex] pairs, inclusive.
function findLocks(nodes) {
  const out = [];
  let start = -1;
  nodes.forEach((n, i) => {
    const s = simOf(n);
    const held = n.kind !== "seed" && s != null && s >= LOCK_MIN_SIM;
    if (held && start < 0) start = i;
    if (!held && start >= 0) { if (i - start >= LOCK_MIN_STEPS) out.push([start, i - 1]); start = -1; }
  });
  if (start >= 0 && nodes.length - start >= LOCK_MIN_STEPS) out.push([start, nodes.length - 1]);
  return out;
}

// The step where the chain turned: the largest single change (lowest similarity to the image before).
function findTurn(chain) {
  const scored = chain.nodes.filter((n) => n.kind !== "seed" && simOf(n) != null && !(TURN_SKIP_FIRST && n.depth === 1));
  if (scored.length < TURN_MIN_SCORED) return null;
  return scored.reduce((a, b) => (simOf(b) < simOf(a) ? b : a)).id;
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
  index.set(chain.id, { chain, kids, runs, nextOf, addrOf, runOf });
}

function threadLine(chain, n, isEnd, turnId) {
  const sim = simOf(n);
  const addr = index.get(chain.id).addrOf.get(n.id);
  const img = el("button", { class: "thumb", type: "button", "aria-label": `Open ${n.kind === "seed" ? "the seed image" : "step " + n.depth}`,
                 onclick: (e) => openDetail(chain, n, e.currentTarget.querySelector("img")) },
    el("img", { src: withToken(n.url), loading: "lazy", alt: words(n) }));
  const turn = n.id === turnId;
  return el("li", { class: `tline ${n.kind}${isEnd ? " end" : ""}${n.hidden ? " is-hidden" : ""}${turn ? " turn" : ""}`,
                    id: `step-${n.id}`, "data-depth": n.depth, "data-sim": sim != null ? sim : null, "data-addr": addr },
    el("p", { class: "meta" }, el("a", { class: "addr", href: `#${addr}`,
        onclick: (e) => { e.preventDefault(); openDetail(chain, n, img.querySelector("img")); } }, stepLabel(n)),
      sim != null ? el("span", {}, " · ", el("span", { class: "num" }, sim.toFixed(2))) : null,
      turn ? el("span", { class: "visually-hidden" }, ", the largest change in this chain") : null),
    n.kind === "seed"
      ? el("p", { class: "words seed-words" }, n.note || "The seed image. Nobody described it; the chain starts here.")
      : el("p", { class: "words" }, n.prompt),
    el("div", { class: "pic" }, img),
    ADMIN && n.kind !== "seed" ? el("div", { class: "admin" },
      el("button", { class: "small quiet", type: "button", onclick: () => setHidden(chain, n, !n.hidden) },
        n.hidden ? "Show again" : "Hide")) : null);
}

// A lock band: N steps in which the image barely changed, shown as one line. The first and
// the last words stay whole and readable; the images are stacked like a riffled deck; the
// button opens all N lines in place.
function lockBand(chain, nodes, isEnd, turnId) {
  const first = nodes[0], last = nodes[nodes.length - 1];
  const key = first.id;
  const listId = `lock-${first.id}`;
  const open = expandedLocks.has(key);
  const sims = nodes.map(simOf);
  const lo = Math.min(...sims);
  const inner = el("ol", { class: "thread lock-steps", id: listId, hidden: open ? null : "" },
    nodes.map((n) => threadLine(chain, n, isEnd && n === last, turnId)));
  const deckImgs = nodes.length > 7 ? nodes.filter((_, i) => i % Math.ceil(nodes.length / 7) === 0 || i === nodes.length - 1) : nodes;
  const toggle = el("button", { class: "link lock-toggle", type: "button", "aria-expanded": String(open), "aria-controls": listId,
    onclick: () => {
      const now = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", String(now));
      inner.hidden = !now;
      band.classList.toggle("is-open", now);
      toggle.textContent = now ? `Fold the ${nodes.length} steps again` : `Read all ${nodes.length} steps`;
      if (now) expandedLocks.add(key); else expandedLocks.delete(key);
    } }, open ? `Fold the ${nodes.length} steps again` : `Read all ${nodes.length} steps`);
  const band = el("li", { class: `tline lock${open ? " is-open" : ""}${isEnd ? " end" : ""}`, id: `lock-band-${first.id}`,
                          "data-from": first.depth, "data-to": last.depth, "data-steps": nodes.length },
    el("p", { class: "meta" }, `steps ${first.depth}–${last.depth}`, el("span", {}, " · ", el("span", { class: "num" }, `≥${lo.toFixed(2)}`))),
    el("div", { class: "lock-body" },
      el("p", { class: "lock-head" }, `${nodes.length} steps, nearly unchanged`),
      el("div", { class: "lock-summary" },
        el("p", { class: "lock-label" }, stepLabel(first)),
        el("p", { class: "words" }, first.prompt),
        el("p", { class: "lock-label" }, stepLabel(last)),
        el("p", { class: "words" }, last.prompt))),
    el("div", { class: "pic deck", "aria-hidden": "true", style: `--n:${deckImgs.length}` },
      deckImgs.map((n, i) => el("img", { src: withToken(n.url), loading: "lazy", alt: "", style: `--i:${i}` }))),
    toggle,
    inner);
  return band;
}

function threadItems(chain, run, isLastRun, turnId) {
  const nodes = run.nodes, last = nodes[nodes.length - 1];
  const locks = findLocks(nodes);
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
  const runs = index.get(chain.id).runs;
  const open = chain.status === "open";
  const turnId = findTurn(chain);
  return el("div", { class: "thread-view" }, runs.map((run, i) => {
    const last = run.nodes[run.nodes.length - 1];
    const list = el("ol", { class: "thread" },
      threadItems(chain, run, i === runs.length - 1, turnId),
      open && !last.hidden ? el("li", { class: "tline waiting-line" },
        el("p", { class: "meta" }, `step ${last.depth + 1}`),
        el("p", { class: "words next-words" }, "Given to whoever comes next."),
        el("div", { class: "pic" }, el("div", { class: "waiting" }, "next person"))) : null);
    if (i === 0) return list;
    return el("section", { class: "thread-branch", "aria-label": `Branch from ${stepLabel(run.from)}` },
      el("p", { class: "branch-head" },
        el("img", { src: withToken(run.from.url), loading: "lazy", alt: "" }),
        el("span", {}, `Branch from ${stepLabel(run.from)}: a second person was given the same image.`)),
      list);
  }));
}

// A small line drawing of the chain's shape for the margin: one dot per step, top to bottom,
// one column per branch. It is an index of the thread, not a second reading surface.
function treeIndex(kids, seed) {
  const runs = threadRuns(kids, seed);
  const lane = new Map();
  runs.forEach((r, i) => r.nodes.forEach((n) => lane.set(n.id, i)));
  const maxDepth = Math.max(...runs.flatMap((r) => r.nodes.map((n) => n.depth)));
  const dy = Math.max(3, Math.min(8, 220 / Math.max(1, maxDepth))), dx = 9;
  const w = dx * (runs.length - 1) + 8, h = dy * maxDepth + 8;
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `-4 -4 ${w} ${h}`);
  svg.setAttribute("width", w); svg.setAttribute("height", h);
  svg.setAttribute("class", "tree-index"); svg.setAttribute("aria-hidden", "true");
  const pos = (n) => [lane.get(n.id) * dx, n.depth * dy];
  let d = "";
  runs.forEach((r) => {
    const pts = (r.from ? [r.from, ...r.nodes] : r.nodes).map(pos);
    d += "M" + pts.map((p) => p.join(" ")).join(" L");
  });
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", d);
  svg.append(path);
  return svg;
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
        seed ? treeIndex(kids, seed) : null,
        ADMIN ? adminChainControls(chain) : null)),
    seed ? renderThread(chain, kids, seed) : null,
    el("div", { class: "tree" }, seed ? renderBranch(chain, kids, seed) : null));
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
  return el("figure", { class: `d-fig ${cls}` },
    el("img", { src: withToken(node.url), alt: cls === "d-before" ? `The image before: ${words(node)}` : words(node) }),
    el("figcaption", {}, caption));
}

function renderDetail(chainId, nodeId) {
  const { ix, n, prev, next, others } = stepNeighbours(chainId, nodeId);
  const chain = ix.chain;
  const d = document.getElementById("detail");
  const s = n.scores;
  const addr = ix.addrOf.get(n.id);
  const go = (x) => () => showStep(chainId, x.id, { replace: true });
  const prevBtn = el("button", { class: "link d-prev", type: "button", disabled: prev ? null : "",
    "aria-label": prev ? `Previous: ${stepLabel(prev)}` : "No previous step", onclick: prev ? go(prev) : null },
    "← ", prev ? stepLabel(prev) : "");
  const nextBtn = el("button", { class: "link d-next", type: "button", disabled: next ? null : "", autofocus: next ? "" : null,
    "aria-label": next ? `Next: ${stepLabel(next)}` : "No next step", onclick: next ? go(next) : null },
    next ? stepLabel(next) : (chain.status === "open" ? "given to whoever comes next" : "the chain ends here"), next ? " →" : "");
  d.replaceChildren(
    el("div", { class: "detail-bar" },
      el("p", { class: "where" }, el("span", {}, chain.title), " · ", el("span", { class: "d-step" }, stepLabel(n)),
        el("a", { class: "d-addr", href: `#${addr}` }, `#${addr}`)),
      el("nav", { class: "d-nav", "aria-label": "Along the chain" }, prevBtn, nextBtn,
        el("button", { class: "link detail-close", type: "button", autofocus: next ? null : "", onclick: () => d.close() }, "Close"))),
    el("div", { class: `detail-body${n.kind === "seed" ? " is-seed" : ""}` },
      el("div", { class: "d-pair" },
        prev ? detailFigure(prev, prev.kind === "seed" ? "the seed image, which this person was given"
                                                       : `${stepLabel(prev)}, the image this person was given`, "d-before") : null,
        detailFigure(n, n.kind === "seed" ? "the seed image" : `${stepLabel(n)}, made from these words alone`, "d-after")),
      n.kind === "seed"
        ? el("blockquote", { class: "seed-note" }, n.note || "The seed image. Nobody described it; the chain starts here.")
        : el("blockquote", { class: "d-words" }, n.prompt),
      el("p", { class: "d-meta" },
        s && s.similarity != null ? el("span", {}, el("span", { class: "rating-value" }, s.similarity.toFixed(2)),
          "image-to-image similarity to the image before, SigLIP 2 · ") : null,
        fmtTime(n.created_at),
        ADMIN && n.drafts_made != null ? ` · ${n.drafts_made} ${n.drafts_made === 1 ? "try" : "tries"}, ${Math.max(1, Math.round(n.seconds_spent / 60))} min` : null),
      others.length ? el("p", { class: "d-branches" }, "This image was also given to ",
        others.length === 1 ? "another person: " : `${others.length} other people: `,
        others.map((o, i) => [i ? ", " : "", el("a", { href: `#${ix.addrOf.get(o.id)}`,
          onclick: (e) => { e.preventDefault(); showStep(chainId, o.id, { replace: true }); } }, `${stepLabel(o)} on a branch`)]), ".") : null));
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
  const d = renderDetail(chainId, nodeId);
  if (addr && location.hash !== `#${addr}`) {
    if (replace || !push) history.replaceState({ step: addr }, "", `#${addr}`);
    else { history.pushState({ step: addr }, "", `#${addr}`); detailState.pushed = true; }
  }
  if (!wasOpen) d.showModal();
  if (wasOpen && replace) {
    // keep focus on the control that was used, so the walk can continue from the keyboard
    const used = document.activeElement && document.activeElement.classList;
    const want = used && used.contains("d-prev") ? ".d-prev" : used && used.contains("d-next") ? ".d-next" : null;
    const target = (want && d.querySelector(`${want}:not([disabled])`)) || d.querySelector(".d-nav button:not([disabled])");
    target.focus();
  }
  // Grow the image out of the thumbnail that was clicked.
  const big = d.querySelector(".d-after img");
  if (from) flipFrom(big, from, { duration: MOTION.settle, ease: ease("arrive") });
  if (!wasOpen) animateIn(d.querySelector(".detail-body"), { opacity: [0, 1] },
    { duration: MOTION.quick, ease: ease("cross") });  // no delay: a delay hid the image while it flew
}

function openDetail(chain, n, fromImg) { showStep(chain.id, n.id, { fromImg }); }

// Scroll the thread to a step, opening its lock band if it is folded inside one.
function revealStep(nodeId, focus = false) {
  const line = document.getElementById(`step-${nodeId}`);
  if (!line) return;
  const lockList = line.closest(".lock-steps");
  if (lockList && lockList.hidden) lockList.closest(".tline.lock").querySelector(".lock-toggle").click();
  if (document.body.classList.contains("compact")) setSize("read");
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
  // back in the thread at the step last read (the "Images only" view is left as it is)
  if (st && st.nodeId && !document.body.classList.contains("compact")) revealStep(st.nodeId, true);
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
  const chains = renderChainsInto(data.chains);
  // Steps that arrived since the last refresh (someone just added them) fade in.
  const ids = new Set(chains.flatMap((c) => c.nodes.map((n) => n.id)));
  if (seenIds) {
    for (const c of chains) for (const n of c.nodes) {
      if (!seenIds.has(n.id)) {
        const line = document.getElementById(`step-${n.id}`);
        if (line) animateIn(line, { opacity: [0, 1] }, { duration: MOTION.arrive, ease: ease("cross") });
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

function setSize(size) {
  const compact = size === "compact";
  document.body.classList.toggle("compact", compact);
  document.documentElement.style.setProperty("--node", "96px");
  for (const b of document.querySelectorAll("[data-size]")) b.setAttribute("aria-pressed", String(b.dataset.size === size));
  localStorage.setItem("tgi_view", size);
}

function initChains() {
  for (const b of document.querySelectorAll("[data-size]")) b.onclick = () => setSize(b.dataset.size);
  setSize(localStorage.getItem("tgi_view") || "read");
  document.getElementById("detail").addEventListener("click", (e) => { if (e.target.id === "detail") e.target.close(); });
  initAddresses();
  loadChains();
  setInterval(loadChains, 15000);
}
