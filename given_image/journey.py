"""An in-memory index over the chains, for the map in /chains (atlas.py).

Per chain it keeps what the map needs (meta, the visible tree, each image's size read once from its
PNG header, the walked path at every fork), so a map call is a walk through memory. It is rebuilt
per chain when that chain changes (checked at most every REFRESH seconds).
"""
from __future__ import annotations

import time
from pathlib import Path
from threading import RLock

REFRESH = 2.0  # s: how often chain files are checked for changes

def png_size(path: Path) -> tuple[int, int]:
    """Width and height from the PNG header (24 bytes), PIL only as a fallback."""
    try:
        with open(path, "rb") as f:
            h = f.read(24)
        if h[:8] == b"\x89PNG\r\n\x1a\n" and h[12:16] == b"IHDR":
            return int.from_bytes(h[16:20], "big"), int.from_bytes(h[20:24], "big")
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return 1344, 768


class ChainIx:
    __slots__ = ("private", "id", "title", "status", "created_at", "seed", "nodes", "kids", "next", "height",
                 "walk", "mtime", "sizes")


class ArchiveIndex:
    def __init__(self, store):
        self.store = store
        self.lock = RLock()
        self.chains: dict[str, ChainIx] = {}
        self.order: list[str] = []          # chain ids, oldest first
        self.checked = 0.0
        self.sizes: dict[tuple[str, str], tuple[int, int]] = {}  # survives a chain's rebuild

    # ------------------------------------------------------------------ build
    def fresh(self) -> "ArchiveIndex":
        """Make sure the index reflects the database (at most one check every REFRESH s)."""
        t = time.monotonic()
        if t - self.checked < REFRESH and self.chains:
            return self
        with self.lock:
            if time.monotonic() - self.checked < REFRESH and self.chains:
                return self
            versions = self.store.chain_versions()
            seen = set(versions)
            for cid, m in versions.items():
                old = self.chains.get(cid)
                if old is None or old.mtime != m:
                    self._load(cid, m)
            for cid in [c for c in self.chains if c not in seen]:
                self.chains.pop(cid)
            self.order = sorted(self.chains, key=lambda c: self.chains[c].created_at)
            self.checked = time.monotonic()
        return self

    def _load(self, cid: str, mtime: float) -> None:
        raw = self.store.load_chain(cid)
        self.chains.pop(cid, None)
        if not raw or raw.get("seed") not in raw.get("nodes", {}):
            return
        vis = self.store.visible_nodes(raw)
        if raw.get("hidden") or raw["seed"] not in vis:
            return  # a hidden chain (or one whose seed is hidden) is not in the journey at all
        c = ChainIx()
        c.id, c.title, c.status = raw["id"], raw.get("title") or "", raw.get("status", "open")
        c.created_at, c.seed, c.mtime = raw.get("created_at", 0), raw["seed"], mtime
        # a private seed (chain["seed_private"]) is never in the journey: the line starts at step 1,
        # with the words someone wrote about an image the reader does not see
        c.private = bool(raw.get("seed_private"))
        c.nodes = {nid: {"id": nid, "parent": n.get("parent"), "depth": n.get("depth", 0),
                         "prompt": n.get("prompt"), "created_at": n.get("created_at", 0),
                         "scores": n.get("scores"),
                         "redacted": [k for k in ("text", "image") if n.get(f"redact_{k}")]}
                   for nid, n in vis.items()}
        c.kids = {nid: [] for nid in c.nodes}
        for n in sorted(c.nodes.values(), key=lambda n: n["created_at"]):
            if n["parent"] in c.kids:
                c.kids[n["parent"]].append(n["id"])
        # height: how deep the deepest telling below a node reaches (iterative post-order)
        c.height, stack = {}, [(c.seed, False)]
        while stack:
            nid, done = stack.pop()
            if done:
                c.height[nid] = max((c.height[k] for k in c.kids[nid]), default=c.nodes[nid]["depth"])
            else:
                stack.append((nid, True))
                stack.extend((k, False) for k in c.kids[nid])
        # the walked path at a fork: the child whose subtree reaches deepest; ties go to the oldest
        c.next = {}
        for nid, ks in c.kids.items():
            if ks:
                best = ks[0]
                for k in ks[1:]:
                    if c.height[k] > c.height[best]:
                        best = k
                c.next[nid] = best
        c.walk = [c.seed]
        while c.walk[-1] in c.next:
            c.walk.append(c.next[c.walk[-1]])
        if c.private and len(c.walk) < 2:
            return  # nothing public yet: only the private seed
        for nid in c.nodes:
            if (cid, nid) not in self.sizes:
                self.sizes[(cid, nid)] = png_size(self.store.node_image(cid, nid))
        self.chains[cid] = c

    # ---------------------------------------------------------------- queries
    def item(self, c: ChainIx, nid: str, live: set) -> dict:
        n = c.nodes[nid]
        w, h = self.sizes.get((c.id, nid), (1344, 768))
        kids = c.kids[nid]
        par = n["parent"]
        it = {"id": nid, "depth": n["depth"], "prompt": n["prompt"],
              "url": f"/img/{c.id}/{nid}.png", "w": w, "h": h, "created_at": n["created_at"],
              "score": self.score(n),
              "fork": len(kids), "end": not kids,
              "paths": len(c.kids[par]) if par in c.kids else 1,
              "being_described": (not kids) and (c.id, nid) in live}
        red = n["redacted"]
        if red:   # taken down: the step stays in the chain, without what was taken down or any score
            it.update(redacted=red, score=None)
            if "text" in red:
                it["prompt"] = None
            if "image" in red:
                it["url"] = None
        return it

    @staticmethod
    def score(n: dict) -> float | None:
        """The machine's reading of a step (image-to-image similarity), if it was measured."""
        sc = n.get("scores") or {}
        v = sc.get("similarity")
        return None if sc.get("fake") or not isinstance(v, (int, float)) else round(float(v), 4)
