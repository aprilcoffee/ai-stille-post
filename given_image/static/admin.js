// Admin: start chains, release held images, close / reopen chains, take down words or images.
// The chain list is drawn here (plain rows, small images); the public archive (/chains) is the
// journey in chains.js and has no admin controls.
let lastSig = "";

function adminChainRow(chain, n) {
  const kids = chain._kids[n.id] || [];
  return el("li", { class: `tline${n.hidden ? " is-hidden" : ""}`, id: `step-${n.id}` },
    el("p", { class: "meta" }, n.kind === "seed" ? (chain.seed_private ? "seed (private)" : "seed") : `step ${n.depth}`, kids.length > 1 ? `, splits into ${kids.length}` : "",
      el("br"), fmtTime(n.created_at)),
    el("p", { class: "words" }, n.prompt || ""),
    el("div", {},
      el("a", { href: withToken(`/chains/${chain.id}/${n.id}`), target: "_blank" },
        el("img", { src: withToken(`${n.url}?w=480`), loading: "lazy", alt: n.prompt || "Seed image" })),
      // take down one step's words or image; the chain goes on (the public sees the step without it)
      n.prompt ? el("button", { class: "small quiet", type: "button", onclick: () => setNode(chain, n, { redact_text: !red(n, "text") }) },
        red(n, "text") ? "Show words" : "Hide words") : null,
      el("button", { class: "small quiet", type: "button", onclick: () => setNode(chain, n, { redact_image: !red(n, "image") }) },
        red(n, "image") ? "Show image" : "Hide image"),
      // the extreme case: this step and every step after it
      n.kind === "seed" ? null : el("button", { class: "small quiet", type: "button", onclick: () => {
        if (!n.hidden && !confirm("Hide this step and every step after it?")) return;
        setNode(chain, n, { hidden: !n.hidden });
      } }, n.hidden ? "Show all after" : "Hide all after")));
}
const red = (n, k) => (n.redacted || []).includes(k);

function adminChain(chain) {
  chain._kids = childrenMap(chain.nodes);
  const order = [];  // depth-first, oldest branch first
  const walk = (id) => { const n = chain.nodes.find((x) => x.id === id); if (!n) return; order.push(n); (chain._kids[id] || []).forEach((k) => walk(k.id)); };
  walk(chain.seed);
  const steps = chain.nodes.length - 1;
  return el("section", { class: "chain", id: `chain-${chain.id}` },
    el("h2", {}, chain.title),
    el("p", {}, `${steps} ${steps === 1 ? "step" : "steps"}, ${chain.leaves} ${chain.leaves === 1 ? "end" : "ends"}, ${chain.status}`),
    adminChainControls(chain),
    el("ol", {}, order.map((n) => adminChainRow(chain, n))));
}

async function loadChains() {
  const data = await api("/api/archive");
  const sig = JSON.stringify(data);
  if (sig === lastSig) return;
  lastSig = sig;
  const y = scrollY;
  const chains = data.chains.slice().sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
  document.getElementById("chains").replaceChildren(...chains.map(adminChain));
  document.getElementById("empty").textContent = chains.length ? "" : "No chains yet.";
  scrollTo(0, y);
}

function adminChainControls(chain) {
  const open = chain.status === "open";
  return el("div", { class: "admin" },
    el("button", { class: "small quiet", type: "button", onclick: async () => {
      if (open && !confirm(`Close "${chain.title}"? Nobody will be given its images any more.`)) return;
      await api(`/api/admin/chains/${chain.id}`, { json: { status: open ? "closed" : "open" } });
      refresh();
    } }, open ? "Close chain" : "Reopen chain"),
    el("button", { class: "small quiet", type: "button", title: "A private seed is seen only by the first person given it; the archive and /screen start at step 1.", onclick: async () => {
      await api(`/api/admin/chains/${chain.id}`, { json: { seed_private: !chain.seed_private } });
      refresh();
    } }, chain.seed_private ? "Show seed in archive" : "Keep seed private"));
}

async function setNode(chain, n, change) {
  await api(`/api/admin/nodes/${chain.id}/${n.id}`, { json: change });
  refresh();
}

async function loadStatus() {
  const s = await api("/api/admin/status");
  const st = s.settings;
  const held = s.assignments.length;
  document.getElementById("status-summary").replaceChildren(
    st.demo ? el("p", { class: "error", style: "margin-top:0" }, `Demo data (DEMO=1): ${st.data_dir}. Not the real archive.`) : "",
    el("p", { style: "margin-top:0" }, `${held} ${held === 1 ? "image is" : "images are"} being described right now.`),
    el("p", { class: "note" },
      `Images from ${st.generator}. Scores from ${st.scorer}. ${st.without_place} ${st.without_place === 1 ? "step has" : "steps have"} no place on the map yet. An image is held for ${st.lease_minutes} minutes, `
      + `with ${st.max_drafts} tries per person. `
      + (st.branch_on_conflict ? "Chains split when every end is taken. " : "Chains never split. ")
      + (st.archive_public ? "The chains view is public." : "The chains view is private.")));
}

function refresh() { lastSig = ""; loadChains(); loadStatus(); }

document.getElementById("seed-form").onsubmit = async (e) => {
  e.preventDefault();
  const status = document.getElementById("seed-status");
  status.textContent = "Uploading.";
  try {
    const r = await api("/api/admin/chains", { method: "POST", body: new FormData(e.target) });
    status.textContent = `Started ${r.created.length} ${r.created.length === 1 ? "chain" : "chains"}.`;
    e.target.reset();
    refresh();
  } catch (err) { status.textContent = err.message; }
};

document.getElementById("btn-clear").onclick = async () => {
  if (!confirm("Release every held image? People describing one right now will be given a new image.")) return;
  await api("/api/admin/assignments/clear", { method: "POST" });
  refresh();
};
document.getElementById("export").href = withToken("/api/admin/export.zip");
document.getElementById("screen-link").href = withToken("/screen");

refresh();
setInterval(refresh, 15000);
