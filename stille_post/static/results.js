let selectedGameId = null;

// ── Fetch helpers ──────────────────────────────────────────────────────────

async function get(path) {
  try {
    const res = await fetch(path);
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

// ── Sidebar — game list ────────────────────────────────────────────────────

async function loadGameList() {
  const data = await get("/api/games");
  const el = document.getElementById("game-list");

  if (!data || !data.games.length) {
    el.innerHTML = "<p class='hint'>No games yet.</p>";
    return;
  }

  el.innerHTML = "";
  data.games.forEach((g) => {
    const div = document.createElement("div");
    div.className = "game-item" + (g.id === selectedGameId ? " selected" : "");
    div.dataset.id = g.id;

    const date = g.started_at
      ? new Date(g.started_at).toLocaleDateString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
      : "–";

    div.innerHTML = `
      <div class="gi-title">
        ${g.is_active ? '<span class="active-dot">●</span> ' : ""}
        ${g.groups.join(" · ")}
      </div>
      <div class="gi-sub">${date} &nbsp;·&nbsp; ${g.rounds_with_data} round${g.rounds_with_data !== 1 ? "s" : ""} of data</div>
    `;

    div.onclick = () => selectGame(g.id);
    el.appendChild(div);
  });
}

// ── Main — concept chains ──────────────────────────────────────────────────

async function selectGame(gameId) {
  selectedGameId = gameId;

  // Highlight selected item
  document.querySelectorAll(".game-item").forEach((el) => {
    el.classList.toggle("selected", el.dataset.id === gameId);
  });

  document.getElementById("empty").classList.add("hidden");
  const conceptsEl = document.getElementById("concepts");
  conceptsEl.classList.remove("hidden");
  conceptsEl.innerHTML = "<p class='hint'>Loading…</p>";

  const data = await get(`/api/game/${gameId}/history`);
  if (!data) {
    conceptsEl.innerHTML = "<p class='hint'>Could not load game.</p>";
    return;
  }

  if (!data.history || Object.keys(data.history).length === 0) {
    conceptsEl.innerHTML = "<p class='hint'>No submissions yet for this game.</p>";
    return;
  }

  conceptsEl.innerHTML = "";

  Object.entries(data.history).forEach(([concept, chain]) => {
    if (chain.length === 0) return;

    const section = document.createElement("div");
    section.className = "concept-section";
    section.innerHTML = `<h3>Concept ${concept}</h3>`;

    const row = document.createElement("div");
    row.className = "chain";

    chain.forEach((step) => {
      const imgUrl = step.kind === "origin"
        ? `/api/game/${gameId}/image/concept/${concept}/origin`
        : `/api/game/${gameId}/image/concept/${concept}/r${step.round}`;

      const label = step.kind === "origin"
        ? `Seed · Group ${concept}`
        : `Round ${step.round} · Group ${step.group}`;

      const stepEl = document.createElement("div");
      stepEl.className = "chain-step";
      stepEl.innerHTML = `
        <img src="${imgUrl}?t=${Date.now()}" alt="${label}" loading="lazy" />
        <div class="step-label">${label}</div>
      `;

      // Try to load prompt from meta — add it if the image URL returns it via a data attr
      // (We surface it if history includes it — currently history has the url so we rely on title)
      stepEl.querySelector("img").title = label;

      row.appendChild(stepEl);
    });

    section.appendChild(row);
    conceptsEl.appendChild(section);
  });
}

// ── Init ───────────────────────────────────────────────────────────────────

loadGameList();
// Refresh sidebar every 5s so new submissions appear without reloading
setInterval(loadGameList, 5000);
