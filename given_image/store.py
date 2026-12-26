"""Storage for Ekphrasis Slide: one SQLite file plus the images, all under DATA_DIR.

    data/
      archive.db              # every record: chains, steps (nodes), drafts, who holds what
      chains/<chain_id>/nodes/<node_id>.png   # the image of each step
      drafts/<participant>/<draft_id>.png     # every image made, chosen or not
      thumbs/...              # smaller copies, made on demand (safe to delete)

Moving to a server: stop the app, copy the whole DATA_DIR folder, start the app there. SQLite is
part of Python, so there is nothing else to install or run. For a backup while it runs, use
`python server.py backup <file>` (a consistent copy of the database) and copy the image folders.

A chain is a tree of nodes. The seed is the root. Each participant submission is a child of the
node they were given. Usually a chain stays linear; it branches when two participants were given
the same node.

Every draft (try) is kept, linked to the image it was made from (chain, given) and, once one is
passed on, to the step it became (drafts.node). So the tries nobody chose stay in the record.

The Store hands out plain dicts in the same shape the JSON version did, so the rest of the app
does not depend on how they are stored. An older data folder of JSON files (chains/*/chain.json,
drafts/*/*.json, assignments.json) is imported into the database the first time it is opened.
"""
from __future__ import annotations

import json
import random
import struct
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS chains (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',          -- open | closed
  seed TEXT NOT NULL,                            -- the root node's id
  seed_private INTEGER NOT NULL DEFAULT 0,       -- 1: the seed image is never shown in public
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  extra TEXT                                     -- JSON: any other field
);
CREATE TABLE IF NOT EXISTS nodes (
  id TEXT PRIMARY KEY,
  chain TEXT NOT NULL REFERENCES chains(id),
  parent TEXT,                                   -- NULL for the seed
  depth INTEGER NOT NULL,
  kind TEXT NOT NULL,                            -- seed | submission
  prompt TEXT,                                   -- the words that made this image
  note TEXT,
  author TEXT,                                   -- participant id (anonymous)
  aspect_ratio TEXT,
  scores TEXT,                                   -- JSON from embed_score
  drafts_made INTEGER,
  seconds_spent INTEGER,
  hidden INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  extra TEXT
);
CREATE INDEX IF NOT EXISTS nodes_chain ON nodes(chain);
CREATE INDEX IF NOT EXISTS nodes_parent ON nodes(parent);
CREATE TABLE IF NOT EXISTS drafts (
  id TEXT PRIMARY KEY,
  participant TEXT NOT NULL,
  chain TEXT NOT NULL,
  given TEXT NOT NULL,                           -- the node it was made from
  prompt TEXT,
  aspect_ratio TEXT,
  scores TEXT,
  node TEXT,                                     -- the step it became, if passed on
  created_at REAL NOT NULL,
  extra TEXT
);
CREATE INDEX IF NOT EXISTS drafts_for ON drafts(participant, chain, given);
CREATE TABLE IF NOT EXISTS embeddings (          -- for the map: where the machine places each step
  node TEXT NOT NULL,
  kind TEXT NOT NULL,                            -- image | text (the words that made it)
  model TEXT NOT NULL,
  vec BLOB NOT NULL,                             -- float32, normalised
  PRIMARY KEY (node, kind, model)
);
CREATE TABLE IF NOT EXISTS assignments (
  participant TEXT PRIMARY KEY,
  chain TEXT NOT NULL,
  node TEXT NOT NULL,
  assigned_at REAL NOT NULL,
  expires REAL NOT NULL,
  drafts INTEGER NOT NULL DEFAULT 0,
  skipped TEXT                                   -- JSON list: the image refused before this one
);
CREATE TABLE IF NOT EXISTS consents (            -- who agreed to which version of the terms, when
  participant TEXT NOT NULL,
  version TEXT NOT NULL,
  at REAL NOT NULL,
  PRIMARY KEY (participant, version)
);
CREATE TABLE IF NOT EXISTS marks (               -- the curator's draft reading: one mark per branch end
  chain TEXT NOT NULL,
  end_node TEXT NOT NULL,                        -- the end of the branch (a node id)
  mark TEXT NOT NULL,                            -- keep | out (undecided: no row)
  at REAL NOT NULL,
  PRIMARY KEY (chain, end_node)
);
CREATE TABLE IF NOT EXISTS readings (            -- fixed readings: read-only copies of the kept marks
  id TEXT PRIMARY KEY,                           -- YYYY-MM-DD, -2, -3 for more on one day
  title TEXT,
  intro TEXT,
  fixed_at REAL NOT NULL,
  branches TEXT NOT NULL                         -- JSON [{chain, end}] in the order kept
);
CREATE TABLE IF NOT EXISTS events (              -- what leaves no step behind: given, skipped, failed,
  at REAL NOT NULL,                              -- let go, paused. For research only; never public.
  participant TEXT,                              -- No words: what was written and not sent is not kept.
  chain TEXT,
  node TEXT,
  kind TEXT NOT NULL,                            -- given | skip | generate_failed | lease_expired | paused
  data TEXT                                      -- small JSON: counts and kinds, never text
);
CREATE INDEX IF NOT EXISTS events_participant ON events(participant, kind, at);
CREATE TABLE IF NOT EXISTS hits (                -- recent requests per key (a hashed IP), for rate limits
  key TEXT NOT NULL,
  at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS hits_key ON hits(key, at);
CREATE INDEX IF NOT EXISTS hits_at ON hits(at);
CREATE TABLE IF NOT EXISTS daily (               -- generations counted per day, for the site-wide cap
  day TEXT PRIMARY KEY,                          -- YYYY-MM-DD, server local time
  generations INTEGER NOT NULL DEFAULT 0
);
"""

CHAIN_COLS = ("id", "title", "status", "seed", "seed_private", "created_at", "updated_at")
NODE_COLS = ("id", "parent", "depth", "kind", "prompt", "note", "author", "aspect_ratio",
             "scores", "drafts_made", "seconds_spent", "hidden", "created_at")
DRAFT_COLS = ("id", "participant", "chain", "given", "prompt", "aspect_ratio", "scores",
              "node", "created_at")
JSON_COLS = {"scores"}
BOOL_COLS = {"hidden", "seed_private"}


def now() -> float:
    return time.time()


def today() -> str:
    return time.strftime("%Y-%m-%d")   # server local time: set TZ=Europe/Berlin for a local midnight


def new_id(n: int = 10) -> str:
    return uuid.uuid4().hex[:n]


def _split(d: dict, cols: tuple[str, ...]) -> tuple[list, str | None]:
    """A dict to (column values, JSON of the rest)."""
    vals = []
    for c in cols:
        v = d.get(c)
        if c in JSON_COLS and v is not None:
            v = json.dumps(v, ensure_ascii=False)
        elif c in BOOL_COLS:
            v = 1 if v else 0
        vals.append(v)
    rest = {k: v for k, v in d.items() if k not in cols and k not in ("nodes", "chain")}
    return vals, (json.dumps(rest, ensure_ascii=False) if rest else None)


ALWAYS = {"id", "parent", "depth", "kind", "prompt", "created_at", "hidden", "title", "status",
          "seed", "chain", "given", "participant"}   # kept even when empty; other empty fields are left out


def _join(row: sqlite3.Row, cols: tuple[str, ...]) -> dict:
    """A row back to the dict the app uses."""
    d = {}
    for c in cols:
        v = row[c]
        if v is None and c not in ALWAYS:
            continue
        if c in JSON_COLS and v is not None:
            v = json.loads(v)
        elif c in BOOL_COLS:
            v = bool(v)
        d[c] = v
    if row["extra"]:
        d.update(json.loads(row["extra"]))
    return d


class Store:
    def __init__(self, root: Path, lease_minutes: float = 30,
                 max_drafts: int = 8, branch_on_conflict: bool = True,
                 daily_generations: int = 0, max_depth: int = 0, max_chain_days: float = 0):
        self.root = Path(root)
        self.chains_dir = self.root / "chains"
        self.drafts_dir = self.root / "drafts"
        self.db_path = self.root / "archive.db"
        self.chains_dir.mkdir(parents=True, exist_ok=True)
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        self.lease_seconds = lease_minutes * 60
        self.max_drafts = max_drafts
        self.branch_on_conflict = branch_on_conflict
        self.daily_generations = daily_generations   # 0: no site-wide cap
        self.max_depth = max_depth                   # 0: chains grow without end
        self.max_chain_days = max_chain_days         # 0: chains stay open until closed by hand
        self.lock = RLock()          # one writer at a time (reads need no lock)
        self._local = threading.local()
        with self.lock:   # executescript manages its own transaction
            self.db.executescript(SCHEMA)
            self.db.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        self._import_json_once()

    # ------------------------------------------------------------------ database
    @property
    def db(self) -> sqlite3.Connection:
        """One connection per thread (Flask serves each request on a thread)."""
        c = getattr(self._local, "db", None)
        if c is None:
            c = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")      # readers never wait for the writer
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA foreign_keys=ON")
            self._local.db = c
        return c

    @contextmanager
    def tx(self):
        """A write transaction: all of it or none of it."""
        with self.lock:
            db = self.db
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def backup(self, dest: Path) -> None:
        """A consistent copy of the database, safe while the app is running."""
        out = sqlite3.connect(dest)
        with out:
            self.db.backup(out)
        out.close()

    # ------------------------------------------------------------------ chains
    def node_image(self, cid: str, nid: str) -> Path:
        return self.chains_dir / cid / "nodes" / f"{nid}.png"

    def _chain_from(self, row: sqlite3.Row, node_rows) -> dict:
        chain = _join(row, CHAIN_COLS)
        chain["nodes"] = {}
        for r in node_rows:
            n = _join(r, NODE_COLS)
            chain["nodes"][n["id"]] = n
        return chain

    def load_chain(self, cid: str) -> dict | None:
        row = self.db.execute("SELECT * FROM chains WHERE id = ?", (cid,)).fetchone()
        if not row:
            return None
        nodes = self.db.execute("SELECT * FROM nodes WHERE chain = ? ORDER BY created_at", (cid,)).fetchall()
        return self._chain_from(row, nodes)

    def save_chain(self, chain: dict) -> None:
        """Write a chain and all its nodes (nodes are never deleted, only hidden)."""
        chain["updated_at"] = now()
        with self.tx() as db:
            self._write_chain(db, chain)

    def _write_chain(self, db: sqlite3.Connection, chain: dict) -> None:
        vals, extra = _split(chain, CHAIN_COLS)
        db.execute(f"INSERT OR REPLACE INTO chains ({', '.join(CHAIN_COLS)}, extra) "
                   f"VALUES ({', '.join('?' * (len(CHAIN_COLS) + 1))})", (*vals, extra))
        rows = []
        for n in chain["nodes"].values():
            nv, ne = _split(n, NODE_COLS)
            rows.append((*nv, chain["id"], ne))
        db.executemany(f"INSERT OR REPLACE INTO nodes ({', '.join(NODE_COLS)}, chain, extra) "
                       f"VALUES ({', '.join('?' * (len(NODE_COLS) + 2))})", rows)

    def all_chains(self, status: str | None = None) -> list[dict]:
        """Every chain with its nodes; with status ("open"), only those (giving out an image reads
        only the open ones: most of a long run's archive is closed)."""
        where, args = ("WHERE status = ?", (status,)) if status else ("", ())
        rows = self.db.execute(f"SELECT * FROM chains {where} ORDER BY created_at", args).fetchall()
        by_chain: dict[str, list] = {}
        for r in self.db.execute(f"SELECT * FROM nodes WHERE chain IN (SELECT id FROM chains {where}) "
                                 "ORDER BY created_at", args):
            by_chain.setdefault(r["chain"], []).append(r)
        return [self._chain_from(r, by_chain.get(r["id"], [])) for r in rows]

    def last_change(self) -> float:
        """When a chain last started, grew, closed, reopened or was edited."""
        return self.db.execute("SELECT MAX(updated_at) FROM chains").fetchone()[0] or 0

    def closed_steps_of(self, pid: str) -> list[dict]:
        """[{chain, step}]: the closed chains this participant wrote in, the last closed first, with
        their latest step there that is still visible."""
        out = []
        for r in self.db.execute("SELECT DISTINCT n.chain FROM nodes n JOIN chains c ON c.id = n.chain "
                                 "WHERE n.author = ? AND c.status = 'closed'", (pid,)).fetchall():
            chain = self.load_chain(r["chain"])
            mine = [n for n in self.visible_nodes(chain).values() if n.get("author") == pid]
            if mine:
                step = max(mine, key=lambda n: n["created_at"])
                out.append((chain.get("closed_at") or 0, {"chain": chain["id"], "step": step["id"]}))
        return [x for _, x in sorted(out, key=lambda o: o[0], reverse=True)]

    def chain_versions(self) -> dict[str, float]:
        """{chain id: updated_at}: cheap, for caches that rebuild only what changed."""
        return {r["id"]: r["updated_at"] for r in self.db.execute("SELECT id, updated_at FROM chains")}

    def create_chain(self, title: str, seed_png: bytes, note: str = "", private: bool = False) -> dict:
        cid, nid = new_id(8), new_id()
        img = self.node_image(cid, nid)
        img.parent.mkdir(parents=True, exist_ok=True)
        img.write_bytes(seed_png)
        t = now()
        chain = {
            "id": cid, "title": title or f"Chain {cid}", "status": "open",
            "created_at": t, "seed": nid, "seed_private": bool(private),
            "nodes": {nid: {"id": nid, "parent": None, "depth": 0, "kind": "seed",
                            "prompt": None, "note": note, "created_at": t, "hidden": False}},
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
        kids: dict[str | None, list[str]] = {}
        for n in chain["nodes"].values():
            kids.setdefault(n["parent"], []).append(n["id"])
        out, stack = {}, [chain["seed"]]
        while stack:
            n = chain["nodes"][stack.pop()]
            if n["hidden"]:
                continue
            out[n["id"]] = n
            stack.extend(kids.get(n["id"], []))
        return out

    def _due(self, chain: dict) -> str | None:
        """Why an open chain should close now: "days" (open long enough) or "depth" (every
        visible end has reached max_depth). None if it stays open."""
        if chain["status"] != "open":
            return None
        if self.max_chain_days and now() - chain["created_at"] >= self.max_chain_days * 86400:
            return "days"
        ends = self.leaves(chain) if self.max_depth else []
        if ends and all(n["depth"] >= self.max_depth for n in ends):
            return "depth"
        return None

    def _close_if_due(self, db, chain: dict) -> bool:
        """Close the chain (inside the caller's transaction) if it is due. A closed chain is public.
        It waits for whoever holds an image from it, so nobody loses what they are writing."""
        why = self._due(chain)
        if why and chain["id"] in {x["chain"] for x in self.assignments().values()}:
            return False
        if why:
            chain.update(status="closed", closed_at=now(), closed_by=why, updated_at=now())
            self._write_chain(db, chain)
        return bool(why)

    def close_due(self) -> int:
        """Close every open chain that is due, also when nobody comes to be given an image."""
        with self.tx() as db:
            return sum([self._close_if_due(db, chain) for chain in self.all_chains("open")])

    def close_all(self) -> int:
        """The end of the run: close every open chain and release every image held. Returns how many
        chains were closed."""
        n = 0
        with self.tx() as db:
            for chain in self.all_chains("open"):
                if chain["status"] == "open":
                    chain.update(status="closed", closed_at=now(), closed_by="all", updated_at=now())
                    self._write_chain(db, chain)
                    n += 1
            db.execute("DELETE FROM assignments")
        return n

    def leaves(self, chain: dict) -> list[dict]:
        vis = self.visible_nodes(chain)
        has_child = {n["parent"] for n in vis.values()}
        return [n for n in vis.values() if n["id"] not in has_child]

    # ------------------------------------------------------------ assignments
    @staticmethod
    def _assignment(r: sqlite3.Row) -> dict:
        return {"chain": r["chain"], "node": r["node"], "assigned_at": r["assigned_at"],
                "expires": r["expires"], "drafts": r["drafts"],
                "skipped": json.loads(r["skipped"] or "[]")}

    def assignments(self) -> dict:
        rows = self.db.execute("SELECT * FROM assignments WHERE expires > ?", (now(),))
        return {r["participant"]: self._assignment(r) for r in rows}

    def _put_assignment(self, db, pid: str, x: dict) -> None:
        db.execute("INSERT OR REPLACE INTO assignments VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (pid, x["chain"], x["node"], x["assigned_at"], x["expires"], x["drafts"],
                    json.dumps(x.get("skipped", []))))

    def release(self, pid: str) -> None:
        with self.tx() as db:
            db.execute("DELETE FROM assignments WHERE participant = ?", (pid,))

    def clear_assignments(self) -> None:
        with self.tx() as db:
            db.execute("DELETE FROM assignments")

    def _still_valid(self, x: dict) -> bool:
        chain = self.load_chain(x["chain"])
        return bool(chain and chain["status"] == "open"
                    and x["node"] in self.visible_nodes(chain)
                    and not chain["nodes"][x["node"]].get("redact_image"))

    def given_for(self, pid: str, skip: bool = False) -> dict | None:
        """Return the participant's current assignment, creating one if needed.

        Picks the open chain end that has waited longest, so stalled chains
        get picked up first. Nobody is given an image they made themselves
        or one they skipped. If every end is already held by someone else,
        hand one out anyway (the chain then branches), unless branching is off.

        skip: refuse the image held, once; the next one stays until it is passed on (or let go).
        With nothing else to give, the image held stays too, and the refusal is not used up.
        """
        with self.tx() as db:
            for r in db.execute("SELECT * FROM assignments WHERE expires <= ?", (now(),)).fetchall():
                x = self._assignment(r)   # let go: nothing passed on within the lease. Noticed only
                # when someone is next given an image, so the event's time is late; expired_at is not
                self._event(db, r["participant"], x, "lease_expired",
                            {"drafts": x.get("drafts", 0), "expired_at": round(r["expires"], 3)})
            db.execute("DELETE FROM assignments WHERE expires <= ?", (now(),))
            a = self.assignments()
            mine = a.get(pid)
            skipped = list(mine.get("skipped", [])) if mine else []
            valid = bool(mine) and self._still_valid(mine)
            skip = skip and valid   # an image that is gone is replaced, not refused
            if skip and skipped:
                return mine
            if valid and not skip:
                if self.day_left() == 0 and not self._made_for(pid, mine):
                    # the day is used up and nothing was made for it yet: free the end for others
                    db.execute("DELETE FROM assignments WHERE participant = ?", (pid,))
                    self._event_paused(db, pid, mine)
                    return None
                return mine
            if skip:
                skipped.append(mine["node"])

            held = {(x["chain"], x["node"]) for p, x in a.items() if p != pid}
            if self._paused(len([p for p in a if p != pid])):
                if skip:
                    return mine
                db.execute("DELETE FROM assignments WHERE participant = ?", (pid,))
                self._event_paused(db, pid, None)
                return None
            candidates = []
            for chain in self.all_chains("open"):
                if self._close_if_due(db, chain) or self._due(chain):
                    continue   # due but still held: it closes soon, nobody new is given an image from it
                for leaf in self.leaves(chain):
                    if leaf.get("author") == pid or leaf["id"] in skipped or leaf.get("redact_image"):
                        continue   # a redacted image cannot be given: nobody may see it
                    if self.max_depth and leaf["depth"] >= self.max_depth:
                        continue   # this end is as deep as a chain goes
                    candidates.append((chain["id"], leaf))
            free = [c for c in candidates if (c[0], c[1]["id"]) not in held]
            pool = free or (candidates if self.branch_on_conflict else [])
            if not pool:
                if skip:
                    return mine
                db.execute("DELETE FROM assignments WHERE participant = ?", (pid,))
                return None

            if skip:
                self._event(db, pid, mine, "skip", {"drafts": mine.get("drafts", 0)})
            random.shuffle(pool)  # tie-break between equally old ends
            cid, leaf = min(pool, key=lambda c: c[1]["created_at"])
            x = {"chain": cid, "node": leaf["id"], "assigned_at": now(),
                 "expires": now() + self.lease_seconds, "drafts": 0,
                 "skipped": skipped}
            self._put_assignment(db, pid, x)
            # branch: the end was already held by someone else, so passing it on splits the chain
            self._event(db, pid, x, "given", {"branch": (cid, leaf["id"]) in held, "depth": leaf["depth"]})
            return x

    # ------------------------------------------------------------ events (research only)
    @staticmethod
    def _event(db, pid: str | None, x: dict | None, kind: str, data: dict | None = None) -> None:
        db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
                   (now(), pid, x and x.get("chain"), x and x.get("node"), kind,
                    json.dumps(data) if data else None))

    def _event_paused(self, db, pid: str, x: dict | None) -> None:
        # the page asks again and again while paused: once an hour per participant is enough
        if not db.execute("SELECT 1 FROM events WHERE participant = ? AND kind = 'paused' AND at > ?",
                          (pid, now() - 3600)).fetchone():
            self._event(db, pid, x, "paused", {"released": True} if x else None)

    def event(self, pid: str, x: dict | None, kind: str, data: dict | None = None) -> None:
        with self.tx() as db:
            self._event(db, pid, x, kind, data)

    def all_events(self) -> list[dict]:
        return [{**dict(r), "data": json.loads(r["data"]) if r["data"] else None}
                for r in self.db.execute("SELECT * FROM events ORDER BY at, rowid")]

    def _made_for(self, pid: str, x: dict) -> bool:
        return self.db.execute("SELECT 1 FROM drafts WHERE participant = ? AND chain = ? AND given = ? LIMIT 1",
                               (pid, x["chain"], x["node"])).fetchone() is not None

    def _paused(self, held: int) -> bool:
        """No new image is given while today's images left would not cover one more try for each
        image already held (so nobody writes and then meets the day's end)."""
        left = self.day_left()
        return left is not None and left <= held

    def paused(self) -> bool:
        """For the page: is giving out images paused for today?"""
        return self._paused(len(self.assignments()))

    def touch(self, pid: str) -> dict | None:
        """Extend the lease while the participant's page is open. Not once the chain is due: it waits
        for them, but not for a page somebody left open."""
        with self.tx() as db:
            r = db.execute("SELECT * FROM assignments WHERE participant = ? AND expires > ?",
                           (pid, now())).fetchone()
            if not r:
                return None
            x = self._assignment(r)
            chain = self.load_chain(x["chain"])
            if not (chain and self._due(chain)):
                x["expires"] = now() + self.lease_seconds
                self._put_assignment(db, pid, x)
            return x

    def take_draft(self, pid: str) -> tuple[dict | None, str]:
        """Count one generation before it is made, for this image and for today.
        Returns (assignment, "") or (None, why): why is "lease", "image" or "day".
        Check and count in one transaction, so parallel requests cannot pass a cap together."""
        with self.tx() as db:
            r = db.execute("SELECT * FROM assignments WHERE participant = ? AND expires > ?",
                           (pid, now())).fetchone()
            if not r:
                return None, "lease"
            if r["drafts"] >= self.max_drafts:
                return None, "image"
            day = today()
            if self.daily_generations and self.generations_on(day) >= self.daily_generations:
                return None, "day"
            db.execute("INSERT INTO daily VALUES (?, 1) "
                       "ON CONFLICT(day) DO UPDATE SET generations = generations + 1", (day,))
            x = self._assignment(r)
            x["drafts"] += 1
            x["expires"] = now() + self.lease_seconds
            self._put_assignment(db, pid, x)
            return x, ""

    def refund_draft(self, pid: str) -> None:
        """Give back a generation counted by take_draft that did not produce an image."""
        with self.tx() as db:
            db.execute("UPDATE assignments SET drafts = drafts - 1 WHERE participant = ? AND drafts > 0",
                       (pid,))
            # shortcut: a failure that crosses midnight is given back to the new day; one slot, rare
            db.execute("UPDATE daily SET generations = generations - 1 WHERE day = ? AND generations > 0",
                       (today(),))

    def agree(self, pid: str, version: str) -> None:
        """Record that pid agreed to this version (the first time counts)."""
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO consents VALUES (?, ?, ?)", (pid, version, now()))

    def agreed(self, pid: str, version: str) -> bool:
        return self.db.execute("SELECT 1 FROM consents WHERE participant = ? AND version = ?",
                               (pid, version)).fetchone() is not None

    def all_consents(self) -> dict[str, list[tuple[float, str]]]:
        """{participant: [(at, version), ...] oldest first}, for the research export."""
        out: dict[str, list] = {}
        for r in self.db.execute("SELECT * FROM consents ORDER BY at"):
            out.setdefault(r["participant"], []).append((r["at"], r["version"]))
        return out

    # ------------------------------------------------------------ curation
    def set_mark(self, cid: str, end: str, mark: str | None) -> None:
        """keep | out, or None: undecided (the row goes)."""
        with self.tx() as db:
            if mark is None:
                db.execute("DELETE FROM marks WHERE chain = ? AND end_node = ?", (cid, end))
            else:
                db.execute("INSERT OR REPLACE INTO marks VALUES (?, ?, ?, ?)", (cid, end, mark, now()))

    def marks(self) -> dict[str, dict[str, str]]:
        out: dict[str, dict] = {}
        for r in self.db.execute("SELECT chain, end_node, mark FROM marks ORDER BY at"):
            out.setdefault(r["chain"], {})[r["end_node"]] = r["mark"]
        return out

    def draft_reading(self) -> dict:
        meta = dict(self.db.execute(
            "SELECT key, value FROM meta WHERE key IN ('reading_title', 'reading_intro')").fetchall())
        return {"title": meta.get("reading_title") or "", "intro": meta.get("reading_intro") or "",
                "marks": self.marks()}

    def set_draft_text(self, title: str | None, intro: str | None) -> None:
        with self.tx() as db:
            for k, v in (("reading_title", title), ("reading_intro", intro)):
                if v is not None:
                    db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (k, v))

    def fix_reading(self) -> str | None:
        """Copy the kept branches into a new read-only reading; the draft stays. None: nothing kept."""
        with self.tx() as db:
            kept = [{"chain": r["chain"], "end": r["end_node"]} for r in
                    db.execute("SELECT chain, end_node FROM marks WHERE mark = 'keep' ORDER BY at")]
            if not kept:
                return None
            d, n = today(), 1
            rid = d
            while db.execute("SELECT 1 FROM readings WHERE id = ?", (rid,)).fetchone():
                n += 1
                rid = f"{d}-{n}"
            meta = dict(db.execute(
                "SELECT key, value FROM meta WHERE key IN ('reading_title', 'reading_intro')").fetchall())
            db.execute("INSERT INTO readings VALUES (?, ?, ?, ?, ?)",
                       (rid, meta.get("reading_title") or "", meta.get("reading_intro") or "", now(),
                        json.dumps(kept)))
        return rid

    def readings(self) -> list[dict]:
        """Fixed readings, newest first."""
        return [{"id": r["id"], "title": r["title"], "intro": r["intro"], "fixed_at": r["fixed_at"],
                 "branches": json.loads(r["branches"])}
                for r in self.db.execute("SELECT * FROM readings ORDER BY fixed_at DESC, rowid DESC")]

    def reading(self, rid: str) -> dict | None:
        return next((r for r in self.readings() if r["id"] == rid), None)

    def hit(self, key: str, limit: int, window: float) -> bool:
        """Count one request for key; False (and not counted) if key already made limit requests
        within the last window seconds. Older hits of every key are dropped on the way."""
        with self.tx() as db:
            db.execute("DELETE FROM hits WHERE at < ?", (now() - window,))
            n = db.execute("SELECT COUNT(*) FROM hits WHERE key = ?", (key,)).fetchone()[0]
            if n >= limit:
                return False
            db.execute("INSERT INTO hits VALUES (?, ?)", (key, now()))
            return True

    def day_left(self) -> int | None:
        """Generations still free today on the whole site; None when there is no daily cap."""
        if not self.daily_generations:
            return None
        return max(0, self.daily_generations - self.generations_on(today()))

    def generations_on(self, day: str) -> int:
        r = self.db.execute("SELECT generations FROM daily WHERE day = ?", (day,)).fetchone()
        return r[0] if r else 0

    # ----------------------------------------------------------------- drafts
    def draft_image(self, pid: str, did: str) -> Path:
        return self.drafts_dir / pid / f"{did}.png"

    def save_draft(self, pid: str, x: dict, png: bytes, info: dict) -> str:
        did = new_id(12)
        img = self.draft_image(pid, did)
        img.parent.mkdir(parents=True, exist_ok=True)
        img.write_bytes(png)
        d = {**info, "id": did, "participant": pid, "chain": x["chain"], "given": x["node"],
             "created_at": now()}
        self._insert_draft(d)
        return did

    def _insert_draft(self, d: dict, db=None) -> None:
        vals, extra = _split(d, DRAFT_COLS)
        sql = (f"INSERT OR REPLACE INTO drafts ({', '.join(DRAFT_COLS)}, extra) "
               f"VALUES ({', '.join('?' * (len(DRAFT_COLS) + 1))})")
        if db is not None:
            db.execute(sql, (*vals, extra))
        else:
            with self.tx() as db2:
                db2.execute(sql, (*vals, extra))

    def _draft(self, r: sqlite3.Row) -> dict:
        d = _join(r, DRAFT_COLS)
        # the extra JSON may repeat these; the columns win
        d["chain"], d["given"] = r["chain"], r["given"]
        return d

    def drafts_for(self, pid: str, x: dict) -> list[dict]:
        """This participant's drafts for the image they hold, newest first."""
        rows = self.db.execute(
            "SELECT * FROM drafts WHERE participant = ? AND chain = ? AND given = ? "
            "ORDER BY created_at DESC", (pid, x["chain"], x["node"]))
        return [self._draft(r) for r in rows]

    def all_drafts(self) -> list[dict]:
        """Every image made, oldest first (for the research export)."""
        return [self._draft(r) for r in self.db.execute("SELECT * FROM drafts ORDER BY created_at")]

    def tries_of(self, node: dict) -> list[dict]:
        """Every image its author made for the same given image, the chosen one included."""
        if not node.get("author") or not node.get("parent"):
            return []
        rows = self.db.execute(
            "SELECT * FROM drafts WHERE participant = ? AND given = ? ORDER BY created_at",
            (node["author"], node["parent"]))
        return [self._draft(r) for r in rows]

    # ----------------------------------------------------------------- submit
    def submit(self, pid: str, did: str) -> tuple[dict, dict]:
        with self.tx() as db:
            r = db.execute("SELECT * FROM assignments WHERE participant = ? AND expires > ?",
                           (pid, now())).fetchone()
            if not r:
                raise ValueError("Your image was released. Please start again.")
            x = self._assignment(r)
            dr = db.execute("SELECT * FROM drafts WHERE id = ? AND participant = ?", (did, pid)).fetchone()
            img = self.draft_image(pid, did)
            if not dr or not img.exists():
                raise ValueError("Draft not found.")
            info = self._draft(dr)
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
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(img.read_bytes())
            node = {
                "id": nid, "parent": parent["id"], "depth": parent["depth"] + 1,
                "kind": "submission", "prompt": info["prompt"],
                "aspect_ratio": info.get("aspect_ratio"),
                "scores": info.get("scores"),
                "author": pid, "drafts_made": x["drafts"],
                "seconds_spent": round(now() - x["assigned_at"]),
                "created_at": now(), "hidden": False,
            }
            chain["nodes"][nid] = node
            chain["updated_at"] = now()
            self._write_chain(db, chain)
            db.execute("UPDATE drafts SET node = ? WHERE id = ?", (nid, did))
            db.execute("DELETE FROM assignments WHERE participant = ?", (pid,))
            self._close_if_due(db, chain)
            return chain, node

    # ------------------------------------------------------------- embeddings
    def put_embeddings(self, model: str, rows: list[tuple[str, str, list[float]]]) -> None:
        """rows: (node id, "image" | "text", vector)."""
        with self.tx() as db:
            db.executemany("INSERT OR REPLACE INTO embeddings VALUES (?, ?, ?, ?)",
                           [(n, k, model, struct.pack(f"<{len(v)}f", *v)) for n, k, v in rows])

    def embeddings(self, model: str) -> dict[tuple[str, str], bytes]:
        """{(node id, kind): float32 bytes} for one model."""
        rows = self.db.execute("SELECT node, kind, vec FROM embeddings WHERE model = ?", (model,))
        return {(r["node"], r["kind"]): r["vec"] for r in rows}

    def embedding_count(self, model: str) -> int:
        return self.db.execute("SELECT COUNT(*) FROM embeddings WHERE model = ?", (model,)).fetchone()[0]

    def nodes_without_embedding(self, model: str) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT n.id, n.chain, n.prompt FROM nodes n WHERE NOT EXISTS "
            "(SELECT 1 FROM embeddings e WHERE e.node = n.id AND e.kind = 'image' AND e.model = ?) "
            "ORDER BY n.created_at", (model,)).fetchall()

    # ------------------------------------------------------- export, import
    def export_json(self) -> dict[str, dict]:
        """{chain id: chain dict}: what a readable archive (chain.json per chain) is made from."""
        return {c["id"]: c for c in self.all_chains()}

    def _import_json_once(self) -> None:
        """Bring an older folder of JSON files into the database (only into an empty one)."""
        if self.db.execute("SELECT 1 FROM chains LIMIT 1").fetchone():
            return
        files = sorted(self.chains_dir.glob("*/chain.json"))
        if not files:
            return
        with self.tx() as db:
            for f in files:
                chain = json.loads(f.read_text())
                chain.setdefault("updated_at", chain.get("created_at", now()))
                self._write_chain(db, chain)
            for f in self.drafts_dir.glob("*/*.json"):
                d = json.loads(f.read_text())
                d.setdefault("participant", f.parent.name)
                if "chain" in d and "given" in d and "id" in d:
                    self._insert_draft(d, db)
            ap = self.root / "assignments.json"
            if ap.exists():
                for pid, x in json.loads(ap.read_text()).items():
                    if x.get("expires", 0) > now():
                        self._put_assignment(db, pid, x)
        for f in files:   # the database is the record now; keep the old files, renamed
            f.rename(f.with_name("chain.imported.json"))
