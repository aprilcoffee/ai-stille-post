"""The map for /chains: every public step placed in 3D by how the machine sees its image.

Each step's image has a SigLIP embedding (store.embeddings, filled by server.embed_pending).
The map is a principal-component projection of all of them to three axes: images the model sees
as alike are near each other, and a chain is a line from step to step, so drift is a distance.
The words that made each image are embedded too, in the model's shared space, and projected on
the same axes (each kind centred on its own mean, since SigLIP keeps words and images apart):
the gap between a step's words and its image is what the translation did.

Without a model (SCORER=fake or off) nothing is measured; the map then lays chains out by order
and depth only, and says so ("measured": false).

Public means: no hidden steps, no hidden chains, never a private seed. A chain still open is given
as its shape only (steps, parents, depths, times): no images, words, scores, or places on the map,
since a place is the model's reading of the image and the words. Only closed chains are measured
and projected, so an open chain does not move the axes either.
"""
from __future__ import annotations

import math
import threading
import time

import numpy as np

# what an open chain's step gives away: its place in the tree, and that someone is at it now
SHAPE_ITEM = ("id", "parent", "depth", "created_at", "fork", "end", "paths", "branch", "being_described", "full")
REBUILD_EVERY = 20.0   # seconds: at most this often a changed archive is projected again


class Atlas:
    def __init__(self, store, ix, model_name):
        self.store, self.ix, self.model_name = store, ix, model_name
        self.lock = threading.Lock()
        self.payload: dict | None = None
        self.signature = None
        self.built = 0.0

    def data(self) -> dict:
        self.ix.fresh()
        sig = (tuple(sorted((c.id, c.mtime) for c in self.ix.chains.values())),
               self.store.embedding_count(self.model_name()))
        if self.payload is not None and (sig == self.signature or time.monotonic() - self.built < REBUILD_EVERY):
            return self.payload
        with self.lock:
            if self.payload is None or (sig != self.signature and time.monotonic() - self.built >= REBUILD_EVERY):
                self.payload = self._build()
                self.signature, self.built = sig, time.monotonic()
        return self.payload

    # ------------------------------------------------------------------ build
    def _public(self):
        """[(chain, [node ids in creation order])] with private seeds left out."""
        out = []
        for cid in self.ix.order:
            c = self.ix.chains[cid]
            ids = [n["id"] for n in sorted(c.nodes.values(), key=lambda n: n["created_at"])
                   if not (c.private and n["id"] == c.seed)]
            if ids:
                out.append((c, ids))
        return out

    def _build(self) -> dict:
        chains = self._public()
        model = self.model_name()
        emb = self.store.embeddings(model) if model else {}
        img_ids = [nid for c, ids in chains if c.status == "closed" for nid in ids
                   if (nid, "image") in emb and "image" not in c.nodes[nid]["redacted"]]
        no_text = {nid for c, _ in chains for nid in c.nodes if "text" in c.nodes[nid]["redacted"]}
        measured = len(img_ids) >= 4
        pos, tpos = {}, {}
        if measured:
            X = np.stack([np.frombuffer(emb[(n, "image")], dtype="<f4") for n in img_ids]).astype(np.float64)
            mean = X.mean(axis=0)
            _, _, vt = np.linalg.svd(X - mean, full_matrices=False)
            axes = vt[:3].T
            P = (X - mean) @ axes
            scale = float(np.percentile(np.abs(P), 98)) or 1.0
            pos = {n: P[i] / scale for i, n in enumerate(img_ids)}
            txt_ids = [n for n in img_ids if (n, "text") in emb and n not in no_text]
            if txt_ids:
                T = np.stack([np.frombuffer(emb[(n, "text")], dtype="<f4") for n in txt_ids]).astype(np.float64)
                Q = (T - T.mean(axis=0)) @ axes
                # the same spread as the images, so the two clouds overlap and a gap means something
                q = np.sqrt((Q ** 2).sum(axis=1).mean()) or 1.0
                p = np.sqrt((P ** 2).sum(axis=1).mean())
                tpos = {n: Q[i] * (p / q) / scale for i, n in enumerate(txt_ids)}
        else:
            # not measured: chains spread on a sphere by order, steps outward by depth
            closed = [(c, ids) for c, ids in chains if c.status == "closed"]
            k = max(len(closed), 1)
            for i, (c, ids) in enumerate(closed):
                yv = 1 - 2 * (i + .5) / k
                r, th = math.sqrt(1 - yv * yv), i * 2.39996
                d = np.array([r * math.cos(th), yv, r * math.sin(th)])
                for nid in ids:
                    if "image" not in c.nodes[nid]["redacted"]:
                        pos[nid] = d * (.15 + .85 * min(c.nodes[nid]["depth"], 60) / 60)

        out = []
        for c, ids in chains:
            shape = c.status != "closed"
            # a step whose image was taken down stays in its chain, with no place (null)
            here = ids if shape else [n for n in ids if n in pos or "image" in c.nodes[n]["redacted"]]
            if not here:
                continue
            index = {n: i for i, n in enumerate(here)}
            nodes = []
            for nid in here:
                n = c.nodes[nid]
                if shape:   # where it is in the tree, never where the model places it; last: full
                    nodes.append([nid, n["depth"], index.get(n["parent"], -1), *(None,) * 6, self.full(c, nid)])
                    continue
                if nid not in pos:
                    nodes.append([nid, n["depth"], index.get(n["parent"], -1), *(None,) * 6])
                    continue
                x, y, z = (round(float(v), 4) for v in pos[nid])
                t = tpos.get(nid)
                nodes.append([nid, n["depth"], index.get(n["parent"], -1), x, y, z,
                              *((round(float(v), 4) for v in t) if t is not None else (None, None, None))])
            out.append({"id": c.id, "status": c.status, "nodes": nodes, "shape": True} if shape else
                       {"id": c.id, "title": c.title, "status": c.status, "nodes": nodes})
        return {"measured": measured, "model": model if measured else None,
                "points": sum(len(c["nodes"]) for c in out), "chains": out}

    def full(self, c, nid: str) -> bool:
        """An end at MAX_DEPTH: nobody is given it, the open chain waits for its other ends."""
        md = self.store.max_depth
        return bool(md) and not c.kids.get(nid) and c.nodes[nid]["depth"] >= md

    # ------------------------------------------------------------------ one chain, for reading
    def chain(self, cid: str, live: set = frozenset(), full: bool = False) -> dict | None:
        """Every public step of a chain, in reading order (depth first along the walked path).
        An open chain is given as its shape only, unless full (admin)."""
        self.ix.fresh()
        c = self.ix.chains.get(cid)
        if not c:
            return None
        shape = not full and c.status != "closed"
        order, stack = [], [c.seed]
        while stack:
            nid = stack.pop()
            order.append(nid)
            kids = c.kids.get(nid, [])
            first = c.next.get(nid)
            # the walked path first, other branches after it
            stack.extend([k for k in kids if k != first][::-1])
            if first:
                stack.append(first)
        items = []
        for nid in order:
            if c.private and nid == c.seed:
                continue
            it = self.ix.item(c, nid, live)
            it["parent"] = c.nodes[nid]["parent"]
            it["branch"] = it["paths"] > 1 and c.next.get(it["parent"]) != nid
            if shape:
                it = {**{k: it[k] for k in SHAPE_ITEM if k != "full"}, "full": self.full(c, nid)}
            items.append(it)
        steps = max((n["depth"] for n in c.nodes.values()), default=0)
        if shape:
            return {"id": c.id, "status": c.status, "steps": steps, "shape": True, "items": items}
        return {"id": c.id, "title": c.title, "status": c.status, "steps": steps,
                "private_seed": c.private, "items": items}
