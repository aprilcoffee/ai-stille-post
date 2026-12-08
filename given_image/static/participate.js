const $ = (id) => document.getElementById(id);
let state = null;        // last /api/given payload
let selected = null;     // selected draft id
let busy = false;

function show(section) {
  for (const id of ["work", "none", "done"]) $(id).classList.toggle("hidden", id !== section);
}

function setStatus(msg, error = false) {
  $("status").textContent = msg || "";
  $("status").classList.toggle("error", error);
}

const promptKey = () => state && state.given ? `tgi_prompt_${state.given.url}` : null;

function render(data) {
  state = data;
  if (!data.given) { show("none"); return; }
  show("work");
  if ($("given").getAttribute("src") !== data.given.url) {
    $("given").src = data.given.url;
    $("prompt").value = localStorage.getItem(promptKey()) || "";
    selected = null;
  }
  if (!$("aspect").options.length) {
    for (const r of data.aspect_ratios) $("aspect").append(el("option", { value: r }, r));
  }
  $("held").textContent = `held for you ${Math.max(1, Math.round(data.given.expires_in / 60))} min`;

  const drafts = data.drafts;
  if (!selected || !drafts.find((d) => d.id === selected)) selected = drafts.length ? drafts[0].id : null;
  $("drafts").replaceChildren(...(drafts.length > 1 ? drafts.map((d) =>
    el("img", { src: d.url, title: d.prompt, class: d.id === selected ? "on" : "",
                onclick: () => { selected = d.id; render(state); } })) : []));
  const d = drafts.find((x) => x.id === selected);
  $("draft").classList.toggle("hidden", !d);
  $("draft-empty").classList.toggle("hidden", !!d);
  if (d) $("draft").src = d.url;

  const hasClip = d && d.clip_score !== null && d.clip_score !== undefined;
  $("clip").classList.toggle("hidden", !hasClip);
  $("meter").classList.toggle("hidden", !hasClip);
  if (hasClip) {
    $("clip").textContent = `machine match ${d.clip_score.toFixed(2)}`;
    // CLIP cosine similarity rarely leaves 0.15–0.40; stretch that range for the bar.
    const pct = Math.min(100, Math.max(0, ((d.clip_score - 0.15) / 0.25) * 100));
    $("meter").firstElementChild.style.width = `${pct}%`;
  }

  $("left").textContent = `${data.drafts_left} generation${data.drafts_left === 1 ? "" : "s"} left`;
  $("btn-generate").disabled = busy || data.drafts_left === 0;
  $("btn-submit").disabled = busy || !d;
  $("btn-skip").disabled = busy;
}

async function load(path = "/api/given", opts = {}) {
  try { render(await api(path, opts)); }
  catch (e) { setStatus(e.message, true); }
}

async function withBusy(label, fn) {
  busy = true; render(state); setStatus(label);
  try { await fn(); setStatus(""); }
  catch (e) { setStatus(e.message, true); }
  finally { busy = false; if (state) render(state); }
}

$("prompt").addEventListener("input", () => {
  if (promptKey()) localStorage.setItem(promptKey(), $("prompt").value);
});

$("btn-generate").onclick = () => {
  const prompt = $("prompt").value.trim();
  if (!prompt) { setStatus("Write a description first.", true); return; }
  withBusy("Generating… this takes a few seconds.", async () => {
    selected = null;
    render(await api("/api/generate", { json: { prompt, aspect_ratio: $("aspect").value } }));
  });
};

$("btn-submit").onclick = () => withBusy("Passing it on…", async () => {
  const draftUrl = $("draft").src;
  const key = promptKey();
  const r = await api("/api/submit", { json: { draft_id: selected } });
  if (key) localStorage.removeItem(key);
  $("done-img").src = draftUrl;
  $("done-depth").textContent = r.depth;
  state = null;
  show("done");
});

$("btn-skip").onclick = () => withBusy("Finding another image…", async () => {
  render(await api("/api/skip", { method: "POST" }));
});

$("btn-again").onclick = () => load();
$("btn-retry").onclick = () => load();

load();
// Keep the hold on the image alive while the page is open and in use.
setInterval(() => { if (state && state.given && !busy && !document.hidden) load(); }, 60_000);
