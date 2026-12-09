// Shared helpers for every page.
const ADMIN_TOKEN = new URLSearchParams(location.search).get("token") || "";
const REDUCED_MOTION = matchMedia("(prefers-reduced-motion: reduce)").matches;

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
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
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

// Motion (motion.dev) ships with the app in static/vendor, so it also works
// offline at a venue. With reduced motion turned on, nothing animates.
function motion() {
  return REDUCED_MOTION ? null : (window.Motion || null);
}
function animateIn(target, keyframes, options) {
  const m = motion();
  if (m && target) return m.animate(target, keyframes, options);
}

// FLIP: let `change()` move elements, then animate each from where it was.
// Images also scale; text only moves, so it never looks stretched.
function flip(targets, change, options = { duration: 0.55, ease: [0.22, 1, 0.36, 1] }) {
  const m = motion();
  targets = targets.filter(Boolean);
  const before = targets.map((t) => t.getBoundingClientRect());
  change();
  if (!m) return;
  targets.forEach((t, i) => flipFrom(t, before[i], options));
}
function flipFrom(target, before, options = { duration: 0.55, ease: [0.22, 1, 0.36, 1] }) {
  const m = motion();
  if (!m || !before || !before.width) return;
  const after = target.getBoundingClientRect();
  if (!after.width) return;
  const dx = before.left - after.left, dy = before.top - after.top;
  const s = target.tagName === "IMG" ? before.width / after.width : 1;
  if (Math.abs(dx) < 1 && Math.abs(dy) < 1 && Math.abs(s - 1) < 0.01) return;
  target.style.transformOrigin = "top left";
  // Explicit end values: Motion can't interpolate to "none", which left elements stuck.
  const a = m.animate(target, { transform: [`translate(${dx}px, ${dy}px) scale(${s})`, "translate(0px, 0px) scale(1)"] }, options);
  a.finished.then(() => { target.style.transform = ""; target.style.transformOrigin = ""; }).catch(() => {});
}

// Count a number up, like a reading being taken.
function countTo(node, value, digits = 2) {
  const m = motion();
  if (!m) { node.textContent = value.toFixed(digits); return; }
  m.animate(0, value, { duration: 0.9, ease: "easeOut",
    onUpdate: (v) => { node.textContent = v.toFixed(digits); } });
}
