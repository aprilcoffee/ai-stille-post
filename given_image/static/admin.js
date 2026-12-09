// Admin extras on top of chains.js.

function adminChainControls(chain) {
  const open = chain.status === "open";
  return el("div", { class: "admin" },
    el("button", { class: "small quiet", type: "button", onclick: async () => {
      if (open && !confirm(`Close "${chain.title}"? Nobody will be given its images any more.`)) return;
      await api(`/api/admin/chains/${chain.id}`, { json: { status: open ? "closed" : "open" } });
      refresh();
    } }, open ? "Close chain" : "Reopen chain"));
}

async function setHidden(chain, n, hidden) {
  await api(`/api/admin/nodes/${chain.id}/${n.id}`, { json: { hidden } });
  refresh();
}

async function loadStatus() {
  const s = await api("/api/admin/status");
  const st = s.settings;
  const held = s.assignments.length;
  document.getElementById("status-summary").replaceChildren(
    el("p", { style: "margin-top:0" }, `${held} ${held === 1 ? "image is" : "images are"} being described right now.`),
    el("p", { class: "note" },
      `Images from ${st.generator}. Scores from ${st.scorer}. An image is held for ${st.lease_minutes} minutes, `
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

document.body.classList.remove("compact");
document.documentElement.style.setProperty("--node", "144px");
document.getElementById("detail").addEventListener("click", (e) => { if (e.target.id === "detail") e.target.close(); });
initAddresses();
refresh();
setInterval(refresh, 15000);
