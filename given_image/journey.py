"""The archive as one endless journey: an in-memory index over the chains (ui/ARCHIVE_PLAN.md 2.8).

The archive page never reads every chain file per request. This index keeps, per chain, what the
journey needs (meta, the visible tree, each image's size read once from its PNG header, the walked
path at every fork) and an inverted index of the participants' content words, so a journey call is
a walk through memory. It is rebuilt per chain when that chain's file changes (checked at most every
REFRESH seconds).

Nothing here measures images or words against each other: the bridge between chains is a word one
person wrote, never a similarity.
"""
from __future__ import annotations

import os
import random
import re
import time
from pathlib import Path
from threading import RLock

REFRESH = 2.0  # s: how often chain files are checked for changes

# Words that carry no place: function words, the describer's frame ("image", "photo", "shows"),
# positions and the most generic qualities. Only words of 4+ letters are indexed at all.
STOP = set("""
about above across after again against along also although among another anyone around away back
because been before behind being below beneath beside besides between both came can't cannot
close could didn't does doesn't doing done down during each either else even ever every few
from front further gets give given have having here hers herself himself into itself just keep
kind left like little look looks looking made make many maybe more most much must near nearly
next none onto only other others ours over overall perhaps quite rather really right same seem
seems seen several shall should show shows showing side since some something somewhat still such
than that that's their theirs them themselves then there there's these they thing things this
those though through throughout toward towards under underneath until upon very want well were
what when where whether which while whole whose will with within without would your yours
image images photo photos photograph photographs picture pictures scene shot frame framed view
appears appear visible seemingly slightly partly partially mostly various almost
background foreground center centre middle corner edge edges top bottom upper lower area part
large small big tiny long short tall wide high full half color colors colour colours colored
light dark bright soft hint tone tones style looking looks feel feeling sense
one two three four five first second third other another
""".split())
WORD_RE = re.compile(r"[a-z]+")


def words_of(text: str | None) -> list[str]:
    """Content words of a description, in order, each once."""
    seen, out = set(), []
    for w in WORD_RE.findall((text or "").lower().replace("’", "'").replace("'s ", " ")):
        if len(w) >= 4 and w not in STOP and w not in seen:
            seen.add(w)
            out.append(w)
    return out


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
                 "walk", "mtime", "words", "sizes")


class ArchiveIndex:
    def __init__(self, store):
        self.store = store
        self.lock = RLock()
        self.chains: dict[str, ChainIx] = {}
        self.order: list[str] = []          # chain ids, oldest first
        self.df: dict[str, int] = {}         # word -> number of descriptions containing it
        self.post: dict[str, dict[str, list[str]]] = {}  # word -> chain id -> node ids (descriptions)
        self.n_desc = 0
        self.checked = 0.0
        self.sizes: dict[tuple[str, str], tuple[int, int]] = {}  # survives a chain's rebuild

    # ------------------------------------------------------------------ build
    def fresh(self) -> "ArchiveIndex":
        """Make sure the index reflects the chain files (at most one check every REFRESH s)."""
        t = time.monotonic()
        if t - self.checked < REFRESH and self.chains:
            return self
        with self.lock:
            if time.monotonic() - self.checked < REFRESH and self.chains:
                return self
            seen = set()
            try:
                entries = list(os.scandir(self.store.chains_dir))
            except FileNotFoundError:
                entries = []
            for d in entries:
                if not d.is_dir():
                    continue
                p = Path(d.path) / "chain.json"
                try:
                    m = p.stat().st_mtime
                except FileNotFoundError:
                    continue
                seen.add(d.name)
                old = self.chains.get(d.name)
                if old is None or old.mtime != m:
                    self._load(d.name, m)
            for cid in [c for c in self.chains if c not in seen]:
                self._drop_words(self.chains.pop(cid))
            self.order = sorted(self.chains, key=lambda c: self.chains[c].created_at)
            self.checked = time.monotonic()
        return self

    def _drop_words(self, c: ChainIx) -> None:
        for nid, ws in c.words.items():
            self.n_desc -= 1
            for w in ws:
                self.df[w] -= 1
                byc = self.post.get(w)
                if byc and c.id in byc:
                    del byc[c.id]
                if not self.df[w]:
                    del self.df[w]
                    self.post.pop(w, None)

    def _load(self, cid: str, mtime: float) -> None:
        raw = self.store.load_chain(cid)
        old = self.chains.pop(cid, None)
        if old:
            self._drop_words(old)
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
                         "scores": n.get("scores")}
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
        c.words = {}
        for nid, n in c.nodes.items():
            if n["prompt"]:
                ws = words_of(n["prompt"])
                c.words[nid] = ws
                self.n_desc += 1
                for w in ws:
                    self.df[w] = self.df.get(w, 0) + 1
                    self.post.setdefault(w, {}).setdefault(cid, []).append(nid)
        self.chains[cid] = c

    # ---------------------------------------------------------------- queries
    @staticmethod
    def public(c: "ChainIx", nid: str) -> str:
        """nid, or for a private seed the first step on the walked path (its words come first)."""
        return c.walk[1] if c.private and nid == c.seed else nid

    def end_of(self, c: ChainIx, nid: str, via: str | None = None) -> str:
        """The end of the walked path forward from nid (through via, if given)."""
        cur = via if via and via in c.kids.get(nid, ()) else nid
        while cur in c.next:
            cur = c.next[cur]
        return cur

    def random_place(self, rng=random) -> dict | None:
        self.fresh()
        if not self.order:
            return None
        c = self.chains[rng.choice(self.order)]
        walk = c.walk
        nid = walk[rng.randrange(len(walk) - 1)] if len(walk) > 1 else walk[0]
        return {"chain": c.id, "node": self.public(c, nid)}

    def item(self, c: ChainIx, nid: str, live: set) -> dict:
        n = c.nodes[nid]
        w, h = self.sizes.get((c.id, nid), (1344, 768))
        kids = c.kids[nid]
        par = n["parent"]
        return {"id": nid, "depth": n["depth"], "prompt": n["prompt"],
                "url": f"/img/{c.id}/{nid}.png", "w": w, "h": h, "created_at": n["created_at"],
                "score": self.score(n),
                "fork": len(kids), "end": not kids,
                "paths": len(c.kids[par]) if par in c.kids else 1,
                "being_described": (not kids) and (c.id, nid) in live}

    @staticmethod
    def score(n: dict) -> float | None:
        """The machine's reading of a step (image-to-image similarity), if it was measured."""
        sc = n.get("scores") or {}
        v = sc.get("similarity")
        return None if sc.get("fake") or not isinstance(v, (int, float)) else round(float(v), 4)

    def meta(self, c: ChainIx, steps: int) -> dict:
        # rev: the chain file's mtime as the index last read it; a reader waiting at the chain's end
        # polls with it and gets {"same": true} while nothing has changed (journey(..., rev=))
        return {"id": c.id, "title": c.title, "status": c.status, "created_at": c.created_at,
                "seed": c.seed, "steps": steps, "rev": c.mtime}

    def journey(self, cid: str, frm: str | None, direction: str = "fwd", limit: int = 24,
                via: str | None = None, live: set = frozenset(), rev: float | None = None) -> dict | None:
        self.fresh()
        c = self.chains.get(cid)
        if not c:
            return None
        frm = frm or c.seed
        if frm not in c.nodes:
            return None
        frm = self.public(c, frm)
        if rev is not None and rev == c.mtime and direction == "fwd" and frm not in c.next:
            # the end has not moved: only whether someone holds it now (a lease) can have changed
            return {"same": True, "rev": c.mtime, "being_described": (c.id, frm) in live}
        limit = max(1, min(int(limit or 24), 400))
        path: list[str] = []
        if direction == "back":
            cur = c.nodes[frm]["parent"]
            stop = c.seed if c.private else None  # the line starts after a private seed
            while cur and cur != stop and len(path) < limit:
                path.append(cur)
                cur = c.nodes[cur]["parent"]
            more = bool(cur) and cur != stop
            path.reverse()
        else:
            path = [frm]
            cur = via if via and via in c.kids[frm] else c.next.get(frm)
            while cur and len(path) < limit:
                path.append(cur)
                cur = c.next.get(cur)
            more = bool(cur)
        steps = c.nodes[self.end_of(c, frm, via)]["depth"]
        return {"chain": self.meta(c, steps), "dir": direction, "more": more,
                "path": [self.item(c, nid, live) for nid in path]}

    def elsewhere(self, cid: str, nid: str | None, seen: list[str], forks: set[str],
                  at_end: bool = False, read: str | None = None, avoid: str | None = None,
                  rng=random) -> dict | None:
        """Where a click (or a chain's end) takes the reader, in the plan's order (2.4):
        the other path at a fork; else another chain through the rarest word just read, arriving
        where that word is read (the image described with it, then those words: `node`, `words`,
        and `branch` when they are off the walked path); else a chain not visited yet (least
        recently visited when every chain has been)."""
        self.fresh()
        c = self.chains.get(cid)
        n = c.nodes.get(nid) if c and nid else None
        # 1. the other path (clicks only; an end has no other path forward)
        if c and n and not at_end:
            for f, taken in ((nid, None), (n["parent"], nid)):
                if not f or f in forks or len(c.kids.get(f, ())) < 2:
                    continue
                walked = c.next.get(f) if taken is None else taken
                others = [k for k in c.kids[f] if k != walked]
                if others:
                    k = max(others, key=lambda k: c.height[k])
                    return {"chain": cid, "node": k, "via": "fork", "fork": f, "lead": "words"}
        seen_order = {s: i for i, s in enumerate(seen)}  # later = more recent
        unseen = [x for x in self.order if x not in seen_order and x != cid]

        def meet(chain_id: str, w: str) -> dict | None:
            """Where the reader meets w in that chain: the image that was described with it, the
            words with w next. A description on the walked path is preferred; one on another path is
            reached through `branch` (the journey's via=), so the word is always in the line ahead.
            A chain's end leads to the earliest such words (a beginning, as near the seed as the word
            allows); a click to any of them. None if no visible description there holds w."""
            cc = self.chains[chain_id]
            hits = [h for h in self.post.get(w, {}).get(chain_id, ())
                    if h in cc.nodes and cc.nodes[h]["parent"] in cc.nodes and w in cc.words.get(h, ())]
            if not hits:
                return None
            on_walk = set(cc.walk)
            walked = [h for h in hits if h in on_walk]
            pool = walked or hits
            if at_end:
                h = min(pool, key=lambda h: (cc.nodes[h]["depth"], cc.nodes[h]["created_at"]))
            else:
                h = rng.choice(pool)
            par = cc.nodes[h]["parent"]
            out = {"chain": chain_id, "node": par, "via": "word", "word": w, "lead": "image", "words": h}
            if cc.private and par == cc.seed:  # the private seed is not shown: arrive at the words
                return {"chain": chain_id, "node": h, "via": "word", "word": w, "lead": "words", "words": h}
            if cc.next.get(par) != h:
                out["branch"] = h  # off the walked path: the journey goes on through this child
            return out

        # 2. the rarest content word of the words just read
        words = []
        if c and n:
            src = n["prompt"] if n["prompt"] else None
            # read: the words the reader had in front of them, if they are the next words after nid
            # (on a phone a panel shows an image with the words written about it under it)
            if read and read in c.kids.get(nid, ()) and c.nodes[read]["prompt"]:
                src = c.nodes[read]["prompt"]
            if not src and c.next.get(nid):
                src = c.nodes[c.next[nid]]["prompt"]  # a seed: the words that come next
            words = sorted(words_of(src), key=lambda w: self.df.get(w, 0))
        cap = max(8, 0.05 * self.n_desc)
        rare = [w for w in words if 0 < self.df.get(w, 0) <= cap]
        if avoid in rare and len(rare) > 1:  # the word that brought you here: another one first
            rare.remove(avoid)
            rare.append(avoid)
        for w in rare:
            hits = [x for x in self.post.get(w, {}) if x != cid and x not in seen_order and x in self.chains]
            rng.shuffle(hits)
            for x in hits:  # a word is offered only where it can be met (meet); else the next word
                m = meet(x, w)
                if m:
                    return m
        # 3. elsewhere: a chain not visited yet
        if unseen:
            x = rng.choice(unseen)
            return self._arrive(x, self._random_step(x, at_end, rng))
        # everything has been visited: a word into the least recently visited chain, else that chain
        for w in rare:
            hits = sorted((x for x in self.post.get(w, {}) if x != cid and x in self.chains),
                          key=lambda h: seen_order.get(h, -1))
            for x in hits:
                m = meet(x, w)
                if m:
                    return m
        others = [x for x in self.order if x != cid] or self.order
        if not others:
            return None
        x = min(others, key=lambda h: seen_order.get(h, -1))
        return self._arrive(x, self._random_step(x, at_end, rng))

    def _arrive(self, cid: str, nid: str) -> dict:
        c = self.chains[cid]
        if c.private and nid == c.seed:  # a private seed: arrive at the first words instead
            return {"chain": cid, "node": c.walk[1], "via": "random", "lead": "words"}
        return {"chain": cid, "node": nid, "via": "random", "lead": "image"}

    def _random_step(self, cid: str, at_end: bool, rng) -> str:
        c = self.chains[cid]
        if at_end or len(c.walk) < 2:
            return c.seed
        return c.walk[rng.randrange(len(c.walk) - 1)]
