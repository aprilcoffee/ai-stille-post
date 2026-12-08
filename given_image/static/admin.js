// Admin extras on top of archive.js (which renders the chains with hide buttons).

function adminChainControls(chain) {
  const open = chain.status === "open";
  return el("span", { class: "row" },
    el("span", { class: "muted small" }, `${chain.leaves} open end${chain.leaves === 1 ? "" : "s"}`),
    el("button", { class: `small ${open ? "ghost" : ""}`, onclick: async () => {
      if (open && !confirm(`Close "${chain.title}"? Nobody will be given its images any more.`)) return;
      await api(`/api/admin/chains/${chain.id}`, { json: { status: open ? "closed" : "open" } });
      refresh();
    } }, open ? "Close chain" : "Reopen"));
}

async function setHidden(chain, n, hidden) {
  await api(`/api/admin/nodes/${chain.id}/${n.id}`, { json: { hidden } });
  refresh();
}

async function loadStatus() {
  const s = await api("/api/admin/status");
  const st = s.settings;
  document.getElementById("status-summary").replaceChildren(
    el("p", {}, `${s.assignments.length} image(s) currently held by participants.`),
    el("p", { class: "muted" },
      `Generator: ${st.generator} · CLIP: ${st.clip ? "on" : "off"} · hold time ${st.lease_minutes} min · `
      + `${st.max_drafts} generations per image · branch when all ends are taken: ${st.branch_on_conflict ? "yes" : "no"} · `
      + `public archive: ${st.archive_public ? "yes" : "no"}`));
}

function refresh() { lastArchive = ""; loadArchive(); loadStatus(); }

document.getElementById("seed-form").onsubmit = async (e) => {
  e.preventDefault();
  const status = document.getElementById("seed-status");
  status.textContent = "Uploading…";
  try {
    const r = await api("/api/admin/chains", { method: "POST", body: new FormData(e.target) });
    status.textContent = `Created ${r.created.length} chain(s).`;
    e.target.reset();
    refresh();
  } catch (err) { status.textContent = err.message; }
};

document.getElementById("btn-clear").onclick = async () => {
  if (!confirm("Release every held image? People working right now will be given a new image.")) return;
  await api("/api/admin/assignments/clear", { method: "POST" });
  refresh();
};
document.getElementById("export").href = withToken("/api/admin/export.zip");
document.getElementById("screen-link").href = withToken("/screen");

refresh();
setInterval(refresh, 15000);
