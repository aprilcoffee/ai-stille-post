// Installation view: plays each chain from seed to its newest end, one step at a time.
// Options: /screen?seconds=8  (time per image)  &chain=<id>  (only one chain)
const params = new URLSearchParams(location.search);
const SECONDS = Number(params.get("seconds")) || 8;
const ONLY = params.get("chain");

let queue = [];

// How long the words stand alone before the image made from them arrives: reading time,
// about 0.25 s a word, at least 3 s, at most 14 s, scaled by ?seconds (8 is the default).
const WORD_SECONDS = 0.25, WORDS_MIN = 3, WORDS_MAX = 14;
function wordsHoldMs(text) {
  const n = (text || "").trim().split(/\s+/).filter(Boolean).length;
  const s = Math.min(WORDS_MAX, Math.max(WORDS_MIN, n * WORD_SECONDS));
  return s * (SECONDS / 8) * 1000;
}

function newestPath(chain) {
  // Follow the branch whose end is newest, so the screen shows what is happening now.
  const kids = childrenMap(chain.nodes);
  const newestBelow = {};
  const visit = (n) => {
    let t = n.created_at;
    for (const c of kids[n.id] || []) t = Math.max(t, visit(c));
    return (newestBelow[n.id] = t);
  };
  const seed = chain.nodes.find((n) => n.id === chain.seed);
  if (!seed) return [];
  visit(seed);
  const path = [seed];
  let cur = seed;
  while ((kids[cur.id] || []).length) {
    cur = kids[cur.id].reduce((a, b) => (newestBelow[b.id] > newestBelow[a.id] ? b : a));
    path.push(cur);
  }
  return path;
}

async function refill() {
  try {
    const { chains } = await api("/api/archive");
    for (const c of chains) {
      if (ONLY && c.id !== ONLY) continue;
      const path = newestPath(c);
      if (path.length < 2) continue;  // nothing to show yet beyond the seed
      path.forEach((n, i) => queue.push({ chain: c, node: n, i, total: path.length }));
    }
  } catch { /* server unreachable: try again next round */ }
}

async function step() {
  if (!queue.length) await refill();
  const item = queue.shift();
  if (!item) { setTimeout(step, 10_000); return; }
  const { chain, node, i, total } = item;
  const img = document.getElementById("s-img");
  const prompt = document.getElementById("s-prompt");
  img.classList.add("fade"); prompt.classList.add("fade");
  // fade-to-loss: wait for the CSS fade (--m-leave on --e-leave) to finish; instant with reduced motion
  await new Promise((r) => setTimeout(r, REDUCED_MOTION ? 0 : MOTION.leave * 1000));
  // The words come first, alone; the image made from them follows.
  document.getElementById("s-label").textContent =
    node.kind === "seed" ? "The seed image" : `Step ${node.depth}`;
  prompt.textContent = node.kind === "seed" ? "" : node.prompt;
  document.getElementById("s-where").textContent = `${chain.title}, ${i + 1} of ${total}`;
  prompt.classList.remove("fade");
  img.src = withToken(node.url);
  await img.decode().catch(() => {});
  if (node.kind !== "seed") await new Promise((r) => setTimeout(r, wordsHoldMs(node.prompt)));
  img.classList.remove("fade");
  setTimeout(step, SECONDS * 1000 * (node.kind === "seed" ? 0.6 : 1));
}

step();
