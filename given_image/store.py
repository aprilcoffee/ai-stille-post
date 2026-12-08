"""On-disk storage for The Given Image.

Everything lives under DATA_DIR as plain files, so the archive stays readable
without the app:

    data/
      chains/<chain_id>/
        chain.json          # chain metadata + every node's metadata
        nodes/<node_id>.png # the image of each node
      drafts/<participant>/<draft_id>.png|.json
      assignments.json      # who currently holds which "given" image

A chain is a tree of nodes. The seed is the root. Each participant
submission is a child of the node they were given. Usually a chain stays
linear; it branches when two participants were given the same node.
"""
from __future__ import annotations

import json
import os
import random
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from threading import RLock


def now() -> float:
    return time.time()


def new_id(n: int = 10) -> str:
    return uuid.uuid4().hex[:n]


def _write_json(path: Path, data) -> None:
    """Atomic write: never leave a half-written JSON file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


class Store:
    def __init__(self, root: Path, lease_minutes: float = 30,
                 max_drafts: int = 8, branch_on_conflict: bool = True):
        self.root = root
        self.chains_dir = root / "chains"
        self.drafts_dir = root / "drafts"
        self.assign_path = root / "assignments.json"
        self.chains_dir.mkdir(parents=True, exist_ok=True)
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        self.lease_seconds = lease_minutes * 60
        self.max_drafts = max_drafts
        self.branch_on_conflict = branch_on_conflict
        self.lock = RLock()

    # ------------------------------------------------------------------ chains
    def chain_path(self, cid: str) -> Path:
        return self.chains_dir / cid / "chain.json"

    def node_image(self, cid: str, nid: str) -> Path:
        return self.chains_dir / cid / "nodes" / f"{nid}.png"

    def load_chain(self, cid: str) -> dict | None:
        p = self.chain_path(cid)
        if not p.exists():
            return None
        return json.loads(p.read_text())

    def save_chain(self, chain: dict) -> None:
        chain["updated_at"] = now()
        _write_json(self.chain_path(chain["id"]), chain)

    def all_chains(self) -> list[dict]:
        out = []
        for d in self.chains_dir.iterdir():
            c = self.load_chain(d.name) if d.is_dir() else None
            if c:
                out.append(c)
        out.sort(key=lambda c: c["created_at"])
        return out

    def create_chain(self, title: str, seed_png: bytes, note: str = "") -> dict:
        with self.lock:
            cid = new_id(8)
            nid = new_id()
            img = self.node_image(cid, nid)
            img.parent.mkdir(parents=True, exist_ok=True)
            img.write_bytes(seed_png)
            chain = {
                "id": cid,
                "title": title or f"Chain {cid}",
                "status": "open",
                "created_at": now(),
                "seed": nid,
                "nodes": {
                    nid: {"id": nid, "parent": None, "depth": 0, "kind": "seed",
                          "prompt": None, "note": note, "created_at": now(),
                          "hidden": False},
                },
            }
            self.save_chain(chain)
            return chain

    # ------------------------------------------------------------- tree logic
    @staticmethod
    def children(chain: dict, nid: str, include_hidden=False) -> list[dict]:
        kids = [n for n in chain["nodes"].values()
                if n["parent"] == nid and (include_hidden or not n["hidden"])]
        kids.sort(key=lambda n: n["created_at"])
        return kids

    def visible_nodes(self, chain: dict) -> dict:
        """Nodes reachable from the seed without passing through a hidden node."""
        out, stack = {}, [chain["seed"]]
        while stack:
            n = chain["nodes"][stack.pop()]
            if n["hidden"]:
                continue
            out[n["id"]] = n
            stack.extend(k["id"] for k in self.children(chain, n["id"]))
        return out

    def leaves(self, chain: dict) -> list[dict]:
        vis = self.visible_nodes(chain)
        has_child = {n["parent"] for n in vis.values()}
        return [n for n in vis.values() if n["id"] not in has_child]

    # ------------------------------------------------------------ assignments
    def _load_assignments(self) -> dict:
        if not self.assign_path.exists():
            return {}
        a = json.loads(self.assign_path.read_text())
        t = now()
        return {pid: x for pid, x in a.items() if x["expires"] > t}

    def _save_assignments(self, a: dict) -> None:
        _write_json(self.assign_path, a)

    def assignments(self) -> dict:
        with self.lock:
            return self._load_assignments()

    def release(self, pid: str) -> None:
        with self.lock:
            a = self._load_assignments()
            a.pop(pid, None)
            self._save_assignments(a)

    def clear_assignments(self) -> None:
        with self.lock:
            self._save_assignments({})

    def _still_valid(self, x: dict) -> bool:
        chain = self.load_chain(x["chain"])
        return bool(chain and chain["status"] == "open"
                    and x["node"] in self.visible_nodes(chain))

    def given_for(self, pid: str, skip: bool = False) -> dict | None:
        """Return the participant's current assignment, creating one if needed.

        Picks the open chain end that has waited longest, so stalled chains
        get picked up first. Nobody is given an image they made themselves
        or one they skipped. If every end is already held by someone else,
        hand one out anyway (the chain then branches), unless branching is off.
        """
        with self.lock:
            a = self._load_assignments()
            mine = a.get(pid)
            skipped = list(mine.get("skipped", [])) if mine else []
            if mine and not skip and self._still_valid(mine):
                return mine
            if mine and skip:
                skipped.append(mine["node"])

            held = {(x["chain"], x["node"]) for p, x in a.items() if p != pid}
            candidates = []
            for chain in self.all_chains():
                if chain["status"] != "open":
                    continue
                for leaf in self.leaves(chain):
                    if leaf.get("author") == pid or leaf["id"] in skipped:
                        continue
                    candidates.append((chain["id"], leaf))
            free = [c for c in candidates if (c[0], c[1]["id"]) not in held]
            pool = free or (candidates if self.branch_on_conflict else [])
            if not pool:
                a.pop(pid, None)
                self._save_assignments(a)
                return None

            random.shuffle(pool)  # tie-break between equally old ends
            cid, leaf = min(pool, key=lambda c: c[1]["created_at"])
            x = {"chain": cid, "node": leaf["id"], "assigned_at": now(),
                 "expires": now() + self.lease_seconds, "drafts": 0,
                 "skipped": skipped[-50:]}
            a[pid] = x
            self._save_assignments(a)
            return x

    def touch(self, pid: str, count_draft: bool = False) -> dict | None:
        """Extend the lease while the participant is working."""
        with self.lock:
            a = self._load_assignments()
            x = a.get(pid)
            if not x:
                return None
            x["expires"] = now() + self.lease_seconds
            if count_draft:
                x["drafts"] += 1
            self._save_assignments(a)
            return x

    # ----------------------------------------------------------------- drafts
    def draft_paths(self, pid: str, did: str) -> tuple[Path, Path]:
        d = self.drafts_dir / pid
        return d / f"{did}.png", d / f"{did}.json"

    def save_draft(self, pid: str, x: dict, png: bytes, info: dict) -> str:
        did = new_id(12)
        img, meta = self.draft_paths(pid, did)
        img.parent.mkdir(parents=True, exist_ok=True)
        img.write_bytes(png)
        _write_json(meta, {**info, "id": did, "chain": x["chain"],
                           "given": x["node"], "created_at": now()})
        return did

    def drafts_for(self, pid: str, x: dict) -> list[dict]:
        d = self.drafts_dir / pid
        if not d.exists():
            return []
        out = []
        for meta in d.glob("*.json"):
            info = json.loads(meta.read_text())
            if info.get("chain") == x["chain"] and info.get("given") == x["node"]:
                out.append(info)
        out.sort(key=lambda i: i["created_at"], reverse=True)
        return out

    # ----------------------------------------------------------------- submit
    def submit(self, pid: str, did: str) -> tuple[dict, dict]:
        with self.lock:
            a = self._load_assignments()
            x = a.get(pid)
            if not x:
                raise ValueError("Your image was released. Please start again.")
            img, meta = self.draft_paths(pid, did)
            if not meta.exists():
                raise ValueError("Draft not found.")
            info = json.loads(meta.read_text())
            if info["chain"] != x["chain"] or info["given"] != x["node"]:
                raise ValueError("That draft belongs to a different image.")
            chain = self.load_chain(x["chain"])
            if not chain or chain["status"] != "open":
                raise ValueError("This chain has been closed.")
            parent = chain["nodes"].get(x["node"])
            if not parent:
                raise ValueError("The given image no longer exists.")

            nid = new_id()
            dest = self.node_image(chain["id"], nid)
            shutil.copy(img, dest)
            node = {
                "id": nid, "parent": parent["id"], "depth": parent["depth"] + 1,
                "kind": "submission", "prompt": info["prompt"],
                "aspect_ratio": info.get("aspect_ratio"),
                "clip_score": info.get("clip_score"),
                "author": pid, "drafts_made": x["drafts"],
                "seconds_spent": round(now() - x["assigned_at"]),
                "created_at": now(), "hidden": False,
            }
            chain["nodes"][nid] = node
            self.save_chain(chain)
            a.pop(pid, None)
            self._save_assignments(a)
            return chain, node
