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
  strength: document.getElementById("strength"),
  strengthVal: document.getElementById("strength-val"),
  btnGen: document.getElementById("btn-generate"),
  btnSub: document.getElementById("btn-submit"),
  status: document.getElementById("status"),
};

let currentGroup = new URLSearchParams(location.search).get("group") || "";
let currentDraftId = null;
let currentRound = 0;

function setStatus(msg) { els.status.textContent = msg || ""; }

els.strength.oninput = () => { els.strengthVal.textContent = (+els.strength.value).toFixed(2); };

els.groupSelect.onchange = () => {
  currentGroup = els.groupSelect.value;
  const url = new URL(location);
  url.searchParams.set("group", currentGroup);
  history.replaceState(null, "", url);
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
      body: JSON.stringify({ group: currentGroup, prompt, strength: +els.strength.value }),
    });
    currentDraftId = r.draft_id;
    els.draft.src = r.url + "&t=" + Date.now();
    els.btnSub.disabled = false;
    setStatus("Draft ready. Generate again, or submit.");
  } finally {
    els.btnGen.disabled = false;
  }
};

els.btnSub.onclick = async () => {
  if (!currentDraftId) return;
  if (!confirm("Submit this draft? It will be locked for this round.")) return;
  els.btnSub.disabled = true;
  await api("/api/player/submit", {
    method: "POST",
    body: JSON.stringify({ group: currentGroup, draft_id: currentDraftId }),
  });
  poll();
};

function refreshSourceImage() {
  if (!currentGroup) return;
  els.source.src = `/api/player/source?group=${currentGroup}&t=${Date.now()}`;
}

async function poll() {
  // Always check overall state first (so we see when a game starts/ends)
  const top = await api("/api/game/state");
  if (!top.active) {
    els.noGame.classList.remove("hidden");
    els.play.classList.add("hidden");
    els.waiting.classList.add("hidden");
    return;
  }
  els.noGame.classList.add("hidden");

  // Build group selector if needed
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

  const ps = await api(`/api/player/state?group=${currentGroup}`);
  els.round.textContent = ps.current_round;
  els.conceptBadge.textContent = `concept: ${ps.concept_origin_group}`;

  // If round changed, reset draft and refresh source
  if (ps.current_round !== currentRound) {
    currentRound = ps.current_round;
    currentDraftId = null;
    els.draft.removeAttribute("src");
    els.btnSub.disabled = true;
    els.prompt.value = "";
    refreshSourceImage();
    setStatus("");
  }

  if (ps.submitted) {
    els.play.classList.add("hidden");
    els.waiting.classList.remove("hidden");
  } else {
    els.play.classList.remove("hidden");
    els.waiting.classList.add("hidden");
  }
}

poll();
setInterval(poll, 3000);
