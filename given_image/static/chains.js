// The archive: one endless horizontal journey (ui/ARCHIVE.md, ui/ARCHIVE_PLAN.md).
// image -> the words someone wrote about it -> the image made from those words -> ...
// You arrive at a random place (or a permalink); the wheel, trackpad, keys and swipes carry you
// along the line; a click on an image takes you elsewhere (the other path at a fork, else a chain
// that shares the rarest word you just read, else a chain you have not visited), across a seam
// that stays in the line. At a chain's end the line carries on into another chain's seed.
// Nothing here measures: no number but "step n of m", no count, no map. The DOM contract
// (.j-img, .j-words > .j-text, .j-seam, .j-end, #where, #copy, #hint, #announce) is the comment at
// the top of templates/chains.html.
//
// The track is a transform-translated layer. Every item has a known x and width (images from w/h
// sent by the server, words measured once when they are laid out), so nothing reflows under the
// reader. Only items within [-2vw, +3vw] of the view are in the DOM; the rest keep their positions.
(() => {
  "use strict";
  const PAGE = 24;              // nodes per journey call
  const AHEAD = 3;              // fetch more when less than this many viewport widths remain ahead
  const BEHIND_MOUNT = 2, AHEAD_MOUNT = 3;  // mounted window, in viewport widths around the view's left
  const KEEP_BEHIND = 160;      // items kept far behind before the oldest are let go (re-fetched on return)
  const TAU = 55;               // ms: the camera's smoothing (settles in ~150 ms), no snap
  const URL_EVERY = 1000;       // ms: replaceState at most this often while travelling
  const URL_EVERY_DRIFT = 5000; // ms: ... and while the line drifts by itself (no history churn)
  const RM = typeof REDUCED_MOTION !== "undefined" && REDUCED_MOTION;

  // ---------------------------------------------------------------- state
  const S = {
    items: [],          // { kind: img|words|seam|end, seg, node, x, w, el, ...} in line order
    segs: [],           // one per chain visit: { cid, chain, first, last, backMore, ended, cont, alive, ... }
    x: 0, tx: 0,        // camera: the track coordinate at the view's left edge (current, target)
    glide: null,        // a timed move (keys, jump): { from, to, t0, dur, ease }
    dir: 1, moving: false, last: 0,
    jumps: [], hist: 0, // jumps made (history entries 1..n), the entry we are on
    forks: new Set(),   // fork nodes whose other path was already taken this visit
    g: null,            // geometry read from CSS
    arrivedX: 0, hinted: false, where: "", whereSeg: null, place: "", urlAt: 0, urlTimer: 0,
  };
  let view, track, whereEl, copyBtn, hintEl, announceEl, journeyEl;
  const elItem = new WeakMap();  // element -> item

  // ---------------------------------------------------------------- small helpers
  const seen = {
    list() { try { return JSON.parse(sessionStorage.getItem("j_seen") || "[]"); } catch { return []; } },
    add(cid) { const l = this.list().filter((c) => c !== cid); l.push(cid); sessionStorage.setItem("j_seen", JSON.stringify(l.slice(-500))); },
  };
  const fmtDate = (ts) => new Date(ts * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  const thumbW = () => (innerWidth >= 1920 ? 1440 : 960);
  const placePath = (cid, nid) => `/chains/${cid}/${nid}`;

  // cubic-bezier easing (the motion tokens in common.js), solved by Newton steps
  function bezier([x1, y1, x2, y2]) {
    const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
    const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    const X = (t) => ((ax * t + bx) * t + cx) * t, Y = (t) => ((ay * t + by) * t + cy) * t;
    const dX = (t) => (3 * ax * t + 2 * bx) * t + cx;
    return (p) => {
      if (p <= 0) return 0; if (p >= 1) return 1;
      let t = p;
      for (let i = 0; i < 8; i++) { const d = dX(t); if (Math.abs(d) < 1e-6) break; t -= (X(t) - p) / d; }
      return Y(Math.min(1, Math.max(0, t)));
    };
  }
  const EASE = {
    arrive: bezier((typeof MOTION !== "undefined" && MOTION.ease.arrive) || [0.16, 1, 0.3, 1]),
    cross: bezier((typeof MOTION !== "undefined" && MOTION.ease.cross) || [0.45, 0, 0.55, 1]),
  };

  // ---------------------------------------------------------------- geometry (from style.css)
  function readGeometry() {
    const probe = el("div", { style: "position:absolute;left:-99999px;top:0;visibility:hidden;pointer-events:none" },
      el("div", { style: "height:var(--img-h);width:var(--img-wmax)" }),
      el("div", { style: "width:var(--gap-in)" }), el("div", { style: "width:var(--gap-out)" }),
      el("div", { style: "width:var(--seam-w)" }));
    journeyEl.append(probe);
    const stack = getComputedStyle(journeyEl).getPropertyValue("--stack").trim() === "1";
    const [a, gi, go, sw] = probe.children;
    const r = a.getBoundingClientRect();
    const vw = view.clientWidth || innerWidth;
    const g = { vw, imgH: r.height, imgWmax: r.width, gapIn: gi.getBoundingClientRect().width,
      gapOut: go.getBoundingClientRect().width, seamW: Math.round(sw.getBoundingClientRect().width),
      m: vw <= 600 ? 16 : 32, stack,
      // an arrival after a jump may slide a very wide image out at the left until the words it
      // leads to are whole in view, keeping its right edge at least this far into the view (style.css)
      arriveKeep: parseFloat(getComputedStyle(journeyEl).getPropertyValue("--arrive-keep")) || 0 };
    probe.remove();
    return g;
  }
  const imgWidth = (n) => Math.round(Math.min(S.g.imgH * (n.w / n.h || 1.75), S.g.imgWmax));

  // ---------------------------------------------------------------- elements
  function build(it) {
    let e;
    if (it.kind === "img") {
      const n = it.node;
      // alt = the words that made the image (decided, archive round 3): the machine made it from
      // those words alone, so a reader who cannot see it is given it exactly as the machine was.
      // The words written ABOUT it follow it in the line as text; they are not repeated here.
      // A seed was made by no one's words: it is named as the chain's first image.
      const alt = n.prompt || `The first image of ${it.seg.chain.title}, before anyone described it.`;
      e = el("button", { class: "j-img", type: "button", style: `--ar:${(n.w / n.h).toFixed(5)}`, "aria-describedby": "j-img-how" },
        el("img", { alt, decoding: "async", draggable: "false", src: withToken(`${n.url}?w=${thumbW()}`) }));
    } else if (it.kind === "words") {
      e = el("div", { class: "j-words" }, el("p", { class: "j-text" }, ...withBridge(it.node.prompt, it.bridge)));
      if (it.cols) e.style.setProperty("--cols", it.cols);
    } else if (it.kind === "seam") {
      // what you read while crossing: the bridge word; at a fork, where the other path leaves the
      // line; else the opening of the words ahead (seamLine). The title, quiet, under it.
      const at = it.node && it.node.depth > 1 ? `step ${it.node.depth - 1}` : "the seed";
      e = el("div", { class: "j-seam" }, el("div", { class: "j-seam-in" },
        el("p", { class: "j-seam-title" }, it.seg.chain.title),
        it.word ? el("p", { class: "j-seam-word", style: `--len:${it.word.length}` }, it.word) : null,
        it.fork ? el("p", { class: "j-seam-fork" }, `another path from ${at}`) : null,
        !it.word && !it.fork && it.line ? el("p", { class: "j-seam-line" }, it.line) : null));
    } else {
      const c = it.seg.chain, n = it.node;
      e = el("div", { class: "j-end" }, el("div", { class: "j-end-in" },
        el("p", {}, "This is where ", el("span", { class: "j-title" }, c.title), " is now."),
        n.being_described ? el("p", {}, "Someone may be describing this image now.") : null,
        c.status === "closed" ? el("p", {}, "This chain was closed here.") : null));
    }
    e.style.left = `${it.x}px`;
    if (it.kind === "words" || it.kind === "end") e.style.width = `${it.w}px`;
    // phone portrait: words (or the end) stand under the image before them, in one panel (style.css)
    if (it.under) { e.classList.add("is-under"); e.style.setProperty("--ar", (it.under.node.w / it.under.node.h).toFixed(5)); }
    // phone portrait: an end and the seam after it stand at the height of the words column of the
    // panel coming in at the right (the seam's arriving image; style.css), so the threshold and the
    // words you read next share one line
    if (it.kind === "seam" || it.kind === "end") {
      const i = S.items.indexOf(it), nx = it.kind === "end" ? S.items[i + 1] : it, pv = S.items[i - 1];
      const n = nx && nx.kind === "seam" ? nx.node : it.node;
      if (n && n.w && n.h) {
        const ar = (n.w / n.h).toFixed(5);
        e.style.setProperty("--ar", ar);
        if (it.kind === "seam" && pv && pv.kind === "end" && pv.el) pv.el.style.setProperty("--ar", ar);
      }
    }
    elItem.set(e, it);
    return e;
  }

  // The bridge word (a jump through a word): its first whole-word match in these words, case
  // ignored, is wrapped <em class="j-bridge">. Text nodes only, never HTML from the words.
  function bridgeAt(text, word) {
    if (!text || !word || !/^[a-z]+$/i.test(word)) return -1;
    const m = new RegExp(`(^|[^a-z])(${word})(?![a-z])`, "i").exec(text);
    return m ? m.index + m[1].length : -1;
  }
  function withBridge(text, word) {
    const i = bridgeAt(text, word);
    if (i < 0) return [text];
    return [document.createTextNode(text.slice(0, i)), el("em", { class: "j-bridge" }, text.slice(i, i + word.length)),
      document.createTextNode(text.slice(i + word.length))];
  }
  // Mark the bridge in the words you arrive at: the first description after the seam that holds
  // the word, and the next one or two while it survives (consecutive descriptions of that segment).
  function markBridge(list, word) {
    if (!word) return;
    let marked = 0;
    for (const it of list) {
      if (it.kind !== "words") continue;
      if (bridgeAt(it.node.prompt, word) >= 0) { it.bridge = word; if (++marked >= 3) break; }
      else if (marked) break;
    }
  }

  // A seam with no bridge word and no fork: the opening of the first words ahead, a few words in the
  // reader's italic (cut at a word, at most ~6 words / 44 characters, with an ellipsis), so the
  // crossing always has something to read and it is the people's words, not the interface's.
  function seamLine(list) {
    const w = list.find((it) => it.kind === "words" && it.node.prompt);
    if (!w) return "";
    const words = w.node.prompt.trim().split(/\s+/);
    let out = "";
    for (const x of words.slice(0, 6)) { if ((out + " " + x).trim().length > 44) break; out = (out + " " + x).trim(); }
    out = out.replace(/[,;:.!?]+$/, "");
    return out && out.length < w.node.prompt.trim().length ? `${out}\u2026` : out;
  }

  // Measure words and end panels once, in one batch (two layout reads for the lot).
  function measure(list) {
    const todo = list.filter((it) => it.kind === "words" || it.kind === "end");
    if (!todo.length) return;
    const els = todo.map((it) => { it.cols = 0; const e = build(it); e.style.left = "-99999px"; e.style.width = ""; e.style.visibility = "hidden"; return e; });
    track.append(...els);
    const first = els.map((e) => { const t = e.firstChild; return [t.scrollWidth, t.offsetWidth, parseFloat(getComputedStyle(t).columnGap) || 0]; });
    todo.forEach((it, i) => {
      if (it.kind !== "words") return;
      const [sw, ow, gap] = first[i];
      it.cols = Math.max(1, Math.round((sw + gap) / (ow + gap)));
      it.colW = ow; it.gap = gap;
      els[i].style.setProperty("--cols", it.cols);
    });
    todo.forEach((it, i) => {
      const t = els[i].firstChild;
      it.textW = Math.ceil(Math.max(t.scrollWidth, t.getBoundingClientRect().width));
      it.w = Math.round(S.g.gapIn + it.textW + S.g.gapOut);
    });
    els.forEach((e) => e.remove());
  }

  // Item records for a run of nodes of one segment, in line order (not yet positioned).
  // A node is "words that made it, then the image"; the segment's first node shows only its image,
  // unless the segment leads with words (the other path at a fork).
  function itemsFor(seg, nodes, leadWords) {
    const out = [];
    nodes.forEach((n, i) => {
      if ((i > 0 || leadWords) && n.prompt) out.push({ kind: "words", seg, node: n });
      out.push({ kind: "img", seg, node: n, w: imgWidth(n) });
    });
    return out;
  }

  // ---------------------------------------------------------------- the line
  // Phone portrait (S.g.stack, from --stack in style.css): a step is one panel, 100vw wide: the image
  // on top, the words written about it under it (it.under = that image; same x). The image item then
  // advances the line by the panel (vw); the words under it by their own width (a second column
  // reaches to the right of the panel and pushes the next panel on). Elsewhere every item advances
  // by its own width, as before.
  function widthOf(it) { return it.kind === "seam" ? S.g.seamW : it.kind === "img" && S.g.stack ? S.g.vw : it.w; }
  const endOf = (it) => Math.round(Math.max(it.x + widthOf(it), it.under ? it.under.x + widthOf(it.under) : -Infinity));
  function pair(list, prev) {
    for (const it of list) {
      it.under = S.g.stack && it.kind === "words" && prev && prev.kind === "img" ? prev : null;
      prev = it;
    }
  }
  function place(list, x) {  // lay a run out from x; returns where the line goes on
    for (const it of list) {
      if (it.under) { it.x = it.under.x; x = Math.max(x, endOf(it)); } else { it.x = x; x = endOf(it); }
    }
    return x;
  }
  function append(list) {
    const last = S.items[S.items.length - 1];
    pair(list, last);
    measure(list);
    place(list, last ? endOf(last) : 0);
    S.items.push(...list);
    update();
  }
  // Insert before index i: the new items end where items[i] begins; everything before i moves left.
  function insertAt(i, list) {
    pair(list, S.items[i - 1]);
    if (S.items[i]) pair([S.items[i]], list[list.length - 1]);
    measure(list);
    const total = place(list, 0);
    for (let k = 0; k < i; k++) { S.items[k].x -= total; if (S.items[k].el) S.items[k].el.style.left = `${S.items[k].x}px`; }
    const x0 = (S.items[i] ? S.items[i].x : 0) - total;
    for (const it of list) it.x += x0;
    S.items.splice(i, 0, ...list);
    update();
  }

  // Where an item rests (the camera x that puts it in its reading place). The image's rule keeps
  // the next words partly in view (templates/chains.html); words rest with their text at the left.
  function rest(it) {
    const { vw, m, gapIn } = S.g;
    if (it.under) return rest(it.under);
    if (it.kind === "img" && S.g.stack) return Math.round(it.x - m);
    if (it.kind === "img") {
      // (polish) at rest on an image, its words are whole in view when the two fit side by side
      const nw = S.items[S.items.indexOf(it) + 1];
      const lead = nw && nw.kind === "words" && nw.textW && it.w + gapIn + nw.textW + 2 * m <= vw
        ? vw - m - nw.textW - gapIn - it.w : 0.8 * vw - it.w - gapIn;
      const x = Math.round(it.x - Math.max(m, Math.min(vw / 3, lead)));
      // the last image before a chain's end: the end's sentence is whole in view, or not yet in it
      // (never "This is where Seed 39" cut at the edge); words after an image may peek, an end may not
      const nx = S.items[S.items.indexOf(it) + 1];
      if (!nx || nx.kind !== "end") return x;
      const tl = nx.x + gapIn, whole = Math.round(tl + (nx.textW || nx.w - gapIn) + m - vw);
      return whole <= it.x - m ? Math.max(x, whole) : Math.min(x, Math.floor(tl - vw));
    }
    if (it.kind === "seam") {  // centred, but never cutting off the end of the chain before it
      const i = S.items.indexOf(it), prev = S.items[i - 1];
      const c = it.x + S.g.seamW / 2 - vw / 2;
      const x = Math.round(prev && prev.kind === "end" ? Math.min(c, prev.x + gapIn - m) : c);
      return endAhead(it, x, prev && prev.kind === "end" ? prev.x + gapIn - m : Infinity);
    }
    const tw = it.textW || it.w - gapIn;
    return Math.round(it.x + gapIn - Math.max(m, Math.min(vw / 3, vw - m - tw)));
  }
  // A resting place x near a seam may also show the arriving chain's own end (an arrival through a
  // word can land a few steps before it): its sentence is whole in view, or not in view at all.
  // hi: how far right x may go (the end before the seam stays whole).
  function endAhead(it, x, hi) {
    const { vw, m, gapIn } = S.g, i = S.items.indexOf(it);
    for (let k = i + 1; k < S.items.length && k < i + 8; k++) {
      const e = S.items[k];
      if (e.kind === "seam") break;
      if (e.kind !== "end") continue;
      const tl = e.x + gapIn, tr = tl + (e.textW || e.w - gapIn);
      if (tl >= x + vw - m || tr <= x + vw - m) return x;  // not in view, or whole
      const whole = Math.round(tr + m - vw);
      return whole <= hi ? whole : Math.min(x, Math.floor(tl - vw));
    }
    return x;
  }
  // Where the line comes to rest after a jump. As rest(), but an image so wide that the words it
  // leads to would start out of view (or cut at the right edge) slides out at the left until their
  // first column is whole in view, keeping its right edge at least --arrive-keep of the view in
  // (it stays the reading item: the orientation line and the permalink name the image you came to).
  // Not a key stop: the next key goes on to the words' own rest, the previous one back to the image's.
  function restArrive(it) {
    const x0 = rest(it), { vw, m, gapIn, arriveKeep } = S.g;
    if (S.g.stack || it.kind !== "img" || !arriveKeep) return x0;
    const nx = S.items[S.items.indexOf(it) + 1];
    if (!nx || nx.kind !== "words") return x0;
    const col = Math.min(nx.textW || nx.w, nx.colW || Infinity);
    const need = Math.ceil(nx.x + gapIn + col + m - vw);
    if (need <= x0) return x0;
    return Math.max(x0, Math.min(need, Math.floor(it.x + it.w - arriveKeep * vw)));
  }
  // Resting places for the keys: every item, and each further column of words wider than the view.
  // A seam is never a resting place on its own (plan 2.4, host a1 #4):
  //   after a chain's end, the end and the seam are one stop: rest(seam) keeps the end's text whole
  //     at the margin, then the word and title, then the new chain coming in;
  //   after a click, the seam stop keeps an edge of the image you clicked at the left, then the seam,
  //     then the arrival; it is skipped when the arrival's own rest already shows that.
  function seamStop(it) {
    const prev = S.items[S.items.indexOf(it) - 1];
    if (!prev || prev.kind === "end") return rest(it);
    const x = Math.round(it.x - Math.max(S.g.m + 24, 0.06 * S.g.vw));
    return endAhead(it, x, it.x - S.g.m);
  }
  function stops() {
    const out = [], a = S.items;
    for (let i = 0; i < a.length; i++) {
      const it = a[i];
      if (it.kind === "end" && a[i + 1] && a[i + 1].kind === "seam") continue;  // one stop with its seam
      if (it.kind === "seam") {
        const st = seamStop(it), nx = a[i + 1];
        if (a[i - 1] && a[i - 1].kind !== "end" && nx && rest(nx) - st < 0.2 * S.g.vw) continue;
        out.push(st);
        continue;
      }
      if (!it.under) out.push(rest(it));
      if (it.kind === "words" && it.cols > 1 && it.textW > S.g.vw - 2 * S.g.m)
        for (let c = 1; c < it.cols; c++) out.push(Math.round(it.x + S.g.gapIn + c * (it.colW + it.gap) - S.g.m));
    }
    return out.sort((a, b) => a - b);
  }
  function bounds() {
    const a = S.items[0], z = S.items[S.items.length - 1];
    if (!a) return [0, 0];
    return [rest(a), Math.max(rest(a), rest(z))];
  }
  function clampX(x) { const [lo, hi] = bounds(); return Math.min(hi, Math.max(lo, x)); }

  // ---------------------------------------------------------------- motion: travel
  // The camera (S.x) moves in one of three ways, and the reader never sees a snap:
  //   follow  wheel and trackpad move a target (S.tx); the camera follows it through a critically
  //           damped follower (no overshoot from rest), so a burst of wheel notches becomes one
  //           continuous glide and a stop is soft. FOLLOW is the time to cover 63% of a step;
  //           95% is reached at ~2.2 x FOLLOW.
  //   glide   a timed move to a place (keys, the jump, Back): travelTo(x, {duration, curve}).
  //   coast   touch release: the release velocity decays with friction (time constant FRICTION),
  //           and a hard flick is at rest within COAST s.
  // At rest the translate is a whole px, so the words are crisp. Reduced motion: none of this;
  // every move is a cut (one item per gesture or key, see onWheel / stepBy).
  const FOLLOW = 0.14;            // s, 63% time of the follower (critically damped: W = 2.146 / FOLLOW)
  const W = 2.146 / (FOLLOW * 1000);   // per ms
  const FRICTION = 180;           // ms: touch inertia, v(t) = v0 e^(-t / FRICTION); travel = v0 x FRICTION
  const COAST = 1000;             // ms: a flick is at rest within this
  const REST_V = 0.02;            // px/ms: below this (and within 0.5 px) the camera is at rest
  const VMIN = 0.06;              // px/ms (1 px a frame): the follower and a coast never crawl slower than this
  const PULL_V = 0.15;            // px/ms: a touch release faster than this is a flick (it may be pulled to a stop)
  const FAR = 3;                  // views: a timed move farther than this is a quiet cut, not a glide
  const curveOf = (c) => (typeof c === "function" ? c : Array.isArray(c) ? bezier(c)
    : EASE[c] || bezier((typeof MOTION !== "undefined" && MOTION.ease[c]) || [0.16, 1, 0.3, 1]));
  EASE.travel = bezier((typeof MOTION !== "undefined" && MOTION.ease.travel) || [0.5, 0, 0.12, 1]);
  S.v = 0;                        // px/ms, the camera's velocity (kept across mode changes)

  let raf = 0, lastT = 0;
  function kick() { if (!raf) { lastT = performance.now(); raf = requestAnimationFrame(frame); } }
  function frame(t) {
    raf = 0;
    const dt = Math.max(1, Math.min(64, t - lastT)); lastT = t;
    let more = false;
    const x0 = S.x;
    if (S.glide) {
      const g = S.glide, p = Math.max(0, Math.min(1, (t - g.t0) / g.dur));  // (a frame stamped before a glide began: p 0, never back)
      S.x = g.from + (g.to - g.from) * g.ease(p);
      S.v = g.veil ? 0 : (S.x - x0) / dt;
      if (p >= 1 || (g.coast && Math.abs(g.to - S.x) < 0.5)) {
        S.x = S.tx = Math.round(g.to); S.v = 0; S.glide = null;
        if (g.done) g.done();
      } else more = true;
    } else if (S.x !== S.tx || S.v) {
      // exact step of x'' = W^2 (tx - x) - 2 W x' over dt (stable at any frame time)
      const e0 = S.x - S.tx, c = S.v + W * e0, k = Math.exp(-W * dt);
      let e = (e0 + c * dt) * k;
      S.v = (S.v - W * c * dt) * k;
      // the tail: never slower than VMIN towards the target (no long sub-pixel crawl), then rest
      if (Math.abs(e) < Math.abs(e0) && Math.abs(e0 - e) < VMIN * dt) { e = Math.sign(e0) * Math.max(0, Math.abs(e0) - VMIN * dt); S.v = -Math.sign(e0) * VMIN; }
      S.x = S.tx + e;
      if (Math.abs(e) < 0.5 && Math.abs(S.v) <= VMIN) { S.x = S.tx = Math.round(S.tx); S.v = 0; } else more = true;
    }
    apply();
    update();
    if (more) raf = requestAnimationFrame(frame);
  }
  function apply() { track.style.transform = `translate3d(${-S.x}px,0,0)`; }
  function moveBy(d) {
    if (!S.items.length) return;
    if (S.glide) { S.tx = S.x; dropGlide(); }  // the wheel takes over from a glide, keeping its speed
    if (d) S.dir = Math.sign(d);
    S.tx = Math.round(clampX(S.tx + d));  // a whole-px target: the follower comes to rest on it
    if (RM) { S.x = S.tx = Math.round(S.tx); S.v = 0; apply(); update(); } else kick();
  }
  function dropGlide() {
    const g = S.glide; S.glide = null;
    if (g && g.veil) { g.veil.cancel(); }
    if (g && g.cancel) g.cancel();
  }
  function moveTo(x, { dur = 0.45, ease = EASE.arrive, done, cancel, coast = false } = {}) {
    dropGlide();
    x = Math.round(clampX(x));
    if (x !== S.x) S.dir = Math.sign(x - S.x) || S.dir;
    if (RM || dur <= 0) { S.glide = null; S.x = S.tx = x; S.v = 0; apply(); update(); if (done) done(); return; }
    if (!coast && Math.abs(x - S.x) > FAR * S.g.vw) {
      // Far (Home, End, a Back whose seam is many views away): no long blur of words sliding past.
      // The line goes quiet (quick), the camera is moved while nothing shows, the line comes back.
      const veil = track.animate([{ opacity: 1 }, { opacity: 0, offset: 0.4 }, { opacity: 0, offset: 0.55 }, { opacity: 1 }],
        { duration: 650, easing: "linear" });
      S.glide = { from: S.x, to: x, t0: performance.now(), dur: 650, ease: (p) => (p < 0.47 ? 0 : 1), done, cancel, veil };
    } else S.glide = { from: S.x, to: x, t0: performance.now(), dur: dur * 1000, ease: curveOf(ease), done, cancel, coast };
    S.tx = x; kick();
  }
  // For interaction and the jump: a timed move to a camera x, and a stop where the camera is.
  function travelTo(x, { duration = MOTION.hand, curve = "arrive", done } = {}) {
    return new Promise((res) => moveTo(x, { dur: duration, ease: curve, done: () => { if (done) done(); res(true); }, cancel: () => res(false) }));
  }
  function stop() {
    dropGlide();
    // to a whole px, never back against the way it was going (no backward frame at a stop)
    S.tx = S.x = S.dir >= 0 ? Math.ceil(S.x - 0.001) : Math.floor(S.x + 0.001); S.v = 0; apply();
  }
  // Touch release: v0 (px/ms along the line) decays with friction. Run as a glide whose curve is
  // the exponential decay, normalised to land exactly on the (clamped) destination. A coast with
  // some speed is pulled gently to the nearest resting place ahead, if one is near where it would
  // have stopped (touch only; the wheel is never pulled): the decay's time constant is fitted so the
  // coast still leaves at the finger's speed and lands on that place. It ends at VMIN, never with a
  // long sub-pixel crawl. Measured (ui/a2m/feel.js): see LOG.md, archive round 2 (motion).
  function coast(v0) {
    const vw = S.g.vw;
    const vmax = 1.4 * vw / FRICTION;  // a flick travels at most ~1.4 views
    v0 = Math.max(-vmax, Math.min(vmax, v0));
    let to = Math.round(clampX(S.x + v0 * FRICTION));
    if (Math.abs(v0) > PULL_V) {
      const dir = Math.sign(v0), R = (S.g.stack ? 0.5 : 0.25) * vw;
      let best = null;
      for (const st of stops()) {
        if ((st - S.x) * dir <= 2) continue;  // only ahead of where the finger let go
        if (Math.abs(st - to) <= R && (best === null || Math.abs(st - to) < Math.abs(best - to))) best = st;
      }
      if (best !== null) to = Math.round(clampX(best));
    }
    const D = Math.abs(to - S.x);
    if (D < 1) { S.tx = to; S.v = 0; kick(); return; }
    const vs = Math.max(Math.abs(v0), 0.2);
    const tau = Math.max(90, Math.min(320, D / vs));             // fitted time constant, ms
    const k = Math.max(1, Math.log(vs / VMIN)), T = Math.min(COAST, tau * k);
    const kk = T / tau, n = 1 - Math.exp(-kk);
    if (v0) S.dir = Math.sign(v0);
    dropGlide();
    S.glide = { from: S.x, to, t0: performance.now(), dur: T, ease: (p) => (1 - Math.exp(-kk * p)) / n, coast: true };
    S.tx = to; kick();
  }
  function stepBy(dir) {
    const here = S.glide ? S.glide.to : S.tx;
    const st = stops();
    const next = dir > 0 ? st.find((s) => s > here + 2) : [...st].reverse().find((s) => s < here - 2);
    if (next !== undefined) moveTo(next);
    else if (dir < 0) { S.dir = -1; stream(); }
  }

  // ---------------------------------------------------------------- after every move
  function itemAt(x) {  // last item starting at or before x (binary search)
    const a = S.items; let lo = 0, hi = a.length - 1, r = 0;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (a[mid].x <= x) { r = mid; lo = mid + 1; } else hi = mid - 1; }
    return r;
  }
  function update() {
    if (!S.items.length || !S.g) return;
    mountWindow();
    stream();
    orient();
    settleBridges();
    if (!S.jumping && !S.glide && S.x === S.tx && !S.v && !D.on) askAheadSoon();
    pollEnds();
    if (!S.hinted && Math.abs(S.x - S.arrivedX) > 200) {
      S.hinted = true; hintEl.classList.add("gone"); sessionStorage.setItem("j_hint", "1");
    }
  }
  function mountWindow() {
    const { vw } = S.g, lo = S.x - BEHIND_MOUNT * vw, hi = S.x + AHEAD_MOUNT * vw;
    const keep = new Set();
    for (let i = Math.max(0, itemAt(lo) - 1); i < S.items.length; i++) {
      const it = S.items[i];
      if (it.x > hi) break;
      if (it.x + widthOf(it) < lo) continue;
      keep.add(it);
      if (!it.el) mount(i);
    }
    for (const it of S.mounted || []) if (!keep.has(it)) {
      if (it.el && it.el.contains(document.activeElement)) { keep.add(it); continue; }
      unmount(it);
    }
    S.mounted = keep;
  }
  function mount(i) {
    const it = S.items[i];
    it.el = build(it);
    let next = null;  // keep DOM order = line order (Tab follows the line)
    for (let k = i + 1; k < S.items.length && k < i + 40; k++) if (S.items[k].el) { next = S.items[k].el; break; }
    track.insertBefore(it.el, next);
    motionMount(it);
  }
  function unmount(it) { if (it.el) { it.el.remove(); it.el = null; } }

  // ---------------------------------------------------------------- streaming
  function stream() {
    if (!S.items.length) return;
    const { vw } = S.g;
    const last = S.items[S.items.length - 1];
    if (last.x + widthOf(last) - (S.x + vw) < AHEAD * vw) forward();
    const first = S.items[0];
    if (S.dir < 0 && first.seg.backMore && S.x - first.x < 2 * vw) backward(first.seg);
    trimBehind();
  }
  async function forward() {
    const seg = S.segs[S.segs.length - 1];
    if (!seg || seg.loading || S.jumping) return;
    seg.loading = true;
    let continuing = false;
    try {
      if (!seg.ended) {
        const j = await api(`/api/journey/${seg.cid}?from=${seg.last}&dir=fwd&soft=1&limit=${PAGE}`);
        if (!seg.alive) return;
        if (j.missing) { seg.ended = true; return; }  // hidden meanwhile (admin): the line carries on elsewhere
        seg.chain = { ...seg.chain, ...j.chain, steps: Math.max(seg.chain.steps, j.chain.steps) };
        const nodes = j.path.slice(1);
        if (nodes.length) { append(itemsFor(seg, nodes, true)); seg.last = nodes[nodes.length - 1].id; seg.lastNode = nodes[nodes.length - 1]; }
        if (!j.more) { seg.ended = true; append([{ kind: "end", seg, node: seg.lastNode }]); }
      } else if (!seg.cont) {
        seg.cont = continuing = true;
        const words = seg.lastNode;  // the last words read lead on
        const ew = await api(`/api/journey/elsewhere?cid=${seg.cid}&nid=${words.id}&at=end&seen=${seen.list().slice(-200).join(",")}${seg.word ? `&avoid=${encodeURIComponent(seg.word)}` : ""}`);
        if (!seg.alive) return;
        const j = await api(arrivalUrl(ew));
        if (!seg.alive) return;
        const ns = newSeg(j, ew);
        const list = [{ kind: "seam", seg: ns, node: j.path[0], word: ew.word }, ...itemsFor(ns, j.path, false)];
        markBridge(list, ew.via === "word" ? ew.word : null);
        if (!list[0].word) list[0].line = seamLine(list);
        append(list);
      }
    } catch (e) {
      if (continuing) seg.cont = false;  // a failed continuation may be tried again
      console.warn(e);
    } finally { seg.loading = false; }
    if (seg.alive) setTimeout(update, 0);
  }
  async function backward(seg, limit = PAGE) {
    if (seg.loadingBack || !seg.backMore) return;
    seg.loadingBack = true;
    try {
      const j = await api(`/api/journey/${seg.cid}?from=${seg.first}&dir=back&soft=1&limit=${limit}`);
      if (!seg.alive || j.missing) { seg.backMore = false; return; }
      const i = S.items.findIndex((it) => it.seg === seg && (it.kind === "img" || it.kind === "words"));
      const firstIt = S.items[i];
      if (!j.path.length) {
        // nothing before (a private seed is never shown): the line starts with the first words,
        // written about an image the reader does not see
        if (firstIt && firstIt.kind === "img" && firstIt.node.prompt) insertAt(i, [{ kind: "words", seg, node: firstIt.node }]);
        seg.backMore = false;
        return;
      }
      const list = itemsFor(seg, j.path, false);
      // the old first node now gets the words that made it, between the new nodes and its image
      if (firstIt && firstIt.kind === "img" && firstIt.node.prompt) list.push({ kind: "words", seg, node: firstIt.node });
      insertAt(i, list);
      seg.first = j.path[0].id;
      seg.backMore = j.more;
    } catch (e) { console.warn(e); } finally { seg.loadingBack = false; }
  }
  // Far behind, the line lets go of its oldest items (they are fetched again on the way back).
  function trimBehind() {
    const lo = S.x - BEHIND_MOUNT * S.g.vw;
    let n = 0;
    while (n < S.items.length && S.items[n].x + widthOf(S.items[n]) < lo) n++;
    if (n <= KEEP_BEHIND) return;
    let cut = n - KEEP_BEHIND + 40;
    while (cut < n && S.items[cut].kind !== "img") cut++;  // a run starts with an image
    if (cut >= n) return;
    const gone = S.items.splice(0, cut);
    gone.forEach(unmount);
    const first = S.items[0], seg = first.seg;
    for (const it of gone) if (it.seg !== seg) it.seg.alive = false;
    S.segs = S.segs.filter((s) => s.alive);
    seg.first = first.node.id;
    seg.backMore = first.node.depth > 0;
  }

  // ---------------------------------------------------------------- live arrivals
  // Someone may describe a chain's last image while you travel towards it. While a chain's end is
  // near (its end panel mounted), the end is asked again at most every POLL ms, with the chain's rev
  // (the index's mtime of its file): the server answers {same} while nothing changed. New steps go in
  // before the end panel (which is rebuilt: the lease line may come or go); the line after it moves
  // on, or, if you are already past the end, the line before it moves back, so nothing you are
  // looking at shifts under you.
  const POLL = 10000;
  let pollTimer = 0;
  function pollEnds() {
    const now = Date.now();
    let due = Infinity;
    for (const it of S.mounted || []) {
      if (it.kind !== "end") continue;
      // only an end within a view of what you see (not one mounted far ahead): polls stay few
      if (it.x > S.x + 2 * S.g.vw || it.x + widthOf(it) < S.x - S.g.vw) continue;
      const seg = it.seg;
      if (seg.polling || !seg.alive) continue;
      const wait = (seg.polledAt || 0) + POLL - now;
      if (wait > 0 || document.hidden) { due = Math.min(due, Math.max(wait, 1000)); continue; }
      seg.polling = true; seg.polledAt = now;
      livePoll(seg, it).catch((e) => console.warn(e))
        .finally(() => { seg.polling = false; seg.polledAt = Date.now(); pollEnds(); });
    }
    // at rest nothing else calls update(): come back when the next end is due (only while one is near)
    if (due < Infinity && !pollTimer) pollTimer = setTimeout(() => { pollTimer = 0; pollEnds(); }, due + 20);
  }
  async function livePoll(seg, endIt) {
    const j = await api(`/api/journey/${seg.cid}?from=${endIt.node.id}&dir=fwd&soft=1&limit=400&rev=${seg.chain.rev ?? ""}`);
    if (!seg.alive || !S.items.includes(endIt) || !j || j.missing) return;
    if (j.same) {
      if (!!j.being_described !== !!endIt.node.being_described) growEnd(endIt, [], { ...endIt.node, being_described: j.being_described });
      return;
    }
    seg.chain = { ...seg.chain, ...j.chain, steps: Math.max(seg.chain.steps, j.chain.steps) };
    const nodes = j.path.slice(1), lastNode = j.path[j.path.length - 1];
    if (!nodes.length && !!lastNode.being_described === !!endIt.node.being_described) return;
    if (nodes.length) { seg.last = lastNode.id; seg.lastNode = lastNode; }
    growEnd(endIt, nodes.length ? itemsFor(seg, nodes, true) : [], lastNode);
  }
  function growEnd(endIt, list, lastNode) {
    const i = S.items.indexOf(endIt);
    if (i < 0) return;
    const fresh = [...list, { kind: "end", seg: endIt.seg, node: lastNode }];
    const prev = S.items[i - 1], next = S.items[i + 1];
    pair(fresh, prev);
    measure(fresh);
    const lineX = place(fresh, prev ? endOf(prev) : endIt.x);
    const nextX = next ? next.x : endOf(endIt);
    const delta = lineX - nextX;
    unmount(endIt);
    S.items.splice(i, 1, ...fresh);
    // what moves while in view does not snap to its new place: it glides there on the travel curve
    // (FLIP: the same time as the camera's move below), so a live arrival is never a jump
    const lo = S.x - 0.1 * S.g.vw, hi = S.x + 1.1 * S.g.vw, glideMs = travelSecs(delta) * 1000;
    const shiftEl = (it, d) => {
      const seen = it.el && !RM && it.x < hi && it.x + widthOf(it) > lo;
      it.x += d; if (!it.el) return;
      it.el.style.left = `${it.x}px`;
      if (seen && d) it.el.animate([{ transform: `translateX(${-d}px)` }, { transform: "none" }], { duration: glideMs, easing: TRAVEL_CSS });
    };
    // at (or before) the end you see the new step come in where the end was; past the seam's middle
    // (reading the next chain) nothing in view moves and the new step waits behind you
    const readAt = Math.max(S.x, S.glide ? S.glide.to : S.tx) + 0.4 * S.g.vw;
    const pastEnd = next && next.kind === "seam" && readAt >= next.x + S.g.seamW / 2;
    const endSeen = endIt.x < S.x + S.g.vw && endIt.x + widthOf(endIt) > S.x;  // the end was in view
    const atLast = readingItem() === prev;  // reading the image the new words are about (phone: its panel)
    if (!pastEnd) {
      for (let k = i + fresh.length; k < S.items.length; k++) shiftEl(S.items[k], delta);  // ahead of you: the rest moves on
    } else {
      for (let k = 0; k < i + fresh.length; k++) shiftEl(S.items[k], -delta);  // behind you: the line before moves back
    }
    if (S.mounted) S.mounted.delete(endIt);
    update();
    for (const it of fresh) if (it.el && !RM) fade(it.el, 0, 1, secs("settle", 0.4) * 1000);
    // You were resting at the end and someone's words came in: the camera goes on to them, a defined
    // resting place (the first new words), instead of staying between places. Never while you
    // travel, or within 2 s of your last input: the line is yours then.
    const words = list.find((it) => it.kind === "words");
    const yours = drag || S.jumping || performance.now() - (S.inputAt || 0) < LIVE_QUIET ||
      (!D.on && (S.glide || S.x !== S.tx || S.v));
    if (!pastEnd && (endSeen || atLast) && words) announce(`New words in ${endIt.seg.chain.title}, step ${words.node.depth}.`);
    if (!pastEnd && endSeen && words && !yours) {
      const to = rest(words);
      if (D.on) driftTo(to, words);
      else if (Math.abs(to - S.x) >= 1) travelTo(to, { duration: travelSecs(to - S.x), curve: "travel" });
    } else if (D.on && S.glide && S.glide.drift) driftLeg();  // the stop the drift was heading for has moved
  }
  const LIVE_QUIET = 2000;  // ms after the last input in which a live arrival never moves the camera

  // ---------------------------------------------------------------- exhibition drift
  // On a big screen nobody touches, the line travels by itself, slowly, and stops to be read
  // (ui/LOG.md, archive round 2 motion, "Exhibition drift"). On: ?drift=1 (3 s after arrival), or
  // after DRIFT_IDLE without input on a screen >= DRIFT_MINW px wide; never with reduced motion.
  // A drift leg: from rest (or the speed it has) up to cruise over RAMP, cruise at vw/38 px/s
  // (40-60), settle into the next words' resting place over SETTLE; hold there for a reading time;
  // on. Each further column of a long description is its own stop; the end of a chain + its seam
  // is a stop; images and other seams pass at drift speed. The end of a chain carries on into the
  // next chain by the stream (the only "jump" drift ever makes); it never clicks for the visitor.
  // Any input stops it in the same frame, its speed handed to the follower (no jolt). The URL is
  // replaced at most every 5 s while drifting, never pushed. Live ends are polled as usual (<= 1/10 s).
  const DRIFT_IDLE = 90000, DRIFT_MINW = 1600, RAMP = 1500, SETTLE = 1200;
  const D = { on: false, timer: 0, idle: 0, param: /[?&]drift=1(&|$)/.test(location.search), started: false, legs: 0 };
  const driftAllowed = () => !RM && (D.param || innerWidth >= DRIFT_MINW);
  function armIdle() {
    clearTimeout(D.idle); D.idle = 0;
    if (!driftAllowed() || D.on) return;
    D.idle = setTimeout(startDrift, D.param && !D.started ? 3000 : DRIFT_IDLE);
  }
  function touched() {
    S.inputAt = performance.now();
    stopDrift();
    armIdle();
  }
  function startDrift() {
    D.idle = 0;
    if (D.on || !driftAllowed()) return;
    if (document.hidden || S.jumping || drag || !S.items.length) { armIdle(); return; }
    D.on = D.started = true;
    journeyEl.classList.add("drifting");
    driftLeg();
  }
  function stopDrift() {
    if (!D.on) return;
    D.on = false;
    clearTimeout(D.timer); D.timer = 0;
    journeyEl.classList.remove("drifting");
    if (S.glide && S.glide.drift) {
      // hand the speed on: a short glide that leaves at the drift's own speed and slows evenly to
      // rest on a whole px (x = d (2p - p^2), so v(0) = 2d / T = v). The follower would floor a
      // drift-slow camera to VMIN (1 px a frame), a step up; this never speeds up. An input that
      // moves the line (wheel, keys, a drag) takes over from this glide at once, keeping its speed.
      const v = Math.max(0, S.v); S.glide = null;
      const to = Math.round(clampX(S.x + v * 160)), L = to - S.x;
      if (L >= 0.5 && v > 0.004) {
        S.glide = { from: S.x, to, t0: lastT, dur: Math.min(900, (2 * L) / v), ease: (p) => 2 * p - p * p };  // from the last frame: no dip
        S.tx = to; kick();
      } else { S.tx = S.x = Math.ceil(S.x - 0.001); S.v = 0; apply(); }
    }
  }
  // Drift stops ahead: [camera x, hold ms] for words (and their further columns) and chain ends.
  function driftStops() {
    const out = [], a = S.items, { vw, m, gapIn } = S.g;
    for (let i = 0; i < a.length; i++) {
      const it = a[i];
      if (it.kind === "words") {
        const n = (it.node.prompt || "").trim().split(/\s+/).length, cols = Math.max(1, it.cols || 1);
        const wide = cols > 1 && it.textW > vw - 2 * m;
        const per = wide ? Math.ceil(n / cols) : n;
        const hold = Math.min(12000, 6000 + 60 * Math.max(0, per - 60));
        out.push([rest(it), hold, it]);
        if (wide) for (let c = 1; c < cols; c++) out.push([Math.round(it.x + gapIn + c * (it.colW + it.gap) - m), hold, it]);
      } else if (it.kind === "seam" && a[i - 1] && a[i - 1].kind === "end") out.push([rest(it), 5000, it]);
    }
    return out;
  }
  function driftLeg() {
    clearTimeout(D.timer); D.timer = 0;
    if (!D.on) return;
    const st = driftStops().filter(([x]) => x > S.x + 2).sort((p, q) => p[0] - q[0])[0];
    if (!st) {  // no words ahead in what is laid out: the next resting place of any kind, else wait for the line
      const any = stops().find((x) => x > S.x + 2);
      if (any !== undefined && any - S.x > 0.5 * S.g.vw) { driftTo(any, null, 3000); return; }
      D.timer = setTimeout(driftLeg, 500); stream(); return;
    }
    driftTo(st[0], st[2], st[1]);
  }
  // One leg to camera x `to` (forward), then a hold. Velocity profile: v0 -> V (smoothstep, RAMP),
  // V, V -> VF (smoothstep, SETTLE), stop; position = its integral, so the speed is continuous
  // throughout. VF: the slowest the drift ever moves (~0.33 px a frame), so the ramps never crawl
  // in sub-pixel steps (they read as shimmer on the words): from a hold it sets off at VF, and it
  // comes into the next hold at VF and stops there on a whole px.
  const VF = 0.0195;  // px/ms
  function driftTo(to, it, hold) {
    clearTimeout(D.timer); D.timer = 0;
    to = Math.round(clampX(to));
    const D0 = to - S.x;
    if (hold === undefined) hold = it && it.kind === "words" ? 6000 : 5000;
    const done = () => { if (D.on) D.timer = setTimeout(driftLeg, hold); };
    if (D0 <= 1) {  // here already (or behind: a live arrival): a short soft move, then the hold
      if (Math.abs(D0) >= 1) { moveTo(to, { dur: travelSecs(D0), ease: EASE.travel, done }); if (S.glide) S.glide.drift = true; }
      else done();
      return;
    }
    const Vc = Math.min(60, Math.max(40, S.g.vw / 38)) / 1000;  // px/ms
    const v0 = Math.max(VF, Math.min(Vc, S.v || 0));
    const need = (k) => { const V = Math.max(VF, Vc * k); return (RAMP * k * (v0 + V)) / 2 + (SETTLE * k * (V + VF)) / 2; };
    let k = 1;
    if (need(1) > D0) {  // a short leg: never reaches cruise; the profile scaled down to fit
      let lo = 0, hi = 1;
      for (let i = 0; i < 30; i++) { const m = (lo + hi) / 2; if (need(m) > D0) hi = m; else lo = m; }
      k = lo;
    }
    const V = Math.max(VF, Vc * k), Tr = RAMP * k, Td = SETTLE * k;
    const dr = (Tr * (v0 + V)) / 2, dd = (Td * (V + VF)) / 2, Tc = Math.max(0, (D0 - dr - dd) / V), T = Tr + Tc + Td;
    const I = (u) => u * u * u - u * u * u * u / 2;                 // integral of smoothstep, 0..1/2
    const at = (t) => {
      if (t <= Tr) { const u = t / Tr; return v0 * t + (V - v0) * Tr * I(u); }
      if (t <= Tr + Tc) return dr + V * (t - Tr);
      const u = Math.min(1, (t - Tr - Tc) / Td);
      return dr + V * Tc + V * Td * u - (V - VF) * Td * I(u);
    };
    const end = at(T) || 1;
    dropGlide();
    S.dir = 1;
    // t0 one frame back: the first frame of a leg already moves (by ~VF a frame), never 0 or a sliver
    S.glide = { from: S.x, to, t0: performance.now() - 17, dur: T, ease: (p) => at(Math.max(0, p) * T) / end, done, drift: true };
    S.tx = to; D.legs++; kick();
  }

  // ---------------------------------------------------------------- screen readers
  // #announce (aria-live polite) says where you are when the chain changes and when a chain's end
  // comes up; #where is its visible form. Wording (interface voice, no numbers but the step):
  //   a jump      "Elsewhere: 1999 · III, step 12 of 40, through the word stairs."
  //               "Another path of 1999 · III, from step 4."            (a fork)
  //   a seam      "Past the end of 1999 · II. Now 1999 · III, step 3 of 40, through the word stairs."
  //   an end      "This is where 1999 · III is now. Someone may be describing this image now."
  //   live words  "New words in 1999 · III, step 41."
  const said = [];
  function announce(text) {
    if (!announceEl || !text) return;
    said.push(text);  // what comes up in one moment (a seam and an end) is said as one message
    if (said.t) return;
    said.t = setTimeout(() => {
      const t = said.splice(0).join(" "); said.t = 0;
      if (announceEl.textContent === t) announceEl.textContent = "";  // the same news again is still news
      announceEl.textContent = t;
    }, 0);
  }
  function seamWords(seg, placeText) {
    const seam = S.items.find((it) => it.kind === "seam" && it.seg === seg);
    const c = seg.chain;
    if (seam && seam.fork) {
      const at = seam.node && seam.node.depth > 1 ? `step ${seam.node.depth - 1}` : "the seed";
      return { seam, text: `Another path of ${c.title}, from ${at}.` };
    }
    const through = seam && seam.word ? `, through the word ${seam.word}` : "";
    return { seam, text: `${c.title}, ${placeText}${through}.` };
  }

  // The first page where elsewhere() leads. A word's arrival is the image described with it, then
  // those words; when they lie off the walked path the server names the child (branch) to go through,
  // so the word the seam promised is always in the line ahead (host a2 #1).
  const arrivalUrl = (ew) => `/api/journey/${ew.chain}?from=${ew.node}&dir=fwd&limit=${PAGE}${ew.branch ? `&via=${ew.branch}` : ""}`;

  function newSeg(j, ew = {}) {
    const seg = { cid: j.chain.id, chain: j.chain, first: j.path[0].id, last: j.path[j.path.length - 1].id,
      lastNode: j.path[j.path.length - 1], backMore: false, ended: false, cont: false, alive: true, loading: false,
      polledAt: Date.now(), word: ew.via === "word" ? ew.word : "" };  // word: the one that brought you here
    if (!j.more) seg.ended = true;
    S.segs.push(seg);
    seen.add(seg.cid);
    if (ew.via === "fork" && ew.fork) S.forks.add(ew.fork);
    if (seg.ended) setTimeout(() => endIfDone(seg), 0);
    return seg;
  }
  // A segment whose path is already complete gets its end panel at once (callers do this right after
  // laying its first items out, so a resting place computed next already knows the end is there).
  function endIfDone(seg) {
    if (seg.ended && seg.alive && !S.items.some((it) => it.seg === seg && it.kind === "end")) append([{ kind: "end", seg, node: seg.lastNode }]);
  }

  // ---------------------------------------------------------------- where you are
  function readingItem() {
    if (!S.items.length) return null;
    const it = S.items[itemAt(S.x + 0.4 * S.g.vw)];
    return it.under || it;  // a panel (phone portrait) is read as its image
  }
  function orient() {
    let it = readingItem();
    if (!it) return;
    // a seam belongs to the chain ahead, but the line changes when the reading point crosses its middle
    if (it.kind === "seam" && S.x + 0.4 * S.g.vw < it.x + S.g.seamW / 2) { const i = S.items.indexOf(it); if (i > 0) it = S.items[i - 1].under || S.items[i - 1]; }
    const seg = it.seg, c = seg.chain, n = it.node;
    const parts = [c.title];
    if (n.depth === 0) parts.push("seed");
    else parts.push(`step ${n.depth} of ${Math.max(c.steps, n.depth)}${n.paths > 1 ? `, one of ${n.paths} paths` : ""}`);
    parts.push(fmtDate(n.created_at || c.created_at));
    const s = parts.join("|");
    if (s !== S.where) {
      S.where = s;
      whereEl.replaceChildren(...parts.map((p) => el("span", {}, p)));
    }
    if (seg !== S.whereSeg) {
      const before = S.whereSeg;
      if (before) {
        const { seam, text } = seamWords(seg, parts[1]);
        const pv = seam && S.items[S.items.indexOf(seam) - 1];
        if (S.jumpAnnounce) announce(/^Another path/.test(text) ? text : `Elsewhere: ${text}`);
        else if (S.items.indexOf(it) > S.items.findIndex((x) => x.seg === before))
          announce(`${pv && pv.kind === "end" && pv.seg === before ? `Past the end of ${before.chain.title}. ` : ""}${/^Another path/.test(text) ? text : `Now ${text}`}`);
        else announce(`Back in ${c.title}, ${parts[1]}.`);
      }
      S.jumpAnnounce = false;
      S.whereSeg = seg;
    }
    // a chain's end, once, when its sentence is in view and you are reading that chain
    for (const e of S.mounted || []) {
      if (e.kind !== "end" || e.said || e.seg !== seg || S.jumping) continue;
      if (e.x + S.g.gapIn < S.x + S.g.vw - S.g.m && e.x + widthOf(e) > S.x) {
        e.said = true;
        const lines = [`This is where ${e.seg.chain.title} is now.`];
        if (e.node.being_described) lines.push("Someone may be describing this image now.");
        if (e.seg.chain.status === "closed") lines.push("This chain was closed here.");
        announce(lines.join(" "));
      }
    }
    const place = placePath(seg.cid, n.id);
    if (place !== S.place && !S.holdPlace) { S.place = place; scheduleUrl(); }  // held during a jump: its place is pushed
  }
  function scheduleUrl() {
    if (S.urlTimer) return;
    const wait = Math.max(0, (D.on ? URL_EVERY_DRIFT : URL_EVERY) - (Date.now() - S.urlAt));
    S.urlTimer = setTimeout(() => {
      S.urlTimer = 0; S.urlAt = Date.now();
      if (location.pathname !== S.place) history.replaceState({ j: S.hist }, "", S.place);
    }, wait);
  }

  // ---------------------------------------------------------------- motion: arriving and the jump
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const CROSS = "cubic-bezier(0.45, 0, 0.55, 1)";  // --e-cross
  const TRAVEL_CSS = `cubic-bezier(${(typeof MOTION !== "undefined" && MOTION.ease.travel) || [0.5, 0, 0.12, 1]})`;  // --e-travel
  const secs = (k, d) => (typeof MOTION !== "undefined" ? MOTION[k] : d);
  const imgOf = (it) => (it && it.kind === "img" && it.el ? it.el.querySelector("img") : null);
  // a plain opacity fade with the Web Animations API (kept off Motion so nothing can be left hidden)
  function fade(e, from, to, ms, delay = 0) {
    if (!e) return Promise.resolve();
    e.style.opacity = String(from);
    const a = e.animate([{ opacity: from }, { opacity: to }], { duration: ms, delay, easing: CROSS, fill: "backwards" });
    const done = () => { e.style.opacity = to >= 1 ? "" : String(to); };
    return a.finished.then(done, done);
  }

  // The bridge word, where it stands in the words you arrive at, lands once with a single quiet
  // settle (0.6 -> 1 over settle) AFTER the camera has come to rest with it in view, and after its
  // words have finished their own fade: the link the seam promised is kept in front of you, not
  // somewhere you passed (host a2 #1). Until then it is held at 0.6 (also while it travels by in
  // view). Never again for that item; none with reduced motion.
  const BRIDGE_HOLD = 0.6, BRIDGE_AFTER = 120;  // ms after the rest (or the words' fade) it begins
  function settleBridges() {
    if (RM || S.freshJump) return;  // a jump being laid out: its fades are set before this runs
    const still = !S.glide && S.x === S.tx && !S.v && !drag;
    let vr = null;
    for (const it of S.mounted || []) {
      if (it.kind !== "words" || !it.bridge || it.bridgeSettled || !it.el) continue;
      if (it.x >= S.x + S.g.vw || it.x + widthOf(it) <= S.x) continue;
      const em = it.el.querySelector(".j-bridge");
      if (!em) { it.bridgeSettled = true; continue; }
      if (!em.getAnimations().length) em.style.opacity = String(BRIDGE_HOLD);
      if (!still) continue;
      vr = vr || view.getBoundingClientRect();
      const r = em.getBoundingClientRect();
      if (r.left < vr.left || r.right > vr.right) continue;  // not whole in view: wait for a rest where it is
      it.bridgeSettled = true;
      let delay = 0;  // after the words' own fade (a jump's arrival), if it is still running
      for (const a of it.el.getAnimations()) {
        if (a.playState !== "running") continue;
        const tm = a.effect.getComputedTiming();
        delay = Math.max(delay, (tm.endTime || 0) - (a.currentTime || 0));
      }
      em.style.opacity = "";
      em.animate([{ opacity: BRIDGE_HOLD }, { opacity: 1 }], { duration: secs("settle", 0.4) * 1000, delay: delay + BRIDGE_AFTER, easing: CROSS, fill: "backwards" });
    }
  }

  // An image mounted while travelling may not have loaded yet: its box is already sized from w/h
  // (no layout shift); the picture comes up in it (settle, cross) if it is on screen when it arrives.
  function motionMount(it) {
    const img = imgOf(it);
    if (!img || RM || img.complete) return;
    img.style.opacity = "0";
    const show = () => {
      if (img.dataset.arrive) return;  // the arrival / jump shows this one (arriveImage)
      const on = it.x - S.x < S.g.vw && it.x + it.w - S.x > 0;
      if (on) fade(img, 0, 1, secs("settle", 0.4) * 1000); else img.style.opacity = "";
    };
    img.addEventListener("load", show, { once: true });
    img.addEventListener("error", () => { img.style.opacity = ""; }, { once: true });
  }

  // Arrival: the first image is put in front of you (arriveImage: decoded, then up with a ~3 px
  // settle); the words to its right settle in after it.
  function motionArrive(first) {
    const img = imgOf(first);
    if (!img || RM) return;
    img.dataset.arrive = "1";
    const rest = [...(S.mounted || [])].filter((x) => x !== first && x.el).map((x) => x.el);
    rest.forEach((e) => { e.style.opacity = "0"; });
    arriveImage(img).then(() => {
      rest.forEach((e) => fade(e, 0, 1, secs("settle", 0.4) * 1000, 350));
    });
  }

  // The jump (plan 2.4), measured per frame by ui/a3m/jump.js (host budget: an answer in the first
  // frame, the camera off within 150 ms, at rest within 1.35 s, never faster than 3.5 px/ms):
  //     0 ms   the road ahead of the click leaves (ease-out, visible in the first frame, 160 ms)
  //   ~40 ms   the camera sets off (gather), bringing the seam's word in from the right
  //   80-260   the seam's word and title come up where the old words were (no two texts at once)
  //  ~280-610  cross: the word passes at reading speed (<= 1 px/ms) for 300-330 ms: "you are crossing"
  //  ~610-1260 arrive: up to at most VPEAK, then the long soft landing; the arriving picture comes up
  //            (arriveImage) and the words around it settle in, ending with the camera (~1.25-1.31 s)
  //  rest+150  the bridge word, where it stands in the arriving words, settles (settleBridges)
  // No overshoot, no backward frame, a whole px at rest. The orientation line
  // changes when the reading point crosses the seam's middle (orient), and the pushed place is
  // held until then. Any input during the jump takes over at once and shows everything.
  // Reduced motion: a cut to the arrival with the seam behind it, the new line in a --m-rm fade.
  // At the click: the camera stops and the items ahead of the clicked image start to leave at once,
  // so the click is answered before the next chain has been chosen. undo() if the jump fails.
  // The leave is an answer, so it shows in the very next frame: an ease-out (most of the fade in the
  // first 60 ms), gone by ~80 ms in look, removed at LEAVE_MS. The seam's word comes up after it.
  const LEAVE_MS = 160, LEAVE_EASE = "cubic-bezier(0.16, 1, 0.3, 1)";  // --e-arrive: an answer, not a farewell
  function motionDepart(it) {
    const t0 = performance.now();
    if (RM) return { t0, undo() {} };
    stop();
    const i = S.items.indexOf(it), els = [];
    for (let k = i + 1; i >= 0 && k < S.items.length; k++) if (S.items[k].el) els.push(S.items[k].el);
    els.forEach((e) => leaveFade(e));
    return { t0, undo() { els.forEach((e) => { e.getAnimations().forEach((a) => a.cancel()); e.style.opacity = ""; }); } };
  }
  function leaveFade(e) {
    e.style.opacity = "0";
    // begun one frame in: the first frame painted after the click already shows the answer
    e.animate([{ opacity: 1 }, { opacity: 0 }], { duration: LEAVE_MS, delay: -16, easing: LEAVE_EASE, fill: "backwards" });
  }

  // The jump's camera path (all in ms and track px), one monotone move in three parts, each made of
  // smoothstep velocity segments (so the speed is continuous everywhere, and never negative):
  //   gather  from rest up to reading speed, bringing the seam's word to ~0.8 vw (0 -> vr; a long
  //           way to the word goes up to Vg <= VPEAK first, then down to vr)
  //   cross   the word passes at reading speed vr (<= 1 px/ms, pursuit-readable) for Tb:
  //           the felt "you are crossing"; the orientation line changes as its middle passes 0.4 vw
  //   arrive  vr up to V (AR_UP), a cruise at V if the way is long, V down to rest (AR_DOWN: the long
  //           soft landing). V <= VPEAK at every size, so a long jump is a passage, not a fling
  //           (host a2 #2: the arrive was 5.6-7.7 px/ms).
  // Click to rest within JUMP_BUDGET + the depart; a jump too long for that at VPEAK gives up time,
  // never speed: some of its crossing (the word stays readable >= 300 ms), landing and gather; only a
  // very long one (an image clicked while most of it is still off to the right, at 2560 px) takes longer.
  // Measured per frame (ui/a3m/jump.js, speed curves ui/a3m/curves.py): LOG.md, archive round 3 (motion).
  const CROSS_MS = 330, CROSS_MIN = 270;
  const VPEAK = 3.35;           // px/ms: the jump's top speed (host: <= 3.5 measured per frame)
  const JUMP_BUDGET = 1270;     // ms of camera path: click to rest <= ~1.35 s with the depart and the last frame
  const AR_UP = 170, AR_DOWN = 470, AR_DOWN_MIN = 340, AR_UP_MIN = 130, GATHER_MIN = 200;
  const Ism = (u) => u * u * u - u * u * u * u / 2;           // integral of smoothstep over 0..u
  // the travel curve's top speed in units of D / T (for short jumps and other timed moves)
  const TRAVEL_PEAK = (() => { let m = 0; for (let i = 0; i < 400; i++) m = Math.max(m, (EASE.travel((i + 1) / 400) - EASE.travel(i / 400)) * 400); return m; })();
  // a timed move on the travel curve whose top speed stays within VPEAK
  const travelSecs = (D, min = 0.9) => Math.max(min, (Math.abs(D) * TRAVEL_PEAK) / VPEAK / 1000);
  // velocity segments [T, v0, v1] (smoothstep from v0 to v1 over T ms) -> distance, position at t
  const segLen = (sg) => sg.reduce((d, [T, a, b]) => d + (T * (a + b)) / 2, 0);
  function segAt(sg, t) {
    let x = 0;
    for (const [T, a, b] of sg) {
      if (t >= T) { x += (T * (a + b)) / 2; t -= T; continue; }
      return x + a * t + (b - a) * T * Ism(t / T);
    }
    return x;
  }
  function jumpPath(x0, x1, wordX) {
    const vw = S.g.vw, D = x1 - x0;
    const vr = Math.min(0.8, Math.max(0.35, vw / 2000));      // reading speed, px/ms (0.64 at 1280)
    // where the word should enter the cross: its centre at ~0.8 vw (just inside the right of the view)
    const dA0 = Math.max(0, wordX - 0.8 * vw - x0);
    let Ta = Math.max(240, Math.min(400, dA0 / 1.6)), Tb = CROSS_MS, Tr = AR_UP, Td = AR_DOWN;
    if (Math.max(dA0, 0.5 * vr * Ta) + vr * CROSS_MS > 0.75 * D) return null;  // a short jump: the plain travel curve
    let sg = null, gl = 0;
    const gather = () => {
      const dA = Math.max(dA0, 0.5 * vr * Ta);
      if (dA <= 0.5 * vr * Ta + 0.5) return [[Ta, 0, vr]];
      // up to Vg and down to vr, half the time each: dA = Ta (1.5 Vg + 0.5 vr) / 2
      let Vg = ((2 * dA) / Ta - 0.5 * vr) / 1.5;
      if (Vg <= VPEAK) return [[Ta / 2, 0, Vg], [Ta / 2, Vg, vr]];
      // a long way to the word: up to VPEAK, cruise, down to vr
      Vg = VPEAK; const Tu = 150, Tn = 150, dr = (Tu * Vg) / 2 + (Tn * (Vg + vr)) / 2;
      Ta = Tu + Tn + Math.max(0, (dA - dr) / Vg);
      return [[Tu, 0, Vg], [Ta - Tu - Tn, Vg, Vg], [Tn, Vg, vr]];
    };
    const plan = () => {
      const g = gather(), dC = D - segLen(g) - vr * Tb;
      gl = g.length;
      let V = (dC - (Tr * vr) / 2) / ((Tr + Td) / 2), Tk = 0, tr = Tr, td = Td;
      if (V < vr) { const k = dC / (vr * (Tr + Td / 2)); tr *= k; td *= k; V = vr; }  // a short arrive: less time
      else if (V > VPEAK) { V = VPEAK; Tk = (dC - (tr * (vr + V)) / 2 - (td * V) / 2) / V; }  // a long one: cruise
      sg = [...g, [Tb, vr, vr], [tr, vr, V], ...(Tk > 0 ? [[Tk, V, V]] : []), [td, V, 0]];
      return sg.reduce((t, x) => t + x[0], 0);
    };
    // over the budget: give up time in this order (each step re-planned at once)
    const steps = [
      () => Tb > 300 && (Tb = Math.max(300, Tb - 15)),
      () => Td > 380 && ((Td = Math.max(380, Td - 30)), (Tr = Math.max(140, Tr - 10))),
      () => Ta > GATHER_MIN && dA0 < 0.6 * VPEAK * Ta && (Ta = Math.max(GATHER_MIN, Ta - 20)),
      () => Tb > CROSS_MIN && (Tb = Math.max(CROSS_MIN, Tb - 15)),
      () => Td > AR_DOWN_MIN && ((Td = Math.max(AR_DOWN_MIN, Td - 20)), (Tr = Math.max(AR_UP_MIN, Tr - 5))),
    ];
    let T = plan();
    for (let i = 0; i < 60 && T > JUMP_BUDGET; i++) { if (!steps.find((f) => f())) break; T = plan(); }
    const end = segLen(sg) || 1, path = sg;
    const peak = Math.max(...sg.map((x) => Math.max(x[1], x[2])));
    S.jumpPlan = { D: Math.round(D), dA: Math.round(dA0), T: Math.round(T), vr, peak: +peak.toFixed(2), segs: sg.map((x) => [Math.round(x[0]), +x[1].toFixed(2), +x[2].toFixed(2)]) };
    return { T, Ta: sg.slice(0, gl).reduce((t, x) => t + x[0], 0), Tb, ease: (p) => segAt(path, Math.max(0, p) * T) / end };
  }

  async function motionJump(ctx) {
    const { leaving = [], items = [], seam, arrival, to, departedAt = performance.now() } = ctx;
    const fresh = items.filter((x) => x.el);
    const tok = S.jumpTok = {};
    S.holdPlace = true;
    let over = false;
    const finish = (cancelled) => {
      if (over) return; over = true;
      leaving.forEach((e) => e.remove());
      if (cancelled) for (const x of items) if (x.el) { x.el.getAnimations().forEach((a) => a.cancel()); x.el.style.opacity = ""; const i = imgOf(x); if (i) { i.getAnimations().forEach((a) => a.cancel()); i.style.opacity = ""; } }
      S.holdPlace = false; S.place = ""; orient();
    };
    if (RM) {
      // wait (briefly) for the arriving picture, so the cut lands on it and not on an empty box
      const li = imgOf(arrival.kind === "img" ? arrival : items[items.indexOf(arrival) + 1]);
      if (li && li.decode) await Promise.race([li.decode().catch(() => {}), sleep(400)]);
      leaving.forEach((e) => e.remove());
      // the cut keeps the seam in view at the left (an edge of the clicked image, the word and title,
      // then the arrival) when the arriving picture is still whole there; else it lands on the arrival
      let x = to;
      const st = seamStop(seam), li2 = arrival.kind === "img" ? arrival : items[items.indexOf(arrival) + 1];
      if (st < to && li2 && !S.g.stack && li2.x + li2.w <= st + S.g.vw - S.g.m) x = st;
      moveTo(x, { dur: 0 });
      fresh.forEach((it) => fade(it.el, 0, 1, 150));  // --m-rm
      finish(false);
      return;
    }
    fresh.forEach((x) => { x.el.style.opacity = "0"; });
    // 1. the road ahead of the click leaves (begun at the click: motionDepart); it no longer holds the
    // camera back: the camera sets off as soon as the next place is known (asked ahead: ~1 frame).
    // Leaving elements take no clicks or focus while they fade, and go when their fade is over.
    leaving.forEach((e) => { e.inert = true; e.style.pointerEvents = "none"; if (!e.getAnimations().length && e.style.opacity !== "0") leaveFade(e); });
    setTimeout(() => leaving.forEach((e) => e.remove()), Math.max(0, LEAVE_MS - (performance.now() - departedAt)) + 30);
    if (tok !== S.jumpTok) { finish(true); return; }
    // 2. the path: gather, cross (the seam's word at reading speed), arrive (jumpPath)
    // what is read in the crossing: the bridge word, the fork's line, the opening of the words ahead,
    // and if there is none of these (a seed with nothing written yet), the arriving chain's title
    const wordEl = seam.el && (seam.el.querySelector(".j-seam-word, .j-seam-fork, .j-seam-line") || seam.el.querySelector(".j-seam-title"));
    let wordX = seam.x + S.g.seamW / 2;
    if (wordEl) { const r = wordEl.getBoundingClientRect(); wordX = S.x + (r.left + r.right) / 2 - view.getBoundingClientRect().left; }
    const path = jumpPath(S.x, Math.round(clampX(to)), wordX);
    const D = Math.round(clampX(to)) - S.x;
    const T = path ? path.T : travelSecs(D) * 1000, since = performance.now() - departedAt;
    if (!path) S.jumpPlan = { D: Math.round(D), short: true, T: Math.round(T) };
    const crossAt = path ? path.Ta + path.Tb : 450;  // the arrive part begins
    // the seam's word comes up where the old words were, once they have gone (no two texts at once),
    // full before the cross begins
    if (seam.el) fade(seam.el, 0, 1, 180, Math.max(0, 80 - since));
    const lead = arrival.kind === "img" ? arrival : items[items.indexOf(arrival) + 1];
    const img = imgOf(lead);
    if (img) { lead.el.style.opacity = ""; img.dataset.arrive = "1"; arriveImage(img, { duration: 0.6, delay: Math.max(0, crossAt - 120 - since) / 1000 }); }
    // the words around the arrival settle in as the camera comes to rest (ending with it)
    for (const x of fresh) if (x !== seam && x !== lead && x.el) fade(x.el, 0, 1, 360, Math.max(0, T - 360 - since));
    const landed = await new Promise((res) => {
      moveTo(to, { dur: T / 1000, ease: path ? path.ease : EASE.travel, done: () => res(true), cancel: () => res(false) });
      S.freshJump = false; settleBridges();  // the camera is on its way: the bridge is held until it rests
    });
    finish(!landed);
  }

  // ---------------------------------------------------------------- the next place, asked ahead
  // At rest, where a click on the image nearest the reading point would lead is asked ahead
  // (elsewhere + the first page there + its first picture), so a click answers with movement at
  // once. Cached per node; the cache is dropped whenever the visit list (chains seen, forks taken)
  // changes, since that changes the choice.
  const ahead = { key: "", map: new Map(), timer: 0 };
  const visitKey = () => `${seen.list().slice(-200).join(",")}|${[...S.forks].join(",")}|${S.lastWord || ""}`;
  function wordsRead(it) {  // phone panel: the words under the image are the ones just read
    const nx = S.items[S.items.indexOf(it) + 1];
    return S.g.stack && nx && nx.under === it ? nx.node.id : "";
  }
  function askElsewhere(it) {
    const k = visitKey();
    if (k !== ahead.key) { ahead.key = k; ahead.map.clear(); }
    const id = `${it.seg.cid}/${it.node.id}`;
    let p = ahead.map.get(id);
    if (!p) {
      const [sn, fk, avoid] = k.split("|"), read = wordsRead(it);
      p = (async () => {
        const ew = await api(`/api/journey/elsewhere?cid=${it.seg.cid}&nid=${it.node.id}&seen=${sn}&forks=${fk}${read ? `&read=${read}` : ""}${avoid ? `&avoid=${avoid}` : ""}`);
        const j = await api(arrivalUrl(ew));
        const pic = new Image(); pic.decoding = "async"; pic.src = withToken(`${j.path[0].url}?w=${thumbW()}`);  // into the cache
        return { ew, j };
      })();
      p.catch(() => { if (ahead.map.get(id) === p) ahead.map.delete(id); });
      ahead.map.set(id, p);
    }
    return p;
  }
  function nearestImage() {
    const a = S.items, i = itemAt(S.x + 0.4 * S.g.vw), c = S.x + 0.4 * S.g.vw;
    let best = null, bd = Infinity;
    for (let k = Math.max(0, i - 2); k < Math.min(a.length, i + 3); k++) {
      if (a[k].kind !== "img") continue;
      const d = Math.abs(a[k].x + a[k].w / 2 - c);
      if (d < bd) { bd = d; best = a[k]; }
    }
    return best;
  }
  function askAheadSoon() {
    if (ahead.timer) return;
    ahead.timer = setTimeout(() => {
      ahead.timer = 0;
      if (S.jumping || S.glide || S.x !== S.tx || S.v) return;
      const it = nearestImage();
      if (it) askElsewhere(it).catch(() => {});
    }, 300);
  }

  // ---------------------------------------------------------------- the jump
  // Motion owns the felt move: window.JourneyMotion.jump(ctx) may replace the default glide.
  // ctx = { from (the clicked image item), seam, arrival (item), to (camera x), moveTo, reduced }.
  // Timing (agreed split, interaction | motion): the next place is usually asked ahead (0 ms) or
  // asked at the click (~2 x 1 ms on localhost); the camera sets off as soon as it is known, well
  // within 150 ms of the click; the glide and the arrival's coming-up end within ~1.15 s (jumpPath).
  function defaultJump(ctx) { return motionJump(ctx); }
  async function jump(it, { keyboard = false } = {}) {
    if (S.jumping || !it || it.kind !== "img") return;
    S.jumping = true;
    const depart = motionDepart(it);  // the road ahead starts to leave at the click, while we ask
    try {
      const seg = it.seg, n = it.node;
      const { ew, j } = await askElsewhere(it);
      // everything ahead of the clicked image goes; the line now turns here
      const idx = S.items.indexOf(it);
      if (idx < 0) { depart.undo(); return; }
      // the items ahead leave on screen (motion), so their elements are handed over, not removed here
      const leaving = [];
      for (const g of S.items.splice(idx + 1)) if (g.el) { leaving.push(g.el); g.el = null; }
      const si = S.segs.indexOf(seg);
      S.segs.splice(si + 1).forEach((s) => { s.alive = false; });
      Object.assign(seg, { last: n.id, lastNode: n, ended: true, cont: true });
      const ns = newSeg(j, ew);
      const lead = ew.lead === "words" && j.path[0].prompt;
      const seam = { kind: "seam", seg: ns, node: j.path[0], word: ew.via === "word" ? ew.word : null, fork: ew.via === "fork" };
      const list = [seam, ...itemsFor(ns, j.path, lead)];
      markBridge(list, seam.word);
      if (!seam.word && !seam.fork) seam.line = seamLine(list);
      S.lastWord = seam.word || "";  // the next click prefers another word (no groove of one word)
      S.jumpAnnounce = true;  // orient() says "Elsewhere: ..." when the line crosses into it
      S.jumping = false;  // let the new line stream while the camera travels
      S.freshJump = true;  // until motion has set the arriving fades (settleBridges)
      append(list);
      endIfDone(ns);
      const arrival = list[1];
      S.jumps.splice(S.hist);
      S.jumps.push({ from: it, arrival, url: placePath(ns.cid, arrival.node.id) });
      S.hist = S.jumps.length;
      history.pushState({ j: S.hist }, "", placePath(ns.cid, arrival.node.id));
      S.place = location.pathname; S.urlAt = Date.now();
      S.dir = 1;
      const run = (window.JourneyMotion && window.JourneyMotion.jump) || defaultJump;
      await run({ from: it, seam, arrival, to: restArrive(arrival), moveTo, reduced: RM, leaving, items: list, departedAt: depart.t0 });
      // a jump made from the keyboard: focus goes on with you, to the arriving image (never left on
      // an element that is gone; the clicked image stays in the line behind you)
      if (keyboard) {
        const lead = arrival.kind === "img" ? arrival : list[list.indexOf(arrival) + 1];
        if (lead && lead.el && S.items.includes(lead)) { S.quietFocus = true; lead.el.focus({ preventScroll: true }); S.quietFocus = false; }
      }
    } catch (e) { depart.undo(); console.warn(e); } finally { S.jumping = false; S.freshJump = false; }
  }

  // Browser Back / Forward: back across the last seam to the image you clicked, or forward again.
  function onPop(e) {
    const j = (e.state && e.state.j) || 0;
    let target = null;
    if (j < S.hist) target = S.jumps[j] && S.jumps[j].from;
    else if (j > S.hist) target = S.jumps[j - 1] && S.jumps[j - 1].arrival;
    S.hist = j;
    if (target && S.items.includes(target)) { const x = rest(target); moveTo(x, { dur: travelSecs(x - S.x), ease: EASE.travel }); return; }
    S.jumps = []; S.hist = 0;
    arrive(location.pathname);  // that part of the line was let go: arrive there afresh
  }

  // ---------------------------------------------------------------- arrival
  async function arrive(path) {
    const m = path.match(/^\/chains\/([^/]+)(?:\/([^/]+))?/);
    let j = null, missing = false;
    if (m) {
      try { j = await api(`/api/journey/${m[1]}?dir=fwd&soft=1&limit=${PAGE}${m[2] ? `&from=${m[2]}` : ""}`); }
      catch { j = null; }
      if (!j || j.missing) { j = null; missing = true; }
    }
    if (!j) {
      const r = await api("/api/archive/random");
      j = await api(`/api/journey/${r.chain}?from=${r.node}&dir=fwd&limit=${PAGE}`);
    }
    S.items.forEach(unmount); S.items = []; S.segs.forEach((s) => { s.alive = false; }); S.segs = [];
    S.mounted = new Set(); S.where = ""; S.whereSeg = null;
    const seg = newSeg(j);
    seg.backMore = j.path[0].depth > 0;
    append(itemsFor(seg, j.path, false));
    endIfDone(seg);
    const first = S.items[0];
    S.x = S.tx = S.arrivedX = rest(first); S.v = 0; S.glide = null;
    if (missing) announce("That place is not in the archive.");
    announce(`${seg.chain.title}, ${first.node.depth ? `step ${first.node.depth} of ${Math.max(seg.chain.steps, first.node.depth)}` : "seed"}.`);
    apply(); update();
    motionArrive(first);
    S.place = placePath(seg.cid, first.node.id);
    history.replaceState({ j: S.hist }, "", S.place);
    S.urlAt = Date.now();
    if (missing) {
      const note = el("span", { class: "j-missing" }, "That place is not in the archive.");
      hintEl.prepend(note);
      hintEl.classList.remove("gone"); S.hinted = false;
    }
  }

  // ---------------------------------------------------------------- input
  let wheelGestureAt = 0;
  const rmWheel = { acc: 0, at: 0 };
  function onWheel(e) {
    if (e.ctrlKey) return;  // pinch zoom stays the browser's
    e.preventDefault();
    touched();
    let d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    if (e.deltaMode === 1) d *= 40; else if (e.deltaMode === 2) d *= S.g.vw;
    if (!d) return;
    if (RM) {  // one item per gesture, no inertia; a gesture that keeps on going (a long, steady
      // scroll) steps again every ~0.4 s once it has scrolled ~a third of a view more, so it never stalls
      const t = performance.now(), fresh = t - wheelGestureAt > 250;
      wheelGestureAt = t;
      if (fresh || Math.sign(d) !== Math.sign(rmWheel.acc)) rmWheel.acc = 0;
      rmWheel.acc += d;
      if (fresh || (Math.abs(rmWheel.acc) > S.g.vw / 3 && t - rmWheel.at > 400)) {
        stepBy(Math.sign(d)); rmWheel.acc = 0; rmWheel.at = t;
      }
      return;
    }
    moveBy(d);
  }

  // touch and pen: drag along the dominant axis; swipe left (or up) = forward; tap = click
  let drag = null, suppressClick = 0;
  function onDown(e) {
    touched();
    if (e.pointerType === "mouse" || !e.isPrimary) return;
    drag = { x: e.clientX, y: e.clientY, t: performance.now(), x0: S.x, axis: null, samples: [[performance.now(), S.x]] };
    dropGlide(); S.tx = S.x; S.v = 0;  // a finger down holds the line where it is
  }
  function onMove(e) {
    if (!drag || e.pointerId === undefined) {
      // a mouse moved over a drifting exhibition screen: someone is there
      if (D.on && e.pointerType === "mouse" && Math.hypot(e.movementX || 0, e.movementY || 0) > 2) touched();
      return;
    }
    S.inputAt = performance.now();
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.axis) { if (Math.hypot(dx, dy) < 6) return; drag.axis = Math.abs(dx) >= Math.abs(dy) ? "x" : "y"; }
    const d = -(drag.axis === "x" ? dx : dy);
    if (RM) return;
    S.x = S.tx = clampX(drag.x0 + d);
    if (d) S.dir = Math.sign(d);
    drag.samples.push([performance.now(), S.x]); if (drag.samples.length > 12) drag.samples.shift();
    apply(); update();
  }
  function onUp(e) {
    if (!drag) return;
    const dd = drag; drag = null;
    const dx = e.clientX - dd.x, dy = e.clientY - dd.y, dt = performance.now() - dd.t;
    const dist = Math.hypot(dx, dy);
    if (dist < 10 && dt < 300) { if (S.x !== Math.round(S.x)) { S.tx = Math.round(S.x); kick(); } return; }  // a tap: the click that follows does the rest
    suppressClick = performance.now();
    if (!dd.axis) return;
    const d = -(dd.axis === "x" ? dx : dy);
    if (RM) { S.x = S.tx = dd.x0; stepBy(Math.sign(d)); return; }
    // release velocity from the last ~100 ms of the drag; a finger that stopped before lifting gives 0
    const now = performance.now(), recent = dd.samples.filter(([t]) => now - t < 100);
    let v = 0;
    if (recent.length >= 2) { const [t0, x0] = recent[0], [t1, x1] = recent[recent.length - 1]; if (t1 > t0) v = (x1 - x0) / (t1 - t0); }
    coast(v);
  }

  function onClick(e) {
    const b = e.target.closest(".j-img");
    if (!b) return;
    if (performance.now() - suppressClick < 400) { e.preventDefault(); return; }
    jump(elItem.get(b), { keyboard: e.detail === 0 });  // detail 0: Enter / Space on the button
  }

  function onKey(e) {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    const t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    touched();
    if (t && t.closest && t.closest(".bar, #copy") && (e.key === " " || e.key === "Enter")) return;
    const vw = S.g.vw;
    switch (e.key) {
      case "ArrowRight": case "ArrowDown": stepBy(1); break;
      case "ArrowLeft": case "ArrowUp": stepBy(-1); break;
      case " ": case "PageDown": case "PageUp": {
        const back = e.key === "PageUp" || (e.key === " " && e.shiftKey);
        if (RM) stepBy(back ? -1 : 1); else moveTo((S.glide ? S.glide.to : S.tx) + (back ? -vw : vw));
        if (back) S.dir = -1;
        break;
      }
      case "Home": home(); break;
      case "End": end(); break;
      default: return;
    }
    e.preventDefault();
  }
  // Space on a focused image is travel, not a click
  function onKeyUp(e) { if (e.key === " " && e.target.closest && e.target.closest(".j-img")) e.preventDefault(); }

  async function home() {
    const it = readingItem(); if (!it) return;
    const seg = it.seg;
    const firstImg = S.items.find((x) => x.seg === seg && x.kind === "img");
    if (firstImg && firstImg.node.depth > 0) {
      seg.backMore = true;
      await backward(seg, 400);
    }
    const first = S.items.find((x) => x.seg === seg && x.kind === "img");
    if (first) moveTo(rest(first), { dur: 0.9 });
  }
  async function end() {
    const it = readingItem(); if (!it) return;
    const seg = it.seg;
    if (!seg.ended && S.segs[S.segs.length - 1] === seg) {
      const j = await api(`/api/journey/${seg.cid}?from=${seg.last}&dir=fwd&soft=1&limit=400`);
      if (seg.alive && !seg.ended && !j.missing && j.path.length > 1) {
        const nodes = j.path.slice(1);
        append(itemsFor(seg, nodes, true));
        seg.last = nodes[nodes.length - 1].id; seg.lastNode = nodes[nodes.length - 1];
        if (!j.more) { seg.ended = true; append([{ kind: "end", seg, node: seg.lastNode }]); }
      }
    }
    const own = S.items.filter((x) => x.seg === seg && x.kind === "img");
    const last = own[own.length - 1];
    if (last) moveTo(rest(last), { dur: 0.9 });
  }

  // Focus on an element outside the view makes the browser scroll #view (overflow: hidden is still
  // a scroll container) to reveal it, on top of our own translate: the line would jump by a view or
  // more. The view never scrolls itself (templates/chains.html): undo it at once; the camera moves.
  function unscroll() { if (view.scrollLeft || view.scrollTop) { view.scrollLeft = 0; view.scrollTop = 0; } }
  function onFocus(e) {
    unscroll();
    if (!S.quietFocus) touched();
    const b = e.target.closest && e.target.closest(".j-img");
    if (S.quietFocus || !b || !b.matches(":focus-visible")) return;
    const it = elItem.get(b);
    if (it) moveTo(rest(it));
  }

  async function copyLink() {
    const url = location.origin + (S.place || location.pathname);
    const coarse = matchMedia("(pointer: coarse)").matches;
    try {
      if (coarse && navigator.share) { await navigator.share({ url, title: document.title }); return; }
      await navigator.clipboard.writeText(url);
    } catch (err) {
      if (err && err.name === "AbortError") return;
      const ta = el("textarea", { style: "position:fixed;left:-9999px" }); ta.value = url;
      document.body.append(ta); ta.select(); try { document.execCommand("copy"); } catch { /* nothing */ } ta.remove();
    }
    copyBtn.textContent = "Link copied";
    clearTimeout(copyLink.t);
    copyLink.t = setTimeout(() => { copyBtn.textContent = "Copy link"; }, 2000);
  }

  // A resize (or the web fonts arriving after the first layout) measures again; the item being
  // read keeps its place on screen.
  function relayout() {
    if (!S.items.length) { S.g = readGeometry(); return; }
    const anchor = readingItem(), off = S.x - anchor.x;
    S.g = readGeometry();
    for (const it of S.items) if (it.kind === "img") it.w = imgWidth(it.node);
    S.items.forEach(unmount);
    pair(S.items, null);
    measure(S.items);
    place(S.items, 0);
    S.mounted = new Set();
    S.x = S.tx = Math.round(anchor.x + off); S.glide = null;
    apply(); update();
  }

  // ---------------------------------------------------------------- start
  async function initJourney() {
    journeyEl = document.getElementById("journey");
    view = document.getElementById("view"); track = document.getElementById("track");
    whereEl = document.getElementById("where"); copyBtn = document.getElementById("copy");
    hintEl = document.getElementById("hint"); announceEl = document.getElementById("announce");
    if (!view || !track) return;
    if (sessionStorage.getItem("j_hint")) { S.hinted = true; hintEl.classList.add("gone"); }
    view.addEventListener("wheel", onWheel, { passive: false });
    view.addEventListener("pointerdown", onDown);
    addEventListener("pointermove", onMove, { passive: true });
    addEventListener("pointerup", onUp);
    addEventListener("pointercancel", () => { drag = null; });
    track.addEventListener("click", onClick);
    track.addEventListener("focusin", onFocus);
    view.addEventListener("scroll", unscroll, { passive: true });
    document.addEventListener("keydown", onKey);
    document.addEventListener("keyup", onKeyUp);
    document.addEventListener("pointerdown", () => touched(), { capture: true, passive: true });
    document.addEventListener("wheel", (e) => { if (!view.contains(e.target)) touched(); }, { capture: true, passive: true });  // also outside the line (Copy link, the nav)
    copyBtn.addEventListener("click", copyLink);
    addEventListener("popstate", onPop);
    let rt = 0;
    addEventListener("resize", () => { touched(); clearTimeout(rt); rt = setTimeout(relayout, 150); });
    document.addEventListener("visibilitychange", () => { if (document.hidden) stopDrift(); else armIdle(); });
    // The words are measured in their own font: wait for it briefly, measure again if it comes later.
    const fontsIn = document.fonts && document.fonts.status === "loaded";
    if (document.fonts && !fontsIn) {
      await Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 700))]);
      if (document.fonts.status !== "loaded") document.fonts.ready.then(() => relayout());
    }
    S.g = readGeometry();
    await arrive(location.pathname);
    armIdle();
    window.__journey = S;  // for the test scripts (ui/a1x)
    window.__drift = D; D.start = startDrift;    // for the drift test (ui/a3x/drift.js)
    window.__journeyStops = stops;  // for the test scripts (ui/a2m: where a coast comes to rest)
  }
  window.initJourney = initJourney;
  window.Journey = Object.assign(window.Journey || {}, { travelTo, stop });  // motion's handles for interaction
})();
