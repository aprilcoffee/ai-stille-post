// All chains as trees. Used by /chains and, with admin controls, by /admin.
const ADMIN = document.body.dataset.admin === "1";
let lastSig = "";

function words(n) {
  return n.kind === "seed" ? (n.note || "Seed image") : n.prompt;
}

function stepCard(chain, n) {
  return el("div", { class: `step ${n.kind}${n.hidden ? " is-hidden" : ""}` },
    el("button", { class: "thumb", type: "button", "aria-label": `Open ${n.kind === "seed" ? "seed image" : "step " + n.depth}`,
                   onclick: () => openDetail(chain, n) },
      el("img", { src: withToken(n.url), loading: "lazy", alt: words(n) })),
    el("div", { class: "words" }, words(n)),
    ADMIN && n.kind !== "seed" ? el("div", { class: "admin" },
      el("button", { class: "small quiet", type: "button", onclick: () => setHidden(chain, n, !n.hidden) },
        n.hidden ? "Show again" : "Hide")) : null);
}

function renderBranch(chain, kids, n) {
  const children = kids[n.id] || [];
  const row = el("div", { class: "branch" }, stepCard(chain, n));
  if (!children.length) {
    if (chain.status === "open" && !n.hidden) row.append(el("div", { class: "waiting" }, "Waiting for the next person"));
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
      chain.updated_at ? el("p", {}, `Last step ${fmtTime(chain.updated_at)}`) : null,
      ADMIN ? adminChainControls(chain) : null),
    el("div", { class: "tree" }, seed ? renderBranch(chain, kids, seed) : null));
}

function openDetail(chain, n) {
  const d = document.getElementById("detail");
  const s = n.scores;
  d.replaceChildren(el("div", { class: "detail-body" },
    el("img", { src: withToken(n.url), alt: words(n) }),
    el("div", {},
      el("p", { class: "where" }, `${chain.title}, ${n.kind === "seed" ? "seed image" : "step " + n.depth}`),
      n.kind === "seed"
        ? el("blockquote", { class: "seed-note" }, n.note || "The seed image. Nobody described it; the chain starts here.")
        : el("blockquote", {}, n.prompt),
      s && s.match != null ? el("div", { class: "reading" },
        el("div", { class: "row" }, el("span", {}, "Match with the words"), el("span", { class: "value" }, `${Math.round(s.match * 100)}%`)),
        s.similarity != null ? el("div", { class: "row" }, el("span", {}, "Resemblance to the image before"),
          el("span", { class: "value" }, s.similarity.toFixed(2))) : null) : null,
      el("p", { class: "note" }, fmtTime(n.created_at)),
      ADMIN && n.drafts_made != null ? el("p", { class: "note" },
        `${n.drafts_made} ${n.drafts_made === 1 ? "try" : "tries"}, ${Math.max(1, Math.round(n.seconds_spent / 60))} min`) : null,
      el("button", { class: "quiet", type: "button", onclick: () => d.close() }, "Close"))));
  d.showModal();
}

async function loadChains() {
  const data = await api("/api/archive");
  const sig = JSON.stringify(data);
  if (sig === lastSig) return;  // nothing new: keep scroll position
  lastSig = sig;
  const chains = data.chains.slice().sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
  document.getElementById("chains").replaceChildren(...chains.map(renderChain));
  const images = chains.reduce((n, c) => n + c.nodes.length, 0);
  const count = document.getElementById("count");
  if (count) count.textContent = `${chains.length} ${chains.length === 1 ? "chain" : "chains"}, ${images} images`;
  document.getElementById("empty").textContent = chains.length ? "" : "No chains yet.";
}

function setSize(size) {
  const compact = size === "compact";
  document.body.classList.toggle("compact", compact);
  document.documentElement.style.setProperty("--node", compact ? "96px" : "168px");
  for (const b of document.querySelectorAll("[data-size]")) b.setAttribute("aria-pressed", String(b.dataset.size === size));
  localStorage.setItem("tgi_size", size);
}

function initChains() {
  for (const b of document.querySelectorAll("[data-size]")) b.onclick = () => setSize(b.dataset.size);
  setSize(localStorage.getItem("tgi_size") || "compact");
  document.getElementById("detail").addEventListener("click", (e) => { if (e.target.id === "detail") e.target.close(); });
  loadChains();
  setInterval(loadChains, 15000);
}
