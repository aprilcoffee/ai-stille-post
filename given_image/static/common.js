// Shared helpers for every page.
const ADMIN_TOKEN = new URLSearchParams(location.search).get("token") || "";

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

// Longest root-to-leaf path through a chain's visible nodes (for the screen).
function childrenMap(nodes) {
  const kids = {};
  for (const n of nodes) (kids[n.parent] ||= []).push(n);
  for (const k in kids) kids[k].sort((a, b) => a.created_at - b.created_at);
  return kids;
}
