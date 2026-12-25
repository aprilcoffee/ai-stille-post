"""Exports of the archive, read straight from the store (no models, no web app needed).

research.csv  not public: the words are kept also where a step was taken down (node_redacted).
              One row per image made (draft), chosen or not, with the words, the machine's scores,
              the models, and how long and how many tries it took. Participants are a keyed hash.
events.csv    not public: what left no image behind (given, skip, generate_failed, lease_expired,
              paused), with chain and step, no words.
bundle (zip)  everything, to keep: archive.db, chains/<id>/chain.json, every PNG (steps and drafts),
              research.csv, events.csv. Written to disk entry by entry, never held in memory.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
import tempfile
import time
import zipfile
from pathlib import Path

SIGLIP_TOKENS = 64   # SigLIP reads at most this many text tokens (embed_score.py)

COLUMNS = ["chain", "chain_status", "draft", "given", "given_depth", "chosen", "node", "node_hidden", "node_redacted",
           "prompt", "words", "text_tokens", "siglip_truncated", "match", "similarity", "to_seed",
           "scores_fake", "drafts_made", "seconds_spent", "created_at", "generator", "scorer",
           "participant", "consent_version", "consent_at"]


def pseudonym(pid: str, key: str) -> str:
    """The same participant gets the same short id in every export, not reversible without key."""
    return hmac.new(key.encode(), pid.encode(), hashlib.sha256).hexdigest()[:12]


def rows(store, key: str):
    chains = {c["id"]: c for c in store.all_chains()}
    consents = store.all_consents()
    for d in store.all_drafts():
        # the terms in force for this draft: the latest agreed to before it was made
        agreed = [c for c in consents.get(d["participant"], []) if c[0] <= d["created_at"]]
        c_at, c_version = agreed[-1] if agreed else (None, None)
        c = chains.get(d["chain"]) or {"nodes": {}}
        given = c["nodes"].get(d["given"]) or {}
        node = c["nodes"].get(d.get("node")) if d.get("node") else None
        sc = d.get("scores") or {}
        tokens = sc.get("text_tokens")
        yield {
            "chain": d["chain"], "chain_status": c.get("status"), "draft": d["id"],
            "given": d["given"], "given_depth": given.get("depth"),
            "chosen": int(node is not None), "node": d.get("node"),
            "node_hidden": int(bool(node.get("hidden"))) if node else None,
            # taken down in public ("text", "image", "text image"); the words stay here, for research
            "node_redacted": " ".join(k for k in ("text", "image") if node.get(f"redact_{k}")) if node else None,
            "prompt": d.get("prompt"), "words": len((d.get("prompt") or "").split()),
            "text_tokens": tokens,
            "siglip_truncated": None if tokens is None else int(tokens > SIGLIP_TOKENS),
            "match": sc.get("match"), "similarity": sc.get("similarity"), "to_seed": sc.get("to_seed"),
            "scores_fake": int(bool(sc.get("fake"))) if sc else None,
            "drafts_made": node.get("drafts_made") if node else None,
            "seconds_spent": node.get("seconds_spent") if node else None,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(d["created_at"])),
            "generator": d.get("generator"), "scorer": d.get("scorer"),
            "participant": pseudonym(d["participant"], key),
            "consent_version": c_version,
            "consent_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(c_at)) if c_at else None,
        }


def write_csv(store, out, key: str) -> int:
    """Write research.csv to a text stream; returns the number of rows."""
    w = csv.DictWriter(out, COLUMNS)
    w.writeheader()
    n = 0
    for r in rows(store, key):
        w.writerow(r)
        n += 1
    return n


EVENT_COLUMNS = ["at", "participant", "chain", "node", "kind", "data"]


def write_events_csv(store, out, key: str) -> int:
    """events.csv: what left no image behind (given, skip, generate_failed, lease_expired, paused).
    No words. Participants are the same keyed hash as in research.csv."""
    w = csv.DictWriter(out, EVENT_COLUMNS)
    w.writeheader()
    n = 0
    for e in store.all_events():
        w.writerow({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(e["at"])),
                    "participant": pseudonym(e["participant"], key) if e["participant"] else None,
                    "chain": e["chain"], "node": e["node"], "kind": e["kind"],
                    "data": json.dumps(e["data"]) if e["data"] else None})
        n += 1
    return n


def write_bundle(store, dest: Path, key: str) -> Path:
    """The whole archive as one zip at dest (written beside it, then moved into place)."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".tmp")
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:   # PNGs do not compress further
            with tempfile.TemporaryDirectory() as td:
                db = Path(td) / "archive.db"
                store.backup(db)
                z.write(db, "archive.db")
            for cid, chain in store.export_json().items():
                z.writestr(f"chains/{cid}/chain.json", json.dumps(chain, indent=2, ensure_ascii=False))
            for base, name in ((store.chains_dir, "chains"), (store.drafts_dir, "drafts")):
                for p in sorted(base.rglob("*.png")):
                    z.write(p, Path(name) / p.relative_to(base))
            for name, write in (("research.csv", write_csv), ("events.csv", write_events_csv)):
                with z.open(name, "w") as f:
                    text = io.TextIOWrapper(f, encoding="utf-8", newline="")
                    write(store, text, key)
                    text.flush()
                    text.detach()
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return dest
