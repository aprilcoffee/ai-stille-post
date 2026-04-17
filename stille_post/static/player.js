// ---- HTTP helpers ----------------------------------------------------------

// Loud variant: surfaces errors to the user (used for explicit clicks).
async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    const t = await res.text();
    setStatus(`Error ${res.status}: ${t}`);
    throw new Error(t);
  }
  return res.json();
}

// Quiet variant: never alerts. Returns null on any error so the poll loop
// can keep going across temporary network drops / server restarts.
async function quietApi(path, opts = {}) {
  try {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

// ---- DOM refs --------------------------------------------------------------

const els = {
  groupSelect: document.getElementById("group-select"),
  round: document.getElementById("round"),
  conceptBadge: document.getElementById("concept-badge"),
  noGame: document.getElementById("no-game"),
  play: document.getElementById("play"),
  waiting: document.getElementById("waiting"),
  source: document.getElementById("source"),
  draft: document.getElementById("draft"),
  prompt: document.getElementById("prompt"),
  aspect: document.getElementById("aspect"),
  btnGen: document.getElementById("btn-generate"),
  btnSub: document.getElementById("btn-submit"),
  status: document.getElementById("status"),
};

// ---- State -----------------------------------------------------------------

let currentGroup = new URLSearchParams(location.search).get("group") || "";
let currentDraftId = null;
let currentRound = 0;
let online = true;          // last poll succeeded?
let didRestoreThisRound = false;

function setStatus(msg) { els.status.textContent = msg || ""; }

// ---- localStorage helpers --------------------------------------------------
// Keep prompt/draft per (group, round) so refresh restores the player's place.

const lsKey = (kind) => `sp_${kind}_${currentGroup}_r${currentRound}`;

function savePrompt() {
  if (!currentGroup || !currentRound) return;
  localStorage.setItem(lsKey("prompt"), els.prompt.value);
}
function loadPrompt() {
  return localStorage.getItem(lsKey("prompt")) || "";
}
function saveDraftId(id) {
  if (!currentGroup || !currentRound) return;
  if (id) localStorage.setItem(lsKey("draft"), id);
  else    localStorage.removeItem(lsKey("draft"));
}
function loadDraftId() {
  return localStorage.getItem(lsKey("draft")) || null;
}
function clearRoundStorage(round) {
  // Called when round advances — wipe stale entries for the round we just left.
  Object.keys(localStorage)
    .filter((k) => k.startsWith(`sp_`) && k.endsWith(`_r${round}`))
    .forEach((k) => localStorage.removeItem(k));
}

// ---- Reconnection: restore latest server-side draft ------------------------
async function tryRestoreDraft() {
  if (didRestoreThisRound) return;
  didRestoreThisRound = true;

  const r = await quietApi(`/api/player/drafts?group=${currentGroup}`);
  if (!r || !r.drafts || r.drafts.length === 0) return;

  // Prefer the draft id we had locally if it's still on the server, otherwise newest.
  const localId = loadDraftId();
  const match = r.drafts.find((d) => d.draft_id === localId) || r.drafts[0];

  currentDraftId = match.draft_id;
  els.draft.src = match.url + "&t=" + Date.now();
  els.btnSub.disabled = false;
  if (!els.prompt.value && match.prompt) els.prompt.value = match.prompt;
  setStatus("Restored your last draft. Generate again or submit.");
  saveDraftId(currentDraftId);
}

// ---- UI events -------------------------------------------------------------

els.prompt.addEventListener("input", savePrompt);

els.groupSelect.onchange = () => {
  currentGroup = els.groupSelect.value;
  const url = new URL(location);
  url.searchParams.set("group", currentGroup);
  history.replaceState(null, "", url);
  // Force re-restore for this group
  didRestoreThisRound = false;
  currentDraftId = null;
  els.draft.removeAttribute("src");
  els.btnSub.disabled = true;
  els.prompt.value = loadPrompt();
  refreshSourceImage();
  poll();
};

els.btnGen.onclick = async () => {
  if (!currentGroup) return alert("Pick a group first");
  const prompt = els.prompt.value.trim();
  if (!prompt) return alert("Write a prompt first");
  els.btnGen.disabled = true;
  setStatus("Generating...");
  try {
    const r = await api("/api/player/generate", {
      method: "POST",
      body: JSON.stringify({ group: currentGroup, prompt, aspect_ratio: els.aspect.value }),
    });
    currentDraftId = r.draft_id;
    saveDraftId(currentDraftId);
    els.draft.src = r.url + "&t=" + Date.now();
    els.btnSub.disabled = false;
    setStatus("Draft ready. Generate again, or submit.");
  } catch {
    // api() already set status; nothing to do here
  } finally {
    els.btnGen.disabled = false;
  }
};

els.btnSub.onclick = async () => {
  if (!currentDraftId) return;
  if (!confirm("Submit this draft? It will be locked for this round.")) return;
  els.btnSub.disabled = true;
  setStatus("Submitting...");
  try {
    const r = await api("/api/player/submit", {
      method: "POST",
      body: JSON.stringify({ group: currentGroup, draft_id: currentDraftId }),
    });
    setStatus(r.all_submitted ? "Submitted ✓ (everyone is in)" : "Submitted ✓");
    await poll();
  } catch (e) {
    // Re-enable so user can retry. Server is idempotent: if the submission
    // actually went through, the next poll will flip us into the waiting state
    // and the button stays disabled there.
    els.btnSub.disabled = false;
  }
};

// ---- Source image refresh --------------------------------------------------

function refreshSourceImage() {
  if (!currentGroup) return;
  els.source.src = `/api/player/source?group=${currentGroup}&t=${Date.now()}`;
}

// ---- Poll loop -------------------------------------------------------------

function setOnline(ok) {
  if (ok === online) return;
  online = ok;
  document.title = ok ? "Stille Post — Player" : "⚠ reconnecting…";
  if (!ok) setStatus("Connection lost — reconnecting…");
}

async function poll() {
  const top = await quietApi("/api/game/state");
  if (top === null) { setOnline(false); return; }
  setOnline(true);

  if (!top.active) {
    els.noGame.classList.remove("hidden");
    els.play.classList.add("hidden");
    els.waiting.classList.add("hidden");
    return;
  }
  els.noGame.classList.add("hidden");

  // Build group selector once
  if (els.groupSelect.options.length !== top.groups.length) {
    els.groupSelect.innerHTML = "";
    top.groups.forEach((g) => {
      const o = document.createElement("option");
      o.value = g; o.textContent = g;
      els.groupSelect.appendChild(o);
    });
    if (top.groups.includes(currentGroup)) els.groupSelect.value = currentGroup;
    else { currentGroup = els.groupSelect.value; }
  }
  if (!currentGroup) currentGroup = els.groupSelect.value;

  const ps = await quietApi(`/api/player/state?group=${currentGroup}`);
  if (!ps) { setOnline(false); return; }
  setOnline(true);

  els.round.textContent = ps.current_round;
  els.conceptBadge.textContent = `concept: ${ps.concept_origin_group}`;

  // Round changed -> wipe state for previous round, restore prompt for the new one
  if (ps.current_round !== currentRound) {
    if (currentRound > 0) clearRoundStorage(currentRound);
    currentRound = ps.current_round;
    currentDraftId = null;
    els.draft.removeAttribute("src");
    els.btnSub.disabled = true;
    didRestoreThisRound = false;
    els.prompt.value = loadPrompt();
    refreshSourceImage();
    setStatus("");
  }

  if (ps.submitted) {
    els.play.classList.add("hidden");
    els.waiting.classList.remove("hidden");
    // No need to restore drafts after submission
    didRestoreThisRound = true;
  } else {
    els.play.classList.remove("hidden");
    els.waiting.classList.add("hidden");
    // After a refresh / reconnection, recover the latest draft from the server.
    if (!currentDraftId) tryRestoreDraft();
  }
}

// Refresh source whenever the tab regains focus (handles laptop sleep, etc.)
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) poll();
});

poll();
setInterval(poll, 2000);
