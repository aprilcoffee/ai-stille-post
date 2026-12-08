// Front page. The layout moves through three stages, set as a class on #work:
//   looking    only the given image and the line to write on
//   making     the new image is being generated
//   deciding   given + words on the left, new image + rating + "Add" on the right
const $ = (id) => document.getElementById(id);
let state = null;      // last /api/given payload
let selected = null;   // the try currently shown
let busy = false;

function show(section) {
  for (const id of ["work", "none", "done"]) $(id).classList.toggle("hidden", id !== section);
}
function setStage(stage) {
  $("work").classList.remove("looking", "making", "deciding");
  $("work").classList.add(stage);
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

// New images take the format of the given image (nearest supported ratio).
function aspectForGiven() {
  const img = $("given");
  const ratios = (state && state.aspect_ratios) || ["1:1"];
  if (!img.naturalWidth) return "1:1";
  const r = img.naturalWidth / img.naturalHeight;
  return ratios.reduce((best, a) => {
    const [w, h] = a.split(":").map(Number);
    const [bw, bh] = best.split(":").map(Number);
    return Math.abs(Math.log(w / h / r)) < Math.abs(Math.log(bw / bh / r)) ? a : best;
  });
}

function updateGenerateButton() {
  const hasText = $("prompt").value.trim().length > 0;
  const deciding = $("work").classList.contains("deciding");
  $("btn-generate").classList.toggle("hidden", !hasText);
  $("btn-generate").textContent = deciding ? "Try again" : "Generate";
  $("btn-generate").classList.toggle("quiet", deciding);
  $("btn-generate").disabled = busy || (state && state.drafts_left === 0);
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

  const tries = data.drafts;  // newest first
  if (!selected || !tries.find((d) => d.id === selected)) selected = tries.length ? tries[0].id : null;
  const d = tries.find((x) => x.id === selected);

  if (busy && $("work").classList.contains("making")) {
    // keep the making stage until the request returns
  } else {
    setStage(d ? "deciding" : "looking");
  }

  if (d && $("draft").getAttribute("src") !== d.url) {
    $("draft").src = d.url;
    if (d.id !== previous) {
      animateIn($("draft"), { opacity: [0, 1], transform: ["translateY(12px)", "none"] },
        { duration: 0.5, ease: "easeOut" });
    }
  }

  const sim = d && d.scores ? d.scores.similarity : null;
  $("rating").classList.toggle("hidden", sim == null);
  if (sim != null) $("rating-value").textContent = sim.toFixed(2);

  $("tries").classList.toggle("hidden", tries.length < 2);
  $("tries").replaceChildren(...tries.slice().reverse().map((t, i) => el("img", {
    src: t.url, alt: `Try ${i + 1}: ${t.prompt}`, title: t.prompt, tabindex: 0,
    "aria-pressed": String(t.id === selected),
    onclick: () => { selected = t.id; render(state); },
    onkeydown: (e) => { if (e.key === "Enter") { selected = t.id; render(state); } },
  })));

  $("btn-submit").disabled = busy;
  $("btn-skip").disabled = busy;
  if (data.drafts_left === 0 && !busy) setStatus("No more tries for this image. Add one of your images to the chain, or ask for a different image.");
  updateGenerateButton();
  growTextarea();
}

async function load(path = "/api/given", opts = {}) {
  try { render(await api(path, opts)); } catch (e) { setStatus(e.message, true); }
}

async function withBusy(fn) {
  busy = true; render(state); setStatus("");
  try { await fn(); } catch (e) { setStatus(e.message, true); }
  finally { busy = false; if (state) render(state); }
}

$("prompt").addEventListener("input", () => {
  growTextarea();
  updateGenerateButton();
  if (promptKey()) localStorage.setItem(promptKey(), $("prompt").value);
});
$("prompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !$("btn-generate").disabled) $("btn-generate").click();
});

$("btn-generate").onclick = () => {
  const prompt = $("prompt").value.trim();
  if (!prompt) return;
  setStage("making");
  withBusy(async () => {
    selected = null;
    const data = await api("/api/generate", { json: { prompt, aspect_ratio: aspectForGiven() } });
    busy = false;
    render(data);
  }).catch(() => {});
};

$("btn-submit").onclick = () => withBusy(async () => {
  const url = $("draft").getAttribute("src");
  const key = promptKey();
  await api("/api/submit", { json: { draft_id: selected } });
  if (key) localStorage.removeItem(key);
  $("done-img").src = url;
  state = null; selected = null;
  $("given").removeAttribute("src"); $("draft").removeAttribute("src");
  show("done");
  animateIn($("done-img"), { opacity: [0, 1], transform: ["scale(0.96)", "none"] },
    { duration: 0.6, ease: "easeOut" });
});

$("btn-skip").onclick = () => withBusy(async () => {
  render(await api("/api/skip", { method: "POST" }));
});
$("btn-again").onclick = () => load();
$("btn-retry").onclick = () => load();

load();
// Keep the image held for this person while the page is open.
setInterval(() => { if (state && state.given && !busy && !document.hidden) load(); }, 60_000);
