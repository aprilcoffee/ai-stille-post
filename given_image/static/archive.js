// Renders chains as trees: a linear run goes left to right, a split stacks branches.
const ADMIN = document.body.dataset.admin === "1";

function nodeCard(chain, n, isLeaf) {
  const words = n.prompt ? n.prompt.trim().split(/\s+/).length : 0;
  return el("div", { class: `node ${n.kind} ${isLeaf ? "leaf" : ""} ${n.hidden ? "is-hidden" : ""}` },
    el("img", { src: withToken(n.url), loading: "lazy", alt: n.prompt || "seed image",
                onclick: () => openZoom(chain, n) }),
    el("div", { class: "meta" },
      el("span", {}, n.kind === "seed" ? "seed" : `step ${n.depth}`),
      el("span", {}, n.kind === "seed" ? "" : `${words} words`)),
    el("div", { class: "prompt" }, n.kind === "seed" ? (n.note || "no description") : n.prompt),
    ADMIN && n.kind !== "seed" ? el("div", { class: "admin-actions" },
      el("button", { class: "small ghost", onclick: () => setHidden(chain, n, !n.hidden) },
        n.hidden ? "unhide" : "hide")) : null);
}

function renderBranch(chain, kids, n) {
  const children = kids[n.id] || [];
  const row = el("div", { class: "branch" }, nodeCard(chain, n, children.length === 0));
  if (children.length === 0) {
    if (chain.status === "open" && !n.hidden) row.append(el("div", { class: "open-end" }, "waiting for the next person"));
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
  const steps = chain.nodes.length - 1;
  return el("section", { class: "chain", id: `chain-${chain.id}` },
    el("div", { class: "chain-head" },
      el("h2", {}, chain.title),
      el("span", { class: "muted small" },
        `${steps} step${steps === 1 ? "" : "s"} · ${chain.status === "open" ? "open" : "closed"}`
        + (chain.updated_at ? ` · last change ${fmtTime(chain.updated_at)}` : "")),
      ADMIN ? adminChainControls(chain) : null),
    el("div", { class: "tree" }, seed ? renderBranch(chain, kids, seed) : "—"));
}

function openZoom(chain, n) {
  const d = document.getElementById("zoom");
  d.replaceChildren(el("div", { class: "zoom" },
    el("img", { src: withToken(n.url), alt: "" }),
    el("div", {},
      el("p", { class: "label" }, `${chain.title} · ${n.kind === "seed" ? "seed" : "step " + n.depth}`),
      el("p", {}, n.kind === "seed" ? (n.note || "The seed image. No description.") : n.prompt),
      n.clip_score != null ? el("p", { class: "muted small" }, `machine match (CLIP) ${n.clip_score.toFixed(3)}`) : null,
      el("p", { class: "muted small" }, fmtTime(n.created_at)),
      ADMIN && n.drafts_made != null ? el("p", { class: "muted small" },
        `${n.drafts_made} generation(s), ${Math.round(n.seconds_spent / 60)} min spent`) : null,
      el("button", { class: "ghost", onclick: () => d.close() }, "Close"))));
  d.showModal();
}
document.addEventListener("click", (e) => { if (e.target.id === "zoom") e.target.close(); });

let lastArchive = "";
async function loadArchive() {
  const data = await api("/api/archive");
  const sig = JSON.stringify(data);
  if (sig === lastArchive) return;  // avoid re-rendering (and losing scroll) when nothing changed
  lastArchive = sig;
  const chains = data.chains.slice().sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
  document.getElementById("chains").replaceChildren(...chains.map(renderChain));
  const empty = document.getElementById("empty");
  empty.textContent = chains.length ? "" : "No chains yet.";
}
