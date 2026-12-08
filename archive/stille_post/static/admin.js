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
  numGroups:   document.getElementById("num-groups"),
  btnNew:      document.getElementById("btn-new"),
  btnAdvance:  document.getElementById("btn-advance"),
  btnEnd:      document.getElementById("btn-end"),
  gameState:   document.getElementById("game-state"),
  noGame:      document.getElementById("no-game"),
  gameId:      document.getElementById("game-id"),
  round:       document.getElementById("round"),
  groups:      document.getElementById("groups"),
  routing:     document.getElementById("routing"),
  submissions: document.getElementById("submissions"),
  advanceHint: document.getElementById("advance-hint"),
  concepts:    document.getElementById("concepts"),
  gamesTable:  document.getElementById("games-table"),
};

// ── Actions ────────────────────────────────────────────────────────────────

els.btnNew.onclick = async () => {
  const n = parseInt(els.numGroups.value, 10);
  await api("/api/game/new", { method: "POST", body: JSON.stringify({ num_groups: n }) });
  refresh();
};

els.btnEnd.onclick = async () => {
  if (!confirm("Deactivate the current game? Files are kept on disk.")) return;
  await api("/api/game/end", { method: "POST" });
  refresh();
};

els.btnAdvance.onclick = async () => {
  await api("/api/game/advance", { method: "POST" });
  refresh();
};

// ── Render helpers ─────────────────────────────────────────────────────────

function fmt(isoStr) {
  if (!isoStr) return "–";
  const d = new Date(isoStr);
  return d.toLocaleDateString() + " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function renderGamesList(games) {
  const header = `<tr><th>Started</th><th>Groups</th><th>Round</th><th>Status</th><th></th></tr>`;
  const rows = games.map((g) => {
    const badge = g.is_active
      ? `<span class="badge active-badge">● active</span>`
      : `<span class="badge">inactive</span>`;
    const activateBtn = g.is_active
      ? ""
      : `<button class="small" onclick="activateGame('${g.id}')">Activate</button>`;
    return `<tr>
      <td>${fmt(g.started_at)}</td>
      <td>${g.groups.join(", ")}</td>
      <td>${g.current_round} <span class="muted">(${g.rounds_with_data} with data)</span></td>
      <td>${badge}</td>
      <td>${activateBtn}</td>
    </tr>`;
  });
  els.gamesTable.innerHTML = header + rows.join("");
}

function renderActiveGame(state) {
  els.gameId.textContent = state.id;
  els.round.textContent  = state.current_round;
  els.groups.textContent = state.groups.join(", ");
  renderRouting(state);
  renderSubmissions(state);
  renderConcepts(state);
}

function renderRouting(state) {
  let html = "<tr><th>Group</th><th>Works on concept (originated by)</th></tr>";
  state.concept_routing.forEach((r) => {
    html += `<tr><td><strong>${r.group}</strong></td><td>concept ${r.concept_origin_group}</td></tr>`;
  });
  els.routing.innerHTML = html;
}

function renderSubmissions(state) {
  let html = "<tr><th>Group</th><th>This round</th></tr>";
  state.groups.forEach((g) => {
    const ok = state.submissions_this_round[g];
    html += `<tr><td>${g}</td><td>${ok ? "✓ submitted" : "… waiting"}</td></tr>`;
  });
  els.submissions.innerHTML = html;
  els.advanceHint.textContent = state.all_submitted
    ? "All groups submitted — safe to advance."
    : "Not everyone submitted yet. You can still advance early.";
}

function renderConcepts(state) {
  let html = "";
  Object.entries(state.history).forEach(([concept, chain]) => {
    html += `<h4>Concept ${concept}</h4><div class="concept-row">`;
    chain.forEach((step) => {
      const label = step.kind === "origin"
        ? `Seed (${concept}.png)`
        : `Round ${step.round} · Group ${step.group}`;
      html += `<div class="step">
        <img src="${step.url}?t=${Date.now()}" alt="${label}" onerror="this.style.opacity=0.2" />
        <div class="label">${label}</div>
      </div>`;
    });
    html += `</div>`;
  });
  els.concepts.innerHTML = html;
}

// ── Global activate handler (called from table rows) ───────────────────────

window.activateGame = async (gameId) => {
  await api("/api/game/activate", { method: "POST", body: JSON.stringify({ game_id: gameId }) });
  refresh();
};

// ── Main refresh ───────────────────────────────────────────────────────────

async function refresh() {
  // Always reload the full games list
  const { games } = await api("/api/games");
  renderGamesList(games);

  const state = await api("/api/game/state");
  if (!state.active) {
    els.gameState.classList.add("hidden");
    els.noGame.classList.remove("hidden");
    return;
  }
  els.noGame.classList.add("hidden");
  els.gameState.classList.remove("hidden");
  renderActiveGame(state);
}

refresh();
setInterval(refresh, 1500);
