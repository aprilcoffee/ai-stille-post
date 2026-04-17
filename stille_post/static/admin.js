async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    const t = await res.text();
    alert(`Error ${res.status}: ${t}`);
    throw new Error(t);
  }
  return res.json();
}

const els = {
  numGroups: document.getElementById("num-groups"),
  btnNew: document.getElementById("btn-new"),
  btnEnd: document.getElementById("btn-end"),
  btnAdvance: document.getElementById("btn-advance"),
  state: document.getElementById("game-state"),
  setup: document.getElementById("setup"),
  gameId: document.getElementById("game-id"),
  round: document.getElementById("round"),
  groups: document.getElementById("groups"),
  routing: document.getElementById("routing"),
  submissions: document.getElementById("submissions"),
  advanceHint: document.getElementById("advance-hint"),
  concepts: document.getElementById("concepts"),
};

els.btnNew.onclick = async () => {
  const n = parseInt(els.numGroups.value, 10);
  await api("/api/game/new", { method: "POST", body: JSON.stringify({ num_groups: n }) });
  refresh();
};

els.btnEnd.onclick = async () => {
  if (!confirm("End the current game? (Files are kept on disk.)")) return;
  await api("/api/game/end", { method: "POST" });
  refresh();
};

els.btnAdvance.onclick = async () => {
  await api("/api/game/advance", { method: "POST" });
  refresh();
};

function renderRouting(state) {
  let html = "<tr><th>Group</th><th>Receives concept (originated by)</th></tr>";
  state.concept_routing.forEach((r) => {
    html += `<tr><td>${r.group}</td><td>concept&nbsp;${r.concept_origin_group}</td></tr>`;
  });
  els.routing.innerHTML = html;
}

function renderSubmissions(state) {
  let html = "<tr><th>Group</th><th>Status</th></tr>";
  state.groups.forEach((g) => {
    const ok = state.submissions_this_round[g];
    html += `<tr><td>${g}</td><td>${ok ? "✓ submitted" : "… waiting"}</td></tr>`;
  });
  els.submissions.innerHTML = html;
  els.advanceHint.textContent = state.all_submitted
    ? "All groups submitted — safe to advance."
    : "You can advance early, but groups still drafting will lose this round.";
}

function renderConcepts(state) {
  let html = "";
  Object.entries(state.history).forEach(([concept, chain]) => {
    html += `<h4>concept ${concept}</h4><div class="concept-row">`;
    chain.forEach((step) => {
      const label =
        step.kind === "origin"
          ? `seed (${concept}.png)`
          : `r${step.round} · group ${step.group}`;
      html += `
        <div class="step">
          <img src="${step.url}?t=${Date.now()}" alt="${label}" />
          <div class="label">${label}</div>
        </div>`;
    });
    html += `</div>`;
  });
  els.concepts.innerHTML = html;
}

async function refresh() {
  const state = await api("/api/game/state");
  if (!state.active) {
    els.state.classList.add("hidden");
    els.setup.classList.remove("hidden");
    return;
  }
  els.state.classList.remove("hidden");
  els.gameId.textContent = state.id;
  els.round.textContent = state.current_round;
  els.groups.textContent = state.groups.join(", ");
  renderRouting(state);
  renderSubmissions(state);
  renderConcepts(state);
}

refresh();
setInterval(refresh, 3000);
