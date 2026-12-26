// Shared helpers for every page.
const ADMIN_TOKEN = new URLSearchParams(location.search).get("token") || "";
const REDUCED_MOTION = matchMedia("(prefers-reduced-motion: reduce)").matches;

// The static copy (server.py export-static marks its pages <html data-static>): no server, so the
// app's addresses become files beside the page. /api/X -> api/X.json;
// /img/<cid>/<nid>.png?w=W -> img/<cid>/<nid>-<the smallest copy at least W wide>.jpg (no w: the largest).
const STATIC = document.documentElement.hasAttribute("data-static");
const STATIC_WIDTHS = [160, 320, 960];   // server.py STATIC_WIDTHS
function staticPath(path) {
  const img = path.match(/^\/img\/([^/]+)\/([^/.]+)\.png(?:\?w=(\d+))?$/);
  if (img) {
    const w = STATIC_WIDTHS.find((x) => x >= Number(img[3] || Infinity)) || STATIC_WIDTHS.at(-1);
    return `img/${img[1]}/${img[2]}-${w}.jpg`;
  }
  if (path.startsWith("/api/")) return `${path.slice(1).split("?")[0]}.json`;
  return path;
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (ADMIN_TOKEN) headers["X-Admin-Token"] = ADMIN_TOKEN;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    opts = { ...opts, method: opts.method || "POST", body: JSON.stringify(opts.json) };
  }
  const res = await fetch(path, { ...opts, headers });
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) throw Object.assign(new Error((data && data.error) || `Request failed (${res.status})`), { status: res.status, data });
  return data;
}

function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    e.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return e;
}

function fmtTime(ts) {
  return new Date(ts * 1000).toLocaleString(undefined,
    { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function withToken(url) {
  return ADMIN_TOKEN ? `${url}${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(ADMIN_TOKEN)}` : url;
}

function childrenMap(nodes) {
  const kids = {};
  for (const n of nodes) (kids[n.parent] ||= []).push(n);
  for (const k in kids) kids[k].sort((a, b) => a.created_at - b.created_at);
  return kids;
}

// The tree as lanes: a first child stays in its parent's lane, every other child opens a new lane.
// at: step id -> lane; order: depth first, the oldest branch first.
function lanes(nodes) {
  const kids = childrenMap(nodes), at = new Map(), order = [];
  const root = nodes.find((n) => !n.parent || !nodes.some((m) => m.id === n.parent));
  let next = 0;
  const walk = (n, lane) => { at.set(n.id, lane); order.push(n); (kids[n.id] || []).forEach((k, i) => walk(k, i ? ++next : lane)); };
  if (root) walk(root, 0);
  return { at, kids, order, count: next + 1, root };
}

// Motion (motion.dev) ships with the app in static/vendor, so it also works
// offline at a venue. With reduced motion turned on, nothing animates.
//
// Motion tokens, named by what the movement means. The same values are CSS custom
// properties in style.css (--m-*, --e-*): change both together. Seconds here, ms there.
// No springs, no overshoot, no bounce: every curve stays inside 0..1.
//   arrive  a thing is put in front of you (the given image, a new image)
//   hand    a thing is carried from one place to another (FLIP moves, the hand-over)
//   settle  words or a reading appear and come to rest
//   quick   the interface answering a touch; nothing interactive is slower than this
//   leave   a thing goes away for good (fade-to-loss on /screen)
const MOTION = Object.freeze({
  arrive: 1.0,
  hand: 0.7,
  settle: 0.4,
  quick: 0.2,
  leave: 1.6,
  shift: 3,                                     // px: the most an arriving thing may travel
  ease: Object.freeze({
    arrive: Object.freeze([0.16, 1, 0.3, 1]),   // expo-out-like: a moved thing reaches its place, long soft rest
    cross: Object.freeze([0.45, 0, 0.55, 1]),   // gentle in-out, for opacity cross-fades
    leave: Object.freeze([0.55, 0, 0.75, 0.4]), // holds, then lets go (ease-in, no undershoot)
  }),
});
