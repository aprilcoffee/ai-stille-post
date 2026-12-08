// Front page: one given image, a description, the machine's reading, a choice.
const $ = (id) => document.getElementById(id);
let state = null;      // last /api/given payload
let selected = null;   // the try currently shown
let busy = false;

function show(section) {
  for (const id of ["work", "none", "done"]) $(id).classList.toggle("hidden", id !== section);
}

function setStatus(msg, isError = false) {
  $("status").textContent = msg || "";
  $("status").classList.toggle("error", isError);
}

function growTextarea() {
  const t = $("prompt");
  t.style.height = "auto";
  t.style.height = `${t.scrollHeight}px`;
}

const promptKey = () => (state && state.given ? `tgi_prompt_${state.given.url}` : null);

function renderReading(scores) {
  const has = scores && scores.match != null;
  $("reading").classList.toggle("hidden", !has);
  if (!has) return;
  $("v-match").textContent = `${Math.round(scores.match * 100)}%`;
  $("b-match").style.width = `${Math.round(scores.match * 100)}%`;
  const sim = scores.similarity;
  $("v-sim").textContent = sim == null ? "–" : sim.toFixed(2);
  $("b-sim").style.width = `${Math.max(0, Math.min(1, sim || 0)) * 100}%`;
}

function render(data) {
  const previous = selected;
  state = data;
  if (!data.given) { show("none"); return; }
  show("work");

  if ($("given").getAttribute("src") !== data.given.url) {
    $("given").src = data.given.url;
    $("prompt").value = localStorage.getItem(promptKey()) || "";
    selected = null;
    animateIn($("given"), { opacity: [0, 1] }, { duration: 0.6, ease: "easeOut" });
  }
  if (!$("aspect").options.length) {
    for (const r of data.aspect_ratios) $("aspect").append(el("option", { value: r }, r === "1:1" ? "Square" : r));
  }

  const tries = data.drafts;  // newest first
  if (!selected || !tries.find((d) => d.id === selected)) selected = tries.length ? tries[0].id : null;
  const d = tries.find((x) => x.id === selected);

  $("pair").classList.toggle("has-draft", !!d);
  $("draft-plate").classList.toggle("hidden", !d);
  $("given-caption").textContent = d ? "Given" : "The image you were given";
  if (d && $("draft").getAttribute("src") !== d.url) {
    $("draft").src = d.url;
    if (d.id !== previous) {
      animateIn($("draft"), { opacity: [0, 1], transform: ["translateY(12px)", "none"] },
        { duration: 0.5, ease: "easeOut" });
    }
  }
  renderReading(d && d.scores);

  $("tries").classList.toggle("hidden", tries.length < 2);
  $("tries").replaceChildren(el("span", { class: "note" }, "Your tries"),
    ...tries.slice().reverse().map((t, i) => el("img", {
      src: t.url, alt: `Try ${i + 1}: ${t.prompt}`, title: t.prompt, tabindex: 0,
      "aria-pressed": String(t.id === selected),
      onclick: () => { selected = t.id; render(state); },
      onkeydown: (e) => { if (e.key === "Enter") { selected = t.id; render(state); } },
    })));

  $("btn-generate").textContent = d ? "Generate again" : "Generate";
  $("btn-generate").classList.toggle("quiet", !!d);  // once there is an image, adding it is the main choice
  $("btn-generate").disabled = busy || data.drafts_left === 0;
  $("btn-submit").classList.toggle("hidden", !d);
  $("btn-submit").disabled = busy;
  $("btn-skip").disabled = busy;
  $("left").textContent = data.drafts_left === 0
    ? "No tries left. Add one of your images to the chain."
    : `${data.drafts_left} ${data.drafts_left === 1 ? "try" : "tries"} left`;
  growTextarea();
}

async function load(path = "/api/given", opts = {}) {
  try { render(await api(path, opts)); } catch (e) { setStatus(e.message, true); }
}

async function withBusy(label, fn) {
  busy = true; render(state); setStatus(label);
  try { await fn(); setStatus(""); } catch (e) { setStatus(e.message, true); }
  finally { busy = false; if (state) render(state); }
}

$("prompt").addEventListener("input", () => {
  growTextarea();
  if (promptKey()) localStorage.setItem(promptKey(), $("prompt").value);
});
$("prompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) $("btn-generate").click();
});

$("btn-generate").onclick = () => {
  const prompt = $("prompt").value.trim();
  if (!prompt) { setStatus("Write a description first.", true); $("prompt").focus(); return; }
  withBusy("Generating your image. This takes a few seconds.", async () => {
    selected = null;
    render(await api("/api/generate", { json: { prompt, aspect_ratio: $("aspect").value } }));
  });
};

$("btn-submit").onclick = () => withBusy("Adding your image to the chain.", async () => {
  const url = $("draft").getAttribute("src");
  const key = promptKey();
  const r = await api("/api/submit", { json: { draft_id: selected } });
  if (key) localStorage.removeItem(key);
  $("done-img").src = url;
  $("done-depth").textContent = r.depth;
  state = null; selected = null;
  $("given").removeAttribute("src"); $("draft").removeAttribute("src");
  show("done");
  animateIn($("done-img"), { opacity: [0, 1], transform: ["scale(0.96)", "none"] },
    { duration: 0.6, ease: "easeOut" });
});

$("btn-skip").onclick = () => withBusy("Finding another image.", async () => {
  render(await api("/api/skip", { method: "POST" }));
});
$("btn-again").onclick = () => load();
$("btn-retry").onclick = () => load();

load();
// Keep the image held for this person while the page is open.
setInterval(() => { if (state && state.given && !busy && !document.hidden) load(); }, 60_000);
