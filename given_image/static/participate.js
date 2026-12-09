// Front page. The layout moves through three stages, set as a class on #work:
//   looking    only the given image and the line to write on
//   making     the new image is being generated
//   deciding   given + words on the left, new image + rating + "Pass it on" on the right
const $ = (id) => document.getElementById(id);
let state = null;      // last /api/given payload
let selected = null;   // the try currently shown
let busy = false;
let triesOpen = false;  // the strip of earlier tries is folded behind a text link

// Stage changes are announced politely to screen readers; focus moves only on the two
// moments that change what the page is about (the new image arrives; the image is passed on).
function announce(msg) {
  const a = $("announce");
  a.textContent = "";
  setTimeout(() => { a.textContent = msg; }, 50);
}

function show(section) {
  for (const id of ["work", "none", "done"]) $(id).classList.toggle("hidden", id !== section);
}
function setStage(stage) {
  const work = $("work");
  if (work.classList.contains(stage)) return;
  const apply = () => {
    work.classList.remove("looking", "making", "deciding");
    work.classList.add(stage);
  };
  // Leaving or entering "looking" changes the layout from one column to two:
  // slide the given image and the words to their new place instead of jumping.
  if (work.classList.contains("looking") || stage === "looking") {
    flip([$("given")], apply);  // the image moves; text never scales
    const settle = { duration: MOTION.settle, delay: MOTION.quick, ease: ease("cross") };
    animateIn(document.querySelector(".writing"), { opacity: [0, 1] }, settle);
    animateIn(document.querySelector(".new-block"), { opacity: [0, 1] }, settle);
  } else {
    apply();
  }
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
  $("btn-generate").textContent = deciding ? "Try again" : "Make an image";
  // once there is an image, asking for another is a quiet text link; "Pass it on" is the one solid object
  $("btn-generate").classList.toggle("link", deciding);
  $("btn-generate").disabled = busy || (state && state.drafts_left === 0);
}

function render(data) {
  const previous = selected;
  state = data;
  if (!data.given) { show("none"); return; }
  show("work");

  if ($("given").getAttribute("src") !== data.given.url) {
    $("given").src = data.given.url;
    const n = data.given.depth || 0;
    $("lineage").textContent = n === 0 ? "Nobody has described this image yet."
      : n === 1 ? "One person looked at this before you." : `${n} people looked at this before you.`;
    $("prompt").value = localStorage.getItem(promptKey()) || "";
    selected = null;
    arriveImage($("given"));  // put in front of you: ~1 s, a 3 px settle, never a flash
  }

  const tries = data.drafts;  // newest first
  if (!selected || !tries.find((d) => d.id === selected)) selected = tries.length ? tries[0].id : null;
  const d = tries.find((x) => x.id === selected);

  if (busy && $("work").classList.contains("making")) {
    // keep the making stage until the request returns
  } else {
    setStage(d ? "deciding" : "looking");
  }

  if (d && d.aspect_ratio) {
    const [w, h] = d.aspect_ratio.split(":").map(Number);
    document.querySelector(".new-block").style.setProperty("--pending-r", String(w / h));
  }
  if (d && $("draft").getAttribute("src") !== d.url) {
    $("draft").src = d.url;
    if (d.id !== previous) {
      arriveImage($("draft"));  // choreographed against the given image in R5
    }
  }

  const sim = d && d.scores ? d.scores.similarity : null;
  $("rating").classList.toggle("hidden", sim == null);
  if (sim != null) {
    // the reading simply appears, after the image has nearly arrived: no counting up
    // (it is a measurement, not a score), and never ahead of the image it measures
    $("rating-value").textContent = sim.toFixed(2);
    if (d.id !== previous) {
      animateIn($("rating"), { opacity: [0, 1] }, { duration: MOTION.settle, delay: MOTION.arrive * 0.8, ease: ease("cross") });
    }
  }

  if (tries.length < 2) triesOpen = false;
  $("btn-tries").classList.toggle("hidden", tries.length < 2);
  $("btn-tries").setAttribute("aria-expanded", String(triesOpen));
  $("btn-tries").textContent = triesOpen ? "Fold your tries" : `Your earlier tries (${tries.length})`;
  $("tries").classList.toggle("hidden", tries.length < 2 || !triesOpen);
  $("tries").replaceChildren(...tries.slice().reverse().map((t, i) => el("img", {
    src: t.url, alt: `Try ${i + 1}: ${t.prompt}`, title: t.prompt, tabindex: 0, role: "button",
    "aria-pressed": String(t.id === selected),
    onclick: () => { selected = t.id; render(state); },
    onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selected = t.id; render(state); } },
  })));

  $("btn-submit").disabled = busy;
  $("btn-skip").disabled = busy;
  if (data.drafts_left === 0 && !busy) setStatus("No more tries for this image. Pass one of your images on, or ask for a different image.");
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
  // Enter makes the image; Shift+Enter starts a new line.
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (!$("btn-generate").disabled && !$("btn-generate").classList.contains("hidden")) $("btn-generate").click();
  }
});

$("btn-generate").onclick = () => {
  const prompt = $("prompt").value.trim();
  if (!prompt) return;
  const aspect = aspectForGiven();
  const [aw, ah] = aspect.split(":").map(Number);
  const block = document.querySelector(".new-block");
  block.style.setProperty("--pending-ratio", `${aw} / ${ah}`);
  block.style.setProperty("--pending-r", String(aw / ah));
  setStage("making");
  announce("Making an image from your words.");
  withBusy(async () => {
    selected = null;
    const data = await api("/api/generate", { json: { prompt, aspect_ratio: aspect } });
    busy = false;
    render(data);
    // the new image is now beside the given one: take the reader there
    $("new-plate").focus({ preventScroll: matchMedia("(min-width: 601px)").matches });
    announce("The image made from your words is here, beside the image you were given.");
  }).catch(() => {});
};

$("btn-submit").onclick = () => withBusy(async () => {
  const url = $("draft").getAttribute("src");
  const key = promptKey();
  const chosen = state && state.drafts.find((x) => x.id === selected);
  const wrote = (chosen && chosen.prompt) || $("prompt").value.trim();
  await api("/api/submit", { json: { draft_id: selected } });
  $("done-words").textContent = wrote;
  if (key) localStorage.removeItem(key);
  // The chosen image travels into the confirmation: you see it go into the chain.
  const from = $("draft").getBoundingClientRect();
  $("done-img").src = url;
  $("done-given").src = $("given").getAttribute("src");
  await Promise.all([$("done-img").decode(), $("done-given").decode()]).catch(() => {});
  state = null; selected = null;
  show("done");
  $("given").removeAttribute("src"); $("draft").removeAttribute("src");
  flipFrom($("done-img"), from);  // MOTION.hand on the arrive curve
  // The chain piece is there first, so the image has a slot to land in; the words follow.
  for (const t of document.querySelectorAll("#done .was, #done .line, #done .next")) {
    animateIn(t, { opacity: [0, 1] }, { duration: MOTION.quick, ease: ease("cross") });
  }
  for (const t of document.querySelectorAll("#done h1, #done p, #done .row")) {
    animateIn(t, { opacity: [0, 1] }, { duration: MOTION.settle, delay: MOTION.hand * 0.85, ease: ease("cross") });
  }
  $("announce").textContent = "";
  $("done-title").focus({ preventScroll: true });
});

$("btn-skip").onclick = () => withBusy(async () => {
  render(await api("/api/skip", { method: "POST" }));
});
$("btn-tries").onclick = () => { triesOpen = !triesOpen; if (state) render(state); };
$("btn-again").onclick = () => { announce("A new image is given to you."); load(); };
$("btn-retry").onclick = () => load();

load();
// Keep the image held for this person while the page is open.
setInterval(() => { if (state && state.given && !busy && !document.hidden) load(); }, 60_000);
