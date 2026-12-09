// All chains as trees. Used by /chains and, with admin controls, by /admin.
const ADMIN = document.body.dataset.admin === "1";
let lastSig = "";
let seenIds = null;  // node ids already shown, to spot new arrivals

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

function renderChain(chain) {
  const kids = childrenMap(chain.nodes);
  const seed = chain.nodes.find((n) => n.id === chain.seed);
  const steps = chain.nodes.filter((n) => n.kind !== "seed").length;
  const ends = chain.leaves;
  const facts = [`${steps} ${steps === 1 ? "step" : "steps"}`];
  if (ends > 1) facts.push(`split into ${ends} branches`);
  facts.push(chain.status === "open" ? "open" : "closed");
  return el("section", { class: `chain${chain.status === "closed" ? " closed" : ""}`, id: `chain-${chain.id}` },
    el("div", { class: "chain-head" },
      el("h2", {}, chain.title),
      el("p", {}, facts.join(", ")),
      ADMIN ? adminChainControls(chain) : null),
    el("div", { class: "tree" }, seed ? renderBranch(chain, kids, seed) : null));
}

function openDetail(chain, n, fromImg) {
  const d = document.getElementById("detail");
  const from = fromImg && fromImg.getBoundingClientRect();
  const parent = chain.nodes.find((x) => x.id === n.parent);
  const s = n.scores;
  d.replaceChildren(
    el("button", { class: "detail-close", type: "button", "aria-label": "Close", onclick: () => d.close() }, "×"),
    el("div", { class: "detail-body" },
    el("img", { src: withToken(n.url), alt: words(n) }),
    el("div", {},
      el("p", { class: "where" }, `${chain.title}, ${n.kind === "seed" ? "seed image" : "step " + n.depth}`),
      n.kind === "seed"
        ? el("blockquote", { class: "seed-note" }, n.note || "The seed image. Nobody described it; the chain starts here.")
        : el("blockquote", {}, n.prompt),
      s && s.similarity != null ? el("div", { class: "before" },
        parent ? el("figure", {}, el("img", { src: withToken(parent.url), alt: "The image before" }), el("figcaption", {}, "before")) : null,
        el("p", { class: "rating" },
          el("span", { class: "rating-value" }, s.similarity.toFixed(2)),
          el("span", { class: "rating-label" }, "resemblance to the image before, read by SigLIP 2"))) : null,
      el("p", { class: "note" }, fmtTime(n.created_at)),
      ADMIN && n.drafts_made != null ? el("p", { class: "note" },
        `${n.drafts_made} ${n.drafts_made === 1 ? "try" : "tries"}, ${Math.max(1, Math.round(n.seconds_spent / 60))} min`) : null,
    )));
  d.showModal();
  // Grow the image out of the thumbnail that was clicked.
  const big = d.querySelector("img");
  if (from) flipFrom(big, from, { duration: 0.45, ease: [0.22, 1, 0.36, 1] });
  animateIn(d.querySelector(".detail-body > div"), { opacity: [0, 1] }, { duration: 0.3, delay: 0.2 });
}

async function loadChains() {
  const data = await api("/api/archive");
  const sig = JSON.stringify(data);
  if (sig === lastSig) return;  // nothing new: keep scroll position
  lastSig = sig;
  const chains = data.chains.slice().sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
  document.getElementById("chains").replaceChildren(...chains.map(renderChain));
  // Steps that arrived since the last refresh (someone just added them) fade in.
  const ids = new Set(chains.flatMap((c) => c.nodes.map((n) => n.id)));
  if (seenIds) {
    for (const c of chains) for (const n of c.nodes) {
      if (!seenIds.has(n.id)) {
        const img = document.querySelector(`img[src^="${n.url}"]`);
        if (img) animateIn(img.closest(".step"), { opacity: [0, 1], transform: ["translateX(-8px)", "none"] }, { duration: 0.8 });
      }
    }
  }
  seenIds = ids;
  for (const t of document.querySelectorAll(".tree")) {
    t.addEventListener("scroll", () => t.classList.toggle("scrolled", t.scrollLeft > 4), { passive: true });
  }
  scrollToEnds();
  // Images and fonts change row widths after the first layout: scroll again once they're in.
  document.fonts.ready.then(scrollToEnds);
  for (const img of document.querySelectorAll(".tree img")) {
    if (!img.complete) img.addEventListener("load", scrollToEnds, { once: true });
  }
  const images = chains.reduce((n, c) => n + c.nodes.length, 0);
  const count = document.getElementById("count");
  if (count) count.textContent = `${chains.length} ${chains.length === 1 ? "chain" : "chains"}, ${images} images`;
  document.getElementById("empty").textContent = chains.length ? "" : "No chains yet.";
}

// Open every row at its newest end, which is the part that matters now.
// Show the "next person" box too when there is room, but never cut the newest
// image itself: at most a sliver of the step before sits under the fade.
function scrollToEnds() {
  for (const t of document.querySelectorAll(".tree")) {
    const box = t.getBoundingClientRect();
    const ends = [...t.querySelectorAll(".step.end")];
    const endLeft = ends.length
      ? Math.min(...ends.map((e) => e.getBoundingClientRect().left - box.left + t.scrollLeft))
      : t.scrollWidth;
    const lead = Math.min(72, t.clientWidth * 0.08);  // a sliver of the step before, under the fade
    t.scrollLeft = Math.max(0, Math.min(t.scrollWidth - t.clientWidth, endLeft - lead));
    t.classList.toggle("scrolled", t.scrollLeft > 4);
  }
}

function setSize(size) {
  const compact = size === "compact";
  document.body.classList.toggle("compact", compact);
  // On phones the reading view uses smaller images, so the newest words and image fit the width.
  const phone = matchMedia("(max-width: 600px)").matches;
  document.documentElement.style.setProperty("--node", compact ? "96px" : phone ? "88px" : "132px");
  for (const b of document.querySelectorAll("[data-size]")) b.setAttribute("aria-pressed", String(b.dataset.size === size));
  localStorage.setItem("tgi_view", size);
  requestAnimationFrame(scrollToEnds);
}

function initChains() {
  for (const b of document.querySelectorAll("[data-size]")) b.onclick = () => setSize(b.dataset.size);
  setSize(localStorage.getItem("tgi_view") || "read");
  document.getElementById("detail").addEventListener("click", (e) => { if (e.target.id === "detail") e.target.close(); });
  loadChains();
  setInterval(loadChains, 15000);
}
