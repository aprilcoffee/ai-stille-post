"""Ekphrasis Slide: a public, asynchronous image-telephone web app.

Pages
-----
/          participate: you are given one image and describe it; the image made from your words goes on
/chains    every chain as a (possibly branching) sequence, with prompts
/screen    full-screen slideshow of the chains, for an installation
/admin     add seed images, close/reopen chains, hide nodes, export

Run:  python server.py            (port 5070, or $PORT)
      DEMO=1 python server.py     the sample chains in ./data-demo instead of the archive in ./data
Copy: python server.py backup out.db   a consistent copy of the database while it runs
Map:  python server.py embed           place every step not yet on the /chains map (needs SigLIP)
End:  python server.py close-all       close every chain, release every held image (the run is over)
      PHASE=archive python server.py   read only: / goes to /chains, taking part answers 410
Copy: python server.py export-static out/   the closed archive as JSON and JPEGs for a static host
Data: python server.py export-csv out.csv (and out-events.csv) | export-bundle out.zip   (export.py)
Seed: python server.py add-seed [--private] path/to/image.jpg [more images...]
      --private: the seed is seen only by the first person given it; the archive and /screen
      start at step 1.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
from functools import lru_cache, wraps
from pathlib import Path
from urllib.parse import urlencode

from dotenv import load_dotenv
from flask import (Flask, abort, jsonify, redirect, render_template, request,
                   send_file, session)
from PIL import Image
from werkzeug.middleware.proxy_fix import ProxyFix

ROOT = Path(__file__).resolve().parent
for env_path in (ROOT / ".env", ROOT.parent / ".env"):
    if env_path.exists():
        load_dotenv(env_path)
        break

import embed_score  # noqa: E402  (reads env vars at import time)
import export  # noqa: E402
import generator  # noqa: E402
from atlas import Atlas  # noqa: E402
from journey import ArchiveIndex  # noqa: E402
from store import Store, now, today as store_today  # noqa: E402

# DEMO=1 serves a separate folder of sample chains (for trying out layouts), never the real archive.
DEMO = os.environ.get("DEMO", "0") not in ("0", "false", "off", "")
DATA_DIR = Path(os.environ.get("DEMO_DATA_DIR", ROOT / "data-demo") if DEMO
                else os.environ.get("DATA_DIR", ROOT / "data"))
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
ARCHIVE_PUBLIC = os.environ.get("ARCHIVE_PUBLIC", "1") not in ("0", "false", "off")
# PHASE=archive: the run is over. Nobody takes part; the archive is read only (admin may still hide
# a step and export). Until the static copy (export-static) is online, this serves the same pages.
ARCHIVE_PHASE = os.environ.get("PHASE", "running").lower() == "archive"
GENERATIONS_PER_IP_HOUR = int(os.environ.get("GENERATIONS_PER_IP_HOUR", 20))   # 0: no limit
# addresses the hourly limit does not apply to (the venue's network: every visitor shares it)
RATE_EXEMPT_IPS = {a.strip() for a in os.environ.get("RATE_EXEMPT_IPS", "").split(",") if a.strip()}
TRUSTED_PROXIES = int(os.environ.get("TRUSTED_PROXIES", 0))   # proxies in front (Caddy, nginx): 1
TAKING_PART = ("/api/given", "/api/skip", "/api/generate", "/api/consent",
               "/api/returned")
# the terms a participant agrees to before anything they write leaves this server (privacy page);
# a new version asks everyone again
CONSENT_VERSION = os.environ.get("CONSENT_VERSION", "draft-2")
MAX_PROMPT_CHARS = 1000
# Images made at the same time. Each holds a server thread until it is done, so keep this below the
# threads in gunicorn.conf.py, or the other pages wait too. 0: no limit.
GENERATIONS_AT_ONCE = int(os.environ.get("GENERATIONS_AT_ONCE", 5))
BUSY_RETRY_SECONDS = 10
# After an image has gone on, its maker may see it this long (they let it go when they choose, and a phone
# may reload the tab meanwhile); then it is closed to them like the rest of an open chain. That it has
# gone is said as long, so a page left open is not given a new image.
GONE_SECONDS = 15 * 60
LOOK_SECONDS = GONE_SECONDS
_making = threading.BoundedSemaphore(GENERATIONS_AT_ONCE or 1000)
_making_for: set[tuple] = set()   # (participant, given step) whose image is being made now: one at a time
_turn = threading.Lock()

store = Store(
    DATA_DIR,
    lease_minutes=float(os.environ.get("LEASE_MINUTES", 30)),
    branch_on_conflict=os.environ.get("BRANCH_ON_CONFLICT", "1") not in ("0", "false", "off"),
    daily_generations=int(os.environ.get("DAILY_GENERATIONS", 110)),
    max_depth=int(os.environ.get("MAX_DEPTH", 12)),
    max_chain_days=float(os.environ.get("MAX_CHAIN_DAYS", 30)),
)

archive_ix = ArchiveIndex(store)  # the chains in memory, for the map (journey.py)
atlas = Atlas(store, archive_ix, lambda: embed_score.MODEL_NAME)  # the map in /chains (atlas.py)

_embedding = threading.Lock()


def readable_png(path: Path) -> bytes | None:
    """The image's bytes, or None (logged) if the file is missing or broken."""
    try:
        data = path.read_bytes()
        Image.open(io.BytesIO(data)).verify()
        return data
    except (OSError, SyntaxError) as e:   # PIL raises SyntaxError for a broken PNG
        print(f"[image] cannot read {path}: {type(e).__name__}")
        return None


def embed_pending(verbose: bool = False) -> int:
    """Embed every step that has no embedding yet (its image, and the words that made it).
    Runs in the background after each submission; `python server.py embed` runs it for all."""
    if not _embedding.acquire(blocking=False):
        return 0
    st = store   # one store from start to finish, even if a test swaps the global meanwhile
    done = 0
    try:
        rows = st.nodes_without_embedding(embed_score.MODEL_NAME)
        for i in range(0, len(rows), 32):
            read = [(r, readable_png(st.node_image(r["chain"], r["id"]))) for r in rows[i:i + 32]]
            part = [r for r, png in read if png]   # one lost image must not keep the others off the map
            pngs = [png for _, png in read if png]
            if not part:
                continue
            texts = [r["prompt"] or "" for r in part]
            got = embed_score.embed(pngs, texts)
            if got is None:
                break
            imgs, txts = got
            out = [(r["id"], "image", v) for r, v in zip(part, imgs)]
            out += [(r["id"], "text", v) for r, v in zip(part, txts) if r["prompt"]]
            st.put_embeddings(embed_score.MODEL_NAME, out)
            done += len(part)
            if verbose:
                print(f"[embed] {done}/{len(rows)}", flush=True)
    finally:
        _embedding.release()
    return done


def close_on_time() -> None:
    """Every minute: close the chains that are due."""
    while True:
        try:
            store.close_due()
        except Exception as e:   # tried again in a minute: one failure must not end this for good
            print(f"[close] {type(e).__name__}: {e}", flush=True)
        time.sleep(60)


def start_background() -> None:
    """Load the model, place what is not on the map yet, close chains on time, warm the map's index.
    Called once per server process: below for `python server.py`, in gunicorn.conf.py for gunicorn."""
    if not ARCHIVE_PHASE:   # the archive needs no model: every step was placed before it closed
        embed_score.preload_in_background()
        threading.Thread(target=embed_pending, daemon=True).start()     # steps not on the map yet
        threading.Thread(target=close_on_time, daemon=True).start()
    threading.Thread(target=archive_ix.fresh, daemon=True).start()


app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
if TRUSTED_PROXIES:   # the client's address from X-Forwarded-For, as set by that many proxies
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=TRUSTED_PROXIES, x_proto=TRUSTED_PROXIES)


def _secret_key() -> str:
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    path = DATA_DIR / ".secret_key"  # stable across restarts, so sessions survive
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


app.secret_key = _secret_key()
app.config.update(SESSION_COOKIE_SAMESITE="Lax",
                  PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 365)


# --------------------------------------------------------------------- helpers
def participant() -> str:
    """Anonymous participant id, kept in a signed cookie."""
    if "pid" not in session:
        session["pid"] = secrets.token_hex(8)
        session.permanent = True
    return session["pid"]


def ip_key() -> str:
    """The client's address, keyed and hashed: the database never holds an IP."""
    return hmac.new(app.secret_key.encode(), (request.remote_addr or "").encode(),
                    hashlib.sha256).hexdigest()[:16]


def is_admin() -> bool:
    # No token configured: nobody is admin. (Behind a proxy every request comes from 127.0.0.1,
    # so "from this machine" is not a safe test.)
    if not ADMIN_TOKEN:
        return False
    if secrets.compare_digest(session.get("admin", ""), admin_mark()):
        return True
    token = request.headers.get("X-Admin-Token") or request.args.get("token", "")
    return secrets.compare_digest(token.encode(), ADMIN_TOKEN.encode())


def admin_mark() -> str:
    """What the session cookie keeps for the admin: a keyed hash, never the token itself
    (the cookie is signed, not encrypted). A new ADMIN_TOKEN ends every admin session."""
    return hmac.new(app.secret_key.encode(), b"admin:" + ADMIN_TOKEN.encode(), hashlib.sha256).hexdigest()


@app.before_request
def token_to_cookie():
    """?token= is used once: kept in the session cookie, then taken out of the address,
    so it does not stay in logs, history or the Referer of later requests."""
    if request.method != "GET" or "token" not in request.args:
        return None
    t = request.args.get("token", "")
    if ADMIN_TOKEN and secrets.compare_digest(t.encode(), ADMIN_TOKEN.encode()):
        session["admin"] = admin_mark()
    rest = urlencode([(k, v) for k, v in request.args.items(multi=True) if k != "token"])
    return redirect(request.path + (f"?{rest}" if rest else ""))


@app.before_request
def archive_phase():
    if not ARCHIVE_PHASE:
        return None
    p = request.path
    if p == "/":
        return redirect("/chains")
    admin_write = (request.method == "POST" and p.startswith("/api/admin/")   # hiding a step and
                   and not p.startswith(("/api/admin/nodes/", "/api/admin/reading/")))   # curating stay possible
    if p in TAKING_PART or admin_write:
        abort(410, "The work has ended. What remains is its archive.")
    return None


def admin_only(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not is_admin():
            abort(403, "Admin access only. Set ADMIN_TOKEN and open /admin?token=...")
        return f(*a, **kw)
    return wrapper


def to_png(data: bytes, max_side: int = 1536) -> bytes:
    img = Image.open(io.BytesIO(data))
    img = img.convert("RGB")
    img.info.clear()   # no text chunks, EXIF or ICC: a Comfy PNG carries its whole workflow (words, seed)
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def node_url(cid: str, nid: str) -> str:
    return f"/img/{cid}/{nid}.png"


def full_view(chain: dict, admin: bool) -> bool:
    """A chain is public whole once it is closed; while open, only its shape is (admin sees all).
    The unit is the whole chain: showing one branch would show the trunk and seed it shares."""
    return admin or chain.get("status") == "closed"


SHAPE_NODE = ("id", "parent", "depth", "created_at")


def public_node(chain: dict, n: dict, admin: bool) -> dict:
    out = {k: n.get(k) for k in ("id", "parent", "depth", "kind", "prompt",
                                  "created_at", "hidden", "note")}
    out["url"] = node_url(chain["id"], n["id"])
    if n.get("kind") == "seed" and chain.get("seed_private"):
        out["private"] = True  # the seed is not shown in the archive or on /screen
        if not admin:
            out["url"] = None
    red = [k for k in ("text", "image") if n.get(f"redact_{k}")]
    if red:   # taken down: the step stays in the chain without it (admin still sees all)
        out["redacted"] = red
        if not admin:
            if "text" in red:
                out["prompt"] = None
            if "image" in red:
                out["url"] = None
    if admin:   # never public: not in any public API or the static copy
        out.update({k: n.get(k) for k in ("scores", "seconds_spent", "author",
                                           "curator_note", "branch_note")})
    return out


def consent_of(pid: str) -> dict:
    return {"version": CONSENT_VERSION, "agreed": store.agreed(pid, CONSENT_VERSION)}


def returned_to(pid: str) -> list[dict]:
    """The closed chains this participant wrote in and has not been told about. What they were told
    is kept in their own cookie: the server does not store who came back."""
    if not ARCHIVE_PUBLIC:
        return []
    return [r for r in store.closed_steps_of(pid) if r["chain"] not in session.get("returned", [])]


def gone_from(pid: str) -> dict | None:
    """The image this participant's words made and that has just gone on. Its url only for the look."""
    n = store.last_step_of(pid)
    age = n and now() - n["created_at"]
    if not n or age > GONE_SECONDS or n["id"] == session.get("onward"):
        return None
    return {"given": node_url(n["chain"], n["parent"]),
            "url": node_url(n["chain"], n["id"]) if age <= LOOK_SECONDS else None,
            "words": n["prompt"], "at": n["created_at"]}


def given_payload(pid: str, x: dict | None) -> dict:
    if not x:
        # paused: no new image today, the rest is kept for the images already held
        out = {"given": None, "returned": returned_to(pid), "day_left": store.day_left(), "consent": consent_of(pid)}
        return {**out, "paused": "day"} if store.paused() else out
    made_at = store.load_chain(x["chain"])["nodes"][x["node"]]["created_at"]
    return {
        # not its depth: that would tell how much came before
        "given": {"url": node_url(x["chain"], x["node"]),
                  "waited_days": int((now() - made_at) // 86400),
                  "expires_in": round(x["expires"] - now())},
        "returned": [],   # waits until this image is passed on or let go
        "making": (pid, x["node"]) in _making_for,   # this participant's own image only
        "can_skip": not x["skipped"],   # one refusal, then an image stays until it is passed on
        "day_left": store.day_left(),
        "aspect_ratios": generator.ASPECT_RATIOS,
        "consent": consent_of(pid),
    }


# ------------------------------------------------------------------------ pages
@app.route("/")
def page_participate():
    if request.args.get("shared") == "1":   # a device many people use, opened (again) for the next one
        store.release(session.pop("pid", ""))
        session["shared"] = True
    participant()
    return render_template("participate.html")


@app.route("/chains")
def page_chains():
    if not (ARCHIVE_PUBLIC or is_admin()):
        abort(404)
    return render_template("chains.html")


@app.route("/chains/<cid>")
@app.route("/chains/<cid>/<nid>")
def page_chains_place(cid, nid=None):
    """A place in the archive: the same page; chains.js reads the address from the path."""
    return page_chains()


@app.route("/archive")
def page_archive_old():
    return redirect("/chains")


@app.route("/impressum")
def page_impressum():
    return render_template("impressum.html")


@app.route("/privacy")
def page_privacy():
    return render_template("privacy.html", consent_version=CONSENT_VERSION)


@app.route("/screen")
def page_screen():
    if not (ARCHIVE_PUBLIC or is_admin()):
        abort(404)
    return render_template("screen.html")


@app.route("/admin")
def page_admin():
    if not is_admin():
        abort(403, "Admin access only. Set ADMIN_TOKEN and open /admin?token=...")
    return render_template("admin.html")


@app.context_processor
def inject_flags():
    return {"archive_public": ARCHIVE_PUBLIC}


# ---------------------------------------------------------------- images
@app.get("/img/<cid>/<nid>.png")
def img_node(cid, nid):
    chain = store.load_chain(cid)
    if not chain or nid not in chain["nodes"]:
        abort(404)
    pid = session.get("pid")
    admin = is_admin()
    mine = store.assignments().get(pid) if pid else None
    given = bool(mine and mine["chain"] == cid and mine["node"] == nid)
    # passed on: this person was given it and made its next step (the hand-over still shows it)
    passed = bool(pid and any(n.get("parent") == nid and n.get("author") == pid
                              for n in chain["nodes"].values()))
    look = bool(pid and chain["nodes"][nid].get("author") == pid
                and now() - chain["nodes"][nid]["created_at"] <= LOOK_SECONDS)   # it has just gone on
    if not (admin or given or passed or look):
        if not ARCHIVE_PUBLIC or chain.get("status") != "closed":
            abort(404)   # an open chain is shape only: its images are seen by whoever is given them
        if chain.get("seed_private") and nid == chain["seed"]:
            abort(404)   # a private seed is seen only by the person it was given to
    if nid not in store.visible_nodes(chain) and not admin:
        abort(404)
    if chain["nodes"][nid].get("redact_image") and not admin:
        abort(404)   # taken down, for everyone (also whoever was given it)
    path = store.node_image(cid, nid)
    w = request.args.get("w", type=int)
    if w in JPEG_WIDTHS:  # the journey: a JPEG copy, cached on disk (it never loads the full PNG)
        return send_file(_jpeg(cid, nid, path, w), mimetype="image/jpeg", max_age=86400)
    if w in THUMB_WIDTHS:  # additive: a smaller copy (the archive measures images at 96px wide)
        return send_file(io.BytesIO(_thumb(str(path), path.stat().st_mtime, w)), mimetype="image/png",
                         max_age=86400)
    return send_file(path, mimetype="image/png")


THUMB_WIDTHS = (96,)
JPEG_WIDTHS = (160, 240, 320, 480, 960, 1440)   # every ?w= the pages ask for (a test checks)


def _jpeg(cid: str, nid: str, src: Path, w: int) -> Path:
    """DATA_DIR/thumbs/<cid>/<nid>-<w>.jpg, made once (q82, never wider than the original)."""
    out = DATA_DIR / "thumbs" / cid / f"{nid}-{w}.jpg"
    try:
        if out.stat().st_mtime >= src.stat().st_mtime:
            return out
    except FileNotFoundError:
        pass
    out.parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(src).convert("RGB")
    img.info.clear()   # nothing of the source's metadata in the copy
    if img.width > w:
        img = img.resize((w, max(1, round(img.height * w / img.width))), Image.LANCZOS)
    tmp = out.with_name(f"{out.stem}.{secrets.token_hex(4)}.tmp")
    img.save(tmp, "JPEG", quality=82, optimize=True, progressive=True)
    try:
        os.replace(tmp, out)
    except PermissionError:   # Windows: another request made the same copy first and is sending it
        tmp.unlink()
        if not out.exists():
            raise
    return out


@lru_cache(maxsize=1024)
def _thumb(path: str, mtime: float, w: int) -> bytes:
    img = Image.open(path).convert("RGB")
    img.info.clear()
    img = img.resize((w, max(1, round(img.height * w / img.width))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ------------------------------------------------------------ participant API
@app.get("/api/given")
def api_given():
    """What this person holds. After their image has gone on: that ("gone"), and nothing new until the
    page asks for it (?next=1), so an image is not held for a page nobody looks at."""
    held = store.assignments().get(session.get("pid", ""))
    last = store.last_step_of(session.get("pid", ""))
    if "next" in request.args and last:
        session["onward"] = last["id"]   # not said again, also when no new image was free
    gone = None if held else gone_from(session.get("pid", ""))
    if gone:
        return jsonify({**given_payload(participant(), None), "gone": gone, "returned": []})
    if session.get("shared") and not held:   # passed on or let go: whoever is here now is someone else
        session.pop("pid", None)
    pid = participant()
    if held and (pid, held["node"]) in _making_for:   # the day's last image may be theirs: do not let it go
        return jsonify(given_payload(pid, held))
    if not held and returned_to(pid):   # first what became of their words, then a new image
        return jsonify(given_payload(pid, None))
    store.given_for(pid)
    return jsonify(given_payload(pid, store.touch(pid)))


@app.post("/api/returned")
def api_returned():
    """This participant has been told that the chain has closed: once is enough."""
    cid = (request.get_json(force=True) or {}).get("chain")
    if cid in [r["chain"] for r in returned_to(participant())]:
        session["returned"] = session.get("returned", []) + [cid]
    return jsonify({"ok": True})


@app.post("/api/skip")
def api_skip():
    pid = participant()
    before = store.assignments().get(pid)
    x = store.given_for(pid, skip=True)
    if before and x and (x["chain"], x["node"]) == (before["chain"], before["node"]):
        return jsonify({"error": "You have already asked for a different image. This one stays with you." if x["skipped"]
                        else "There is no other image to give right now.", "limit": "skip"}), 429
    return jsonify(given_payload(pid, x))


@app.post("/api/consent")
def api_consent():
    version = (request.get_json(force=True) or {}).get("version")
    if version != CONSENT_VERSION:
        abort(409, "These terms have changed. Please read them again.")
    store.agree(participant(), CONSENT_VERSION)
    return jsonify({"ok": True})


@app.post("/api/generate")
def api_generate():
    pid = participant()
    data = request.get_json(force=True) or {}
    prompt = (data.get("prompt") or "").strip()[:MAX_PROMPT_CHARS]
    aspect = data.get("aspect_ratio") or "1:1"
    if not prompt:
        abort(400, "Write a description first.")
    if not store.agreed(pid, CONSENT_VERSION):   # the words leave this server when an image is made
        return jsonify({"error": "Please agree to how your words are kept and used before an image is made.",
                        "limit": "consent"}), 403
    x = store.assignments().get(pid)
    # given: the image the words are about, so that words never answer another image given since
    if not x or data.get("given") not in (None, node_url(x["chain"], x["node"])):
        abort(409, "The image you described is no longer with you. Nothing was made from these words.")
    mine = (pid, x["node"])
    # their own image still running (another tab, a reload) counts as busy: one image for one given image
    with _turn:
        turn = mine not in _making_for and _making.acquire(blocking=False)
        if turn:
            _making_for.add(mine)
    if not turn:   # before anything is counted: the words are kept on the page
        return jsonify({"error": "Many images are being made right now. Please try again in a moment.",
                        "limit": "busy", "retry_after": BUSY_RETRY_SECONDS}), 429
    try:
        return _make_image(pid, x, prompt, aspect)
    finally:
        _making_for.discard(mine)
        _making.release()


def _make_image(pid: str, x: dict, prompt: str, aspect: str):
    """Make one image and pass it on at once: it is a step before anyone sees it, page open or not."""
    if (GENERATIONS_PER_IP_HOUR and request.remote_addr not in RATE_EXEMPT_IPS
            and not store.hit(ip_key(), GENERATIONS_PER_IP_HOUR, 3600)):
        return jsonify({"error": "Many images were made from here in the last hour. Please come back later.",
                        "limit": "ip"}), 429
    # counted before generating (so parallel requests cannot pass a cap), given back on failure
    why = store.take_generation(pid, x)
    if why == "day":
        return jsonify({"error": "Today's images have all been made. Come back tomorrow.",
                        "limit": "day"}), 429
    if why == "lease":   # passed on from another tab, the lease ran out, or the image was taken down
        abort(409, "The image you described is no longer with you. Nothing was made from these words.")
    try:
        png = to_png(generator.generate(prompt, aspect))   # pixels only, no metadata
    except Exception as e:
        print(f"[generate] failed: {e}")   # the provider's own words stay in the log
        store.refund_generation()
        store.event(pid, x, "generate_failed", {"error": type(e).__name__})   # the kind of error only
        abort(502, "The image could not be made. Your words are kept; you can send them again.")
    try:
        given_png = store.node_image(x["chain"], x["node"]).read_bytes()
        # to_seed (additive): similarity of the new image to the chain's seed image
        chain = store.load_chain(x["chain"])
        seed_id = chain and chain.get("seed")
        seed_png = (given_png if seed_id == x["node"]
                    else store.node_image(x["chain"], seed_id).read_bytes()) if seed_id else None
        scores = embed_score.score(prompt, png, given_png, seed_png=seed_png,
                                   seed_key=f"{x['chain']}/{seed_id}" if seed_id else None)
    except Exception as e:
        print(f"[score] failed: {e}")
        scores = None
    passed = store.pass_on(pid, x, png, {"prompt": prompt, "aspect_ratio": aspect, "scores": scores,
                                         "generator": generator.name(), "scorer": embed_score.name()})
    if not passed:
        abort(409, "The image you described is no longer open. Your image was made but did not go on.")   # closed or taken down
    chain, node = passed
    print(f"[passed on] chain={chain['id']} depth={node['depth']} node={node['id']} chars={len(prompt)}")   # never the words
    threading.Thread(target=embed_pending, daemon=True).start()   # its place on the map
    return jsonify({"gone": gone_from(pid)})


# ------------------------------------------------------------- archive API
@app.get("/api/archive")
def api_archive():
    admin = is_admin()
    if not (ARCHIVE_PUBLIC or admin):
        abort(404)
    out = []
    live = _live_ends()
    marks = store.marks() if admin else {}
    for c in store.all_chains():
        nodes = c["nodes"] if admin else store.visible_nodes(c)
        if not full_view(c, admin):
            has_kids = {n["parent"] for n in nodes.values()}
            out.append({"id": c["id"], "status": c["status"], "created_at": c["created_at"],
                        "updated_at": c.get("updated_at"), "seed": c["seed"], "shape": True,
                        # being_described: an end someone holds right now (no who, no what)
                        "nodes": [{**{k: n.get(k) for k in SHAPE_NODE},
                                   "being_described": n["id"] not in has_kids and (c["id"], n["id"]) in live,
                                   # an end at MAX_DEPTH: nobody is given it, the chain waits for its other ends
                                   "full": bool(store.max_depth) and n["id"] not in has_kids
                                           and n["depth"] >= store.max_depth}
                                  for n in nodes.values()],
                        "leaves": len(store.leaves(c))})
            continue
        out.append({
            "id": c["id"], "title": c["title"], "status": c["status"],
            "created_at": c["created_at"], "updated_at": c.get("updated_at"),
            # closed_by: "depth" | "days" (by the rules), "hand" (admin), "all" (close-all); None if open
            "closed_at": c.get("closed_at"), "closed_by": c.get("closed_by"),
            "seed": c["seed"],
            "seed_private": bool(c.get("seed_private")),
            "nodes": [public_node(c, n, admin) for n in nodes.values()],
            "leaves": len(store.leaves(c)),
            **({"marks": marks.get(c["id"], {})} if admin else {}),
        })
    return jsonify({"chains": out})


# ------------------------------------------------------------- map API
def _archive_open():
    if not (ARCHIVE_PUBLIC or is_admin()):
        abort(404)


@app.get("/api/latest")
def api_latest():
    """Cheap to ask often: /chains loads the whole archive again only when this number changes."""
    _archive_open()
    return jsonify({"changed": store.last_change()})


def _live_ends() -> set:
    """(chain, node) pairs given to someone right now (a live lease). No identity leaves here."""
    return {(x["chain"], x["node"]) for x in store.assignments().values()}


@app.get("/api/map")
def api_map():
    """Every public step, placed in 3D (atlas.py). Cached; rebuilt when the archive changes."""
    _archive_open()
    return jsonify(atlas.data())


@app.get("/api/map/chain/<cid>")
def api_map_chain(cid):
    """One chain's public steps in reading order, for the list beside the map."""
    _archive_open()
    out = atlas.chain(cid, live=_live_ends(), full=is_admin())
    if not out:
        abort(404, "That chain is not in the archive.")
    return jsonify(out)


# ------------------------------------------------------------------- health
@app.get("/healthz")
def healthz():
    """For a monitor: is the database readable, how much of today is used. No content."""
    try:
        store.db.execute("SELECT 1 FROM chains LIMIT 1").fetchall()
        db_ok = True
    except Exception as e:
        print(f"[healthz] database: {e}")
        db_ok = False
    out = {"ok": db_ok, "db": db_ok, "phase": "archive" if ARCHIVE_PHASE else "running",
           "scorer": embed_score.name(), "daily_generations": store.daily_generations,
           "generations_today": store.generations_on(store_today()) if db_ok else None}
    return jsonify(out), 200 if db_ok else 503


# --------------------------------------------------------------- admin API
@app.get("/api/admin/status")
@admin_only
def api_admin_status():
    a = store.assignments()
    return jsonify({
        "assignments": [{"chain": x["chain"], "node": x["node"],
                         "expires_in": round(x["expires"] - now())} for x in a.values()],
        "settings": {"lease_minutes": store.lease_seconds / 60,
                     "daily_generations": store.daily_generations,
                     "generations_today": store.generations_on(store_today()),
                     "branch_on_conflict": store.branch_on_conflict,
                     "archive_public": ARCHIVE_PUBLIC,
                     "scorer": embed_score.status(),
                     "without_place": len(store.nodes_without_embedding(embed_score.MODEL_NAME)),
                     "generator": generator.name(),
                     "demo": DEMO, "data_dir": str(DATA_DIR)},
    })


@app.post("/api/admin/chains")
@admin_only
def api_admin_new_chains():
    files = request.files.getlist("seed")
    if not files:
        abort(400, "Choose at least one seed image.")
    title = request.form.get("title", "").strip()
    made = []
    for i, f in enumerate(files):
        t = title if len(files) == 1 else (f"{title} {i + 1}".strip() if title else "")
        t = t or Path(f.filename or "").stem or ""
        try:
            png = to_png(f.read())
        except Exception:
            abort(400, f"Not an image: {f.filename}")
        chain = store.create_chain(t, png, private=bool(request.form.get("seed_private")))
        made.append(chain["id"])
    return jsonify({"created": made})


@app.post("/api/admin/chains/<cid>")
@admin_only
def api_admin_update_chain(cid):
    data = request.get_json(force=True) or {}
    with store.lock:
        chain = store.load_chain(cid) or abort(404)
        if data.get("status") in ("open", "closed") and data["status"] != chain["status"]:
            chain["status"] = data["status"]
            if data["status"] == "closed":
                chain.update(closed_at=now(), closed_by="hand")
            else:   # reopened: it is no longer closed (it may close again by the rules)
                chain.pop("closed_at", None)
                chain.pop("closed_by", None)
        if data.get("title"):
            chain["title"] = data["title"].strip()[:200]
        if "seed_private" in data:
            chain["seed_private"] = bool(data["seed_private"])
        store.save_chain(chain)
    return jsonify({"ok": True})


@app.post("/api/admin/nodes/<cid>/<nid>")
@admin_only
def api_admin_update_node(cid, nid):
    data = request.get_json(force=True) or {}
    with store.lock:
        chain = store.load_chain(cid) or abort(404)
        node = chain["nodes"].get(nid) or abort(404)
        # take down the words or the image of one step; the chain goes on (only keys sent change)
        for k in ("redact_text", "redact_image"):
            if k in data:
                node[k] = bool(data[k])
        for k in ("curator_note", "branch_note"):   # the curator's own notes, never public
            if k in data:
                v = (data[k] or "").strip()[:5000]
                if v:
                    node[k] = v
                else:
                    node.pop(k, None)
        if "hidden" in data:   # the extreme case: this step and everything after it
            if node["kind"] == "seed":
                abort(400, "Close the chain instead of hiding its seed.")
            node["hidden"] = bool(data["hidden"])
        store.save_chain(chain)
    return jsonify({"ok": True})


# ------------------------------------------------------------ curation (readings)
def reading_summary(r: dict) -> dict:
    return {"id": r["id"], "title": r["title"], "fixed_at": r["fixed_at"],
            "chains": len({b["chain"] for b in r["branches"]}), "branches": len(r["branches"])}


@app.get("/api/readings")
def api_readings():
    _archive_open()
    return jsonify({"readings": [reading_summary(r) for r in store.readings()]})


@app.get("/api/reading/<rid>")
def api_reading(rid):
    _archive_open()
    return jsonify(store.reading(rid) or abort(404))


@app.route("/admin/curate")
def page_curate():
    if not is_admin():
        abort(403, "Admin access only. Set ADMIN_TOKEN and open /admin?token=...")
    return render_template("curate.html")


@app.get("/api/admin/reading/draft")
@admin_only
def api_admin_reading_draft():
    return jsonify(store.draft_reading())


@app.post("/api/admin/reading/draft")
@admin_only
def api_admin_reading_draft_text():
    data = request.get_json(force=True) or {}
    clean = lambda k, n: data[k].strip()[:n] if isinstance(data.get(k), str) else None   # noqa: E731
    store.set_draft_text(clean("title", 200), clean("intro", 5000))
    return jsonify(store.draft_reading())


@app.post("/api/admin/reading/draft/mark")
@admin_only
def api_admin_reading_mark():
    data = request.get_json(force=True) or {}
    cid, end, mark = data.get("chain"), data.get("end"), data.get("mark")
    if mark not in ("keep", "out", None):
        abort(400, 'mark is "keep", "out" or null.')
    chain = store.load_chain(cid) if isinstance(cid, str) else None
    if not chain:
        abort(404, "No such chain.")
    if chain["status"] != "closed":
        abort(409, "Only a closed chain can be marked.")
    if end not in {n["id"] for n in store.leaves(chain)}:
        abort(400, "end is not the end of a branch of this chain.")
    store.set_mark(cid, end, mark)
    return jsonify({"ok": True})


@app.post("/api/admin/reading/draft/fix")
@admin_only
def api_admin_reading_fix():
    rid = store.fix_reading()
    if not rid:
        abort(409, "Nothing is marked keep.")
    return jsonify({"id": rid})


@app.post("/api/admin/assignments/clear")
@admin_only
def api_admin_clear_assignments():
    store.clear_assignments()
    return jsonify({"ok": True})


@app.get("/api/admin/export.zip")
@admin_only
def api_admin_export():
    """Everything, to keep (export.py): archive.db, chain.json per chain, every PNG,
    research.csv. Written to DATA_DIR/exports/ first, so it is never held in memory."""
    path = export.write_bundle(store, DATA_DIR / "exports" / "archive.zip", app.secret_key)
    return send_file(path, mimetype="application/zip", as_attachment=True,
                     download_name="ekphrasis-slide-archive.zip")


@app.get("/api/admin/events.csv")
@admin_only
def api_admin_events_csv():
    """events.csv alone: given, skip, generate_failed, lease_expired, paused (export.py)."""
    buf = io.StringIO()
    export.write_events_csv(store, buf, app.secret_key)
    return send_file(io.BytesIO(buf.getvalue().encode("utf-8")), mimetype="text/csv", as_attachment=True,
                     download_name="ekphrasis-slide-events.csv")


@app.get("/api/admin/export.csv")
@admin_only
def api_admin_export_csv():
    """research.csv alone: one row per image made (export.py)."""
    buf = io.StringIO()
    export.write_csv(store, buf, app.secret_key)
    return send_file(io.BytesIO(buf.getvalue().encode("utf-8")), mimetype="text/csv", as_attachment=True,
                     download_name="ekphrasis-slide-research.csv")


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(409)
@app.errorhandler(429)
@app.errorhandler(410)
@app.errorhandler(502)
def api_error(e):
    if request.path.startswith("/api/"):
        return jsonify({"error": e.description}), e.code
    return e


# ------------------------------------------------------------------ static copy
STATIC_WIDTHS = (160, 320, 960)   # the same list is in common.js STATIC_WIDTHS
STATIC_LINKS = (('"/static/', '"static/'), ('href="/chains"', 'href="index.html"'),
                ('href="/screen"', 'href="screen.html"'), ('href="/impressum"', 'href="impressum.html"'),
                ('href="/privacy"', 'href="privacy.html"'), ('href="/"', 'href="index.html"'))


def static_html(route: str, html: str) -> str:
    """A page of the app as a page of the static copy: marked data-static (common.js maps its
    addresses), every link relative. Refuses what would not work without the server, or would
    send visitors to Google (fonts are served from static/fonts)."""
    html = html.replace('<html lang="en">', '<html lang="en" data-static>', 1)
    for a, b in STATIC_LINKS:
        html = html.replace(a, b)
    if "data-static" not in html:
        raise RuntimeError(f"{route}: no <html lang=\"en\"> to mark")
    if "fonts.googleapis.com" in html or "fonts.gstatic.com" in html:
        raise RuntimeError(f"{route} still loads fonts from Google: link /static/fonts.css instead")
    left = re.findall(r'(?:href|src)="/[^"]*"', html)
    if left:
        raise RuntimeError(f"{route} has addresses the static copy cannot serve: {left[:5]}")
    return html


def export_static(out: Path, widths=STATIC_WIDTHS) -> Path:
    """The closed archive as files for any static host: what /api/archive, /api/map and
    /api/map/chain/<cid> answer the public, as JSON at the same paths (api/....json), and every
    public image as img/<cid>/<nid>-<w>.jpg. No drafts. The pages are not written yet (they are
    being redone); static.json says what is here."""
    if not ARCHIVE_PUBLIC:
        raise RuntimeError("ARCHIVE_PUBLIC is off: the public sees nothing to copy")
    still_open = [c["id"] for c in store.all_chains() if c["status"] == "open"]
    if still_open:
        raise RuntimeError(f"{len(still_open)} chains are still open: run close-all first")
    lost = [f"{c['id']}/{n['id']}" for c in store.all_chains() for n in store.visible_nodes(c).values()
            if not n.get("redact_image") and not readable_png(store.node_image(c["id"], n["id"]))]
    if lost:
        raise RuntimeError(f"the image file of {', '.join(lost)} is missing or broken: "
                           "restore it from a backup, or hide that image in /admin")
    missing = [r for r in store.nodes_without_embedding(embed_score.MODEL_NAME)
               if readable_png(store.node_image(r["chain"], r["id"]))]   # what is left is hidden
    if missing:
        raise RuntimeError(f"{len(missing)} steps have no place on the map yet: run embed first")
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        # a step hidden since the last copy must not survive in it: always start from an empty folder
        raise RuntimeError(f"{out} is not empty: give a new folder")
    web = app.test_client()   # the public view, exactly as the API gives it (no admin token)

    def get(path: str) -> dict:
        r = web.get(path)
        if r.status_code != 200:
            raise RuntimeError(f"{path} answered {r.status_code}")
        return r.get_json()

    def put(path: str, data: dict) -> None:
        f = out / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    arch, amap = get("/api/archive"), get("/api/map")
    put("api/archive.json", arch)
    put("api/map.json", amap)
    for c in amap["chains"]:
        put(f"api/map/chain/{c['id']}.json", get(f"/api/map/chain/{c['id']}"))
    put("api/readings.json", get("/api/readings"))
    warnings = []
    seen = {c["id"]: {n["id"] for n in c["nodes"]} for c in arch["chains"]}
    for r in get("/api/readings")["readings"]:
        reading = get(f"/api/reading/{r['id']}")
        put(f"api/reading/{r['id']}.json", reading)
        for b in reading["branches"]:   # hidden since it was fixed: say so, never drop it silently
            if b["end"] not in seen.get(b["chain"], ()):
                warnings.append(f"reading {r['id']}: the end {b['end']} of chain {b['chain']} "
                                "is no longer visible (hidden)")
    for w in warnings:
        print("warning:", w, file=sys.stderr)
    images = 0
    for c in arch["chains"]:
        for n in c["nodes"]:
            if not n.get("url"):   # a private seed
                continue
            src = store.node_image(c["id"], n["id"])
            for w in widths:
                dest = out / "img" / c["id"] / f"{n['id']}-{w}.jpg"
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(_jpeg(c["id"], n["id"], src, w), dest)
            images += 1
    # the pages: /chains is the front page; the legal pages must be reachable in the archive too
    for route, name in (("/chains", "index.html"), ("/screen", "screen.html"),
                        ("/impressum", "impressum.html"), ("/privacy", "privacy.html")):
        r = web.get(route)
        if r.status_code != 200:
            raise RuntimeError(f"{route} answered {r.status_code}" +
                               (": its template is needed" if route in ("/impressum", "/privacy") else ""))
        (out / name).write_text(static_html(route, r.get_data(as_text=True)), encoding="utf-8")
    shutil.copytree(ROOT / "static", out / "static",
                    ignore=shutil.ignore_patterns("admin.js", "participate.js", "curate.js", "curate.css"))   # nobody takes part or curates
    put("static.json", {"made_at": now(), "widths": list(widths), "chains": len(arch["chains"]),
                        "images": images, "model": amap.get("model"),
                        "default_reading": None,   # which reading the copy opens with: Ting decides
                        "warnings": warnings,
                        "urls": "/api/X -> api/X.json; /img/<cid>/<nid>.png?w=W -> img/<cid>/<nid>-W.jpg"})
    return out


# ------------------------------------------------------------------------- CLI
def cli_add_seed(args: list[str]) -> None:
    private = "--private" in args
    for p in (a for a in args if a != "--private"):
        chain = store.create_chain(Path(p).stem, to_png(Path(p).read_bytes()), private=private)
        print(f"created chain {chain['id']} ({chain['title']}) from {p}"
              + (" (private seed)" if private else ""))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "add-seed":
        cli_add_seed(sys.argv[2:])
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "embed":
        n = embed_pending(verbose=True)
        print(f"embedded {n} steps with {embed_score.MODEL_NAME}" if n else
              "nothing to embed (or no model: set SCORER=siglip2 and install requirements-score.txt)")
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] == "export-csv":
        out = Path(sys.argv[2])
        with open(out, "w", encoding="utf-8", newline="") as f:
            print(f"{export.write_csv(store, f, app.secret_key)} rows written to {out}")
        events = out.with_name(f"{out.stem}-events.csv")   # beside it: research-final-events.csv
        with open(events, "w", encoding="utf-8", newline="") as f:
            print(f"{export.write_events_csv(store, f, app.secret_key)} events written to {events}")
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] == "export-bundle":
        print(f"archive written to {export.write_bundle(store, Path(sys.argv[2]), app.secret_key)}")
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "close-all":
        print(f"closed {store.close_all()} chains; no image is held any more")
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] == "export-static":
        try:
            print(f"static archive written to {export_static(Path(sys.argv[2]))}")
        except RuntimeError as e:
            sys.exit(f"export-static: {e}")
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] == "backup":
        store.backup(Path(sys.argv[2]))
        print(f"database copied to {sys.argv[2]} (images are in {DATA_DIR}/chains and {DATA_DIR}/drafts)")
        sys.exit(0)
    start_background()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5070)),
            debug=False, threaded=True)
