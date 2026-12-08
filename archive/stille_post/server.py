"""Stille-Post (telephone game) central server.

Roles
-----
* /            -> admin dashboard (start/advance game, see status)
* /play        -> player UI (group selector, source image, generate, submit)
* /api/...     -> JSON + image endpoints

Concept tracking
----------------
Each "concept" is a chain of images that originated from one group's seed image.
In round R, group G works on concept (G - R + 1) mod N -- i.e. the concept that
group G receives in round R was started by group (G - R + 1) mod N.

A game's data lives at:
    games/<game_id>/
        meta.json
        concepts/concept_<X>/
            r0_origin.png            # the initial seed
            r<R>_group<Y>.png        # what group Y produced in round R
            r<R>_group<Y>.json       # prompt + draft history + timing
        drafts/r<R>/group<Y>/draft_<uuid>.png   # transient pre-submit gens
"""
from __future__ import annotations

import io
import json
import shutil
import string
import time
import uuid
from datetime import datetime
from pathlib import Path
from threading import Lock

from dotenv import load_dotenv
from flask import (Flask, abort, jsonify, render_template, request,
                   send_file, send_from_directory)
from PIL import Image

import stability

ROOT = Path(__file__).resolve().parent
for env_path in (ROOT / ".env", ROOT.parent / ".env", ROOT.parent.parent / ".env"):
    if env_path.exists():
        load_dotenv(env_path)
        break

GAMES_DIR = ROOT / "games"
INITIAL_DIR = ROOT / "initial"
GAMES_DIR.mkdir(exist_ok=True)

MAX_GROUPS = 8
GROUP_NAMES = list(string.ascii_uppercase)[:MAX_GROUPS]  # A..H

app = Flask(__name__, static_folder="static", template_folder="templates")
state_lock = Lock()


# ---------------------------------------------------------------------------
# Concept-routing math
# ---------------------------------------------------------------------------
def concept_for(group_idx: int, round_num: int, num_groups: int) -> int:
    """Index of the concept that `group_idx` works on in `round_num` (1-based)."""
    return (group_idx - (round_num - 1)) % num_groups


def source_for(group_idx: int, round_num: int, num_groups: int):
    """(concept_idx, prior_round) describing the image this group should see this round.
    prior_round = 0 means the original seed image."""
    c = concept_for(group_idx, round_num, num_groups)
    return c, round_num - 1  # 0 => seed origin


# ---------------------------------------------------------------------------
# Game persistence
# ---------------------------------------------------------------------------
class Game:
    """Thin wrapper around the on-disk meta.json."""

    def __init__(self, game_id: str):
        self.id = game_id
        self.dir = GAMES_DIR / game_id
        self.meta_path = self.dir / "meta.json"
        with self.meta_path.open() as f:
            self.meta = json.load(f)

    @property
    def num_groups(self) -> int:
        return self.meta["num_groups"]

    @property
    def groups(self) -> list[str]:
        return self.meta["groups"]

    @property
    def current_round(self) -> int:
        return self.meta["current_round"]

    def save(self):
        with self.meta_path.open("w") as f:
            json.dump(self.meta, f, indent=2)

    # ---- paths ----
    def concept_dir(self, concept_idx: int) -> Path:
        d = self.dir / "concepts" / f"concept_{self.groups[concept_idx]}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def submission_path(self, concept_idx: int, round_num: int, group_idx: int) -> Path:
        return self.concept_dir(concept_idx) / f"r{round_num}_group{self.groups[group_idx]}.png"

    def submission_meta_path(self, concept_idx: int, round_num: int, group_idx: int) -> Path:
        return self.concept_dir(concept_idx) / f"r{round_num}_group{self.groups[group_idx]}.json"

    def origin_path(self, concept_idx: int) -> Path:
        return self.concept_dir(concept_idx) / "r0_origin.png"

    def draft_dir(self, round_num: int, group_idx: int) -> Path:
        d = self.dir / "drafts" / f"r{round_num}" / f"group{self.groups[group_idx]}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ---- source lookup ----
    def source_image_path(self, group_idx: int) -> Path:
        c, prior = source_for(group_idx, self.current_round, self.num_groups)
        if prior == 0:
            return self.origin_path(c)
        # prior round's submission for this concept came from a different group
        prior_group = (c + prior - 1) % self.num_groups
        return self.submission_path(c, prior, prior_group)

    # ---- submissions state ----
    def has_submitted(self, group_idx: int, round_num: int | None = None) -> bool:
        r = round_num or self.current_round
        return self.meta["submissions"].get(str(r), {}).get(self.groups[group_idx], False)

    def mark_submitted(self, group_idx: int):
        r = str(self.current_round)
        self.meta["submissions"].setdefault(r, {})
        self.meta["submissions"][r][self.groups[group_idx]] = True
        self.save()

    def all_submitted(self) -> bool:
        r = str(self.current_round)
        subs = self.meta["submissions"].get(r, {})
        return all(subs.get(g, False) for g in self.groups)

    def advance(self):
        self.meta["current_round"] += 1
        self.meta["submissions"].setdefault(str(self.current_round), {})
        self.save()


def _active_game_id() -> str | None:
    pointer = GAMES_DIR / "active.txt"
    return pointer.read_text().strip() if pointer.exists() else None


def _set_active(game_id: str | None):
    pointer = GAMES_DIR / "active.txt"
    if game_id is None:
        if pointer.exists():
            pointer.unlink()
    else:
        pointer.write_text(game_id)


def _load_active() -> Game | None:
    gid = _active_game_id()
    if not gid:
        return None
    if not (GAMES_DIR / gid / "meta.json").exists():
        return None
    return Game(gid)


def _find_seed(letter: str) -> Path:
    """Find an initial image for the given group letter. Accepts PNG, JPG, JPEG."""
    for ext in ("png", "jpg", "jpeg", "PNG", "JPG", "JPEG"):
        p = INITIAL_DIR / f"{letter}.{ext}"
        if p.exists():
            return p
    # Fall back to any image in the folder
    for ext in ("png", "jpg", "jpeg"):
        candidates = list(INITIAL_DIR.glob(f"*.{ext}"))
        if candidates:
            return candidates[0]
    raise RuntimeError(
        f"No initial image found in {INITIAL_DIR}. "
        f"Add A.png (or A.jpg) for each group."
    )


def _new_game(num_groups: int) -> Game:
    if num_groups < 2 or num_groups > MAX_GROUPS:
        raise ValueError(f"num_groups must be 2..{MAX_GROUPS}")

    groups = GROUP_NAMES[:num_groups]
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    gid = f"{timestamp}_{num_groups}groups_{uuid.uuid4().hex[:6]}"
    gdir = GAMES_DIR / gid
    gdir.mkdir(parents=True)

    meta = {
        "id": gid,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "num_groups": num_groups,
        "groups": groups,
        "current_round": 1,
        "submissions": {"1": {g: False for g in groups}},
    }
    (gdir / "meta.json").write_text(json.dumps(meta, indent=2))

    # Seed each concept — convert to PNG for consistency regardless of source format
    for g in groups:
        seed = _find_seed(g)
        cdir = gdir / "concepts" / f"concept_{g}"
        cdir.mkdir(parents=True)
        Image.open(seed).convert("RGB").save(cdir / "r0_origin.png")

    _set_active(gid)
    return Game(gid)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.route("/")
def admin_page():
    return render_template("admin.html")


@app.route("/play")
def player_page():
    return render_template("player.html")


@app.route("/results")
def results_page():
    return render_template("results.html")


# ---------------------------------------------------------------------------
# Admin API
# ---------------------------------------------------------------------------
@app.post("/api/game/new")
def api_new_game():
    data = request.get_json(force=True) or {}
    n = int(data.get("num_groups", 4))
    with state_lock:
        g = _new_game(n)
    return jsonify(_state(g))


@app.post("/api/game/advance")
def api_advance():
    with state_lock:
        g = _load_active()
        if not g:
            abort(400, "No active game")
        g.advance()
        return jsonify(_state(g))


@app.post("/api/game/end")
def api_end():
    with state_lock:
        _set_active(None)
    return jsonify({"ok": True})


@app.get("/api/games")
def api_list_games():
    """Return all games on disk, newest first."""
    active_id = _active_game_id()
    games = []
    for d in sorted(GAMES_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        meta_file = d / "meta.json"
        if not meta_file.exists():
            continue
        meta = json.loads(meta_file.read_text())
        # Count how many rounds have at least one submission
        rounds_with_data = sum(
            1 for r, subs in meta.get("submissions", {}).items()
            if any(subs.values())
        )
        games.append({
            "id": d.name,
            "started_at": meta.get("started_at", ""),
            "num_groups": meta.get("num_groups"),
            "groups": meta.get("groups", []),
            "current_round": meta.get("current_round", 1),
            "rounds_with_data": rounds_with_data,
            "is_active": d.name == active_id,
        })
    return jsonify({"games": games})


@app.post("/api/game/activate")
def api_activate():
    data = request.get_json(force=True) or {}
    game_id = (data.get("game_id") or "").strip()
    if not game_id or not (GAMES_DIR / game_id / "meta.json").exists():
        abort(400, "Unknown game")
    with state_lock:
        _set_active(game_id)
    g = _load_active()
    return jsonify(_state(g))


@app.get("/api/game/state")
def api_state():
    g = _load_active()
    if not g:
        return jsonify({"active": False})
    return jsonify(_state(g))


def _state(g: Game) -> dict:
    submissions = g.meta["submissions"].get(str(g.current_round), {})
    return {
        "active": True,
        "id": g.id,
        "num_groups": g.num_groups,
        "groups": g.groups,
        "current_round": g.current_round,
        "submissions_this_round": submissions,
        "all_submitted": g.all_submitted(),
        "concept_routing": [
            {
                "group": g.groups[i],
                "concept_origin_group": g.groups[concept_for(i, g.current_round, g.num_groups)],
            }
            for i in range(g.num_groups)
        ],
        "history": _history(g),
    }


def _history(g: Game) -> dict:
    """For each concept, list every submitted round in order."""
    out = {}
    for ci, name in enumerate(g.groups):
        chain = [{"round": 0, "group": name, "kind": "origin",
                  "url": f"/api/image/concept/{name}/origin"}]
        for r in range(1, g.current_round + 1):
            grp_idx = (ci + r - 1) % g.num_groups
            if g.has_submitted(grp_idx, r):
                chain.append({
                    "round": r,
                    "group": g.groups[grp_idx],
                    "kind": "submission",
                    "url": f"/api/image/concept/{name}/r{r}",
                })
        out[name] = chain
    return out


# ---------------------------------------------------------------------------
# Player API
# ---------------------------------------------------------------------------
@app.get("/api/player/source")
def api_player_source():
    group = request.args.get("group", "").upper()
    g = _load_active()
    if not g:
        abort(404, "No active game")
    if group not in g.groups:
        abort(400, f"Unknown group {group}")
    gi = g.groups.index(group)
    return send_file(g.source_image_path(gi), mimetype="image/png")


@app.post("/api/player/generate")
def api_player_generate():
    data = request.get_json(force=True) or {}
    group = (data.get("group") or "").upper()
    prompt = (data.get("prompt") or "").strip()
    aspect_ratio = data.get("aspect_ratio") or "1:1"

    g = _load_active()
    if not g:
        abort(400, "No active game")
    if group not in g.groups:
        abort(400, f"Unknown group {group}")
    if not prompt:
        abort(400, "Empty prompt")
    gi = g.groups.index(group)
    if g.has_submitted(gi):
        abort(400, "Already submitted this round")

    print(f"[generate] round={g.current_round} group={group} prompt={prompt!r}")
    try:
        out_bytes = stability.text_to_image(prompt, aspect_ratio=aspect_ratio)
    except Exception as e:
        print(f"[generate] FAILED: {e}")
        abort(502, str(e))

    draft_id = uuid.uuid4().hex[:12]
    ddir = g.draft_dir(g.current_round, gi)
    (ddir / f"draft_{draft_id}.png").write_bytes(out_bytes)
    (ddir / f"draft_{draft_id}.json").write_text(
        json.dumps({"prompt": prompt, "aspect_ratio": aspect_ratio,
                    "created_at": datetime.now().isoformat(timespec="seconds")}, indent=2)
    )
    return jsonify({"draft_id": draft_id, "url": f"/api/player/draft?group={group}&draft_id={draft_id}"})


@app.get("/api/player/draft")
def api_player_draft():
    group = request.args.get("group", "").upper()
    draft_id = request.args.get("draft_id", "")
    g = _load_active()
    if not g or group not in g.groups:
        abort(404)
    gi = g.groups.index(group)
    p = g.draft_dir(g.current_round, gi) / f"draft_{draft_id}.png"
    if not p.exists():
        abort(404)
    return send_file(p, mimetype="image/png")


@app.get("/api/player/drafts")
def api_player_drafts():
    """List drafts a group has made this round, newest first.
    Used by the player UI to recover after a refresh / reconnection."""
    group = (request.args.get("group") or "").upper()
    g = _load_active()
    if not g or group not in g.groups:
        return jsonify({"drafts": []})
    gi = g.groups.index(group)
    ddir = g.draft_dir(g.current_round, gi)
    out = []
    for png in sorted(ddir.glob("draft_*.png"), key=lambda p: p.stat().st_mtime, reverse=True):
        draft_id = png.stem.replace("draft_", "")
        meta_path = png.with_suffix(".json")
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        out.append({
            "draft_id": draft_id,
            "url": f"/api/player/draft?group={group}&draft_id={draft_id}",
            "prompt": meta.get("prompt", ""),
            "created_at": meta.get("created_at", ""),
        })
    return jsonify({"drafts": out})


@app.post("/api/player/submit")
def api_player_submit():
    data = request.get_json(force=True) or {}
    group = (data.get("group") or "").upper()
    draft_id = data.get("draft_id") or ""

    with state_lock:
        g = _load_active()
        if not g:
            abort(400, "No active game")
        if group not in g.groups:
            abort(400, f"Unknown group {group}")
        gi = g.groups.index(group)
        if g.has_submitted(gi):
            abort(400, "Already submitted this round")

        draft_png = g.draft_dir(g.current_round, gi) / f"draft_{draft_id}.png"
        draft_meta = g.draft_dir(g.current_round, gi) / f"draft_{draft_id}.json"
        if not draft_png.exists():
            abort(400, f"Draft not found: {draft_png}")

        ci = concept_for(gi, g.current_round, g.num_groups)
        target_png = g.submission_path(ci, g.current_round, gi)
        target_meta = g.submission_meta_path(ci, g.current_round, gi)
        shutil.copy(draft_png, target_png)

        info = json.loads(draft_meta.read_text()) if draft_meta.exists() else {}
        info["submitted_at"] = datetime.now().isoformat(timespec="seconds")
        info["concept_origin_group"] = g.groups[ci]
        info["round"] = g.current_round
        info["group"] = group
        target_meta.write_text(json.dumps(info, indent=2))

        g.mark_submitted(gi)
        all_done = g.all_submitted()
        print(f"[submit] round={g.current_round} group={group} -> {target_png.name} "
              f"(concept_{g.groups[ci]}); all_submitted={all_done}")

    return jsonify({"ok": True, "all_submitted": all_done})


@app.get("/api/player/state")
def api_player_state():
    group = (request.args.get("group") or "").upper()
    g = _load_active()
    if not g:
        return jsonify({"active": False})
    if group not in g.groups:
        return jsonify({"active": True, "error": f"Unknown group {group}"})
    gi = g.groups.index(group)
    return jsonify({
        "active": True,
        "current_round": g.current_round,
        "group": group,
        "submitted": g.has_submitted(gi),
        "concept_origin_group": g.groups[concept_for(gi, g.current_round, g.num_groups)],
        "all_submitted": g.all_submitted(),
        "groups": g.groups,
    })


# ---------------------------------------------------------------------------
# Serving images by concept (for the admin grid)
# ---------------------------------------------------------------------------
@app.get("/api/image/concept/<concept>/origin")
def api_concept_origin(concept):
    g = _load_active()
    if not g or concept not in g.groups:
        abort(404)
    return send_file(g.origin_path(g.groups.index(concept)), mimetype="image/png")


@app.get("/api/image/concept/<concept>/r<int:round_num>")
def api_concept_round(concept, round_num):
    g = _load_active()
    if not g or concept not in g.groups:
        abort(404)
    ci = g.groups.index(concept)
    grp_idx = (ci + round_num - 1) % g.num_groups
    p = g.submission_path(ci, round_num, grp_idx)
    if not p.exists():
        abort(404)
    return send_file(p, mimetype="image/png")


# ---------------------------------------------------------------------------
# Results — any game, read-only
# ---------------------------------------------------------------------------

def _game_history(game_id: str) -> dict:
    """Build a full history dict for any game on disk."""
    meta_file = GAMES_DIR / game_id / "meta.json"
    if not meta_file.exists():
        return {}
    meta = json.loads(meta_file.read_text())
    g = Game(game_id)
    return {
        "id": game_id,
        "started_at": meta.get("started_at", ""),
        "groups": meta.get("groups", []),
        "current_round": meta.get("current_round", 1),
        "history": _history(g),
    }


@app.get("/api/game/<game_id>/history")
def api_game_history(game_id):
    if not (GAMES_DIR / game_id / "meta.json").exists():
        abort(404, "Game not found")
    return jsonify(_game_history(game_id))


@app.get("/api/game/<game_id>/image/concept/<concept>/origin")
def api_any_concept_origin(game_id, concept):
    p = GAMES_DIR / game_id / "concepts" / f"concept_{concept}" / "r0_origin.png"
    if not p.exists():
        abort(404)
    return send_file(p, mimetype="image/png")


@app.get("/api/game/<game_id>/image/concept/<concept>/r<int:round_num>")
def api_any_concept_round(game_id, concept, round_num):
    meta_file = GAMES_DIR / game_id / "meta.json"
    if not meta_file.exists():
        abort(404)
    meta = json.loads(meta_file.read_text())
    groups = meta.get("groups", [])
    if concept not in groups:
        abort(404)
    ci = groups.index(concept)
    num_groups = len(groups)
    grp_idx = (ci + round_num - 1) % num_groups
    p = GAMES_DIR / game_id / "concepts" / f"concept_{concept}" / f"r{round_num}_group{groups[grp_idx]}.png"
    if not p.exists():
        abort(404)
    return send_file(p, mimetype="image/png")


if __name__ == "__main__":
    import os as _os
    app.run(host="0.0.0.0", port=int(_os.environ.get("PORT", 5050)), debug=False, threaded=True)
