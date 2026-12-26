"""Leak audit: plant unique markers in every private field of a small six-month archive, then look
for them in everything the public can get, while the run is live and in the static copy after it.
Run: pytest given_image/test_leaks.py   (needs flask: the given-image environment)"""
import hashlib
import io
import hmac
import json
import random
import re
import zipfile
from pathlib import Path

import pytest

from test_server import SEED, client, pass_on, server   # same environment as test_server (set at import)

OPEN_WORDS = "zqopenwordsq"        # passed on in a chain that stays open
ABANDONED = "zqabandoneddraftq"    # an image whose chain was closed while it was being made
CURATOR = "zqcuratornoteq"
BRANCH = "zqbranchnoteq"
RAW_ERROR = "zqrawprovidererrorq"
ADMIN_TOKEN = "zqadmintokenq"
SECRET_KEY = "zqsecretkeyq"
API_KEYS = {"COMFY_API_KEY": "zqcomfykeyq", "STABILITY_API_KEY": "zqstabilitykeyq"}   # what .env holds
IP = "203.0.113.77"                # TEST-NET-3: a documentation address
THIRD_PARTY = re.compile(r"googleapis|gstatic|cdn\.|cdnjs|jsdelivr|unpkg|cloudflare|typekit|fontawesome", re.I)


META = "zqmetadataq"                # what a provider writes into its files (Comfy: the whole workflow)


def dirty(prompt, aspect):
    """A provider's PNG as it comes: text chunks with the words and seed, EXIF, an ICC profile."""
    from PIL import Image, PngImagePlugin
    img = Image.open(io.BytesIO(server.generator._fake(prompt, aspect)))
    info = PngImagePlugin.PngInfo()
    info.add_text("prompt", f'{{"text": "{prompt}", "seed": 1234, "{META}": 1}}')
    info.add_itxt("workflow", META)
    exif = Image.Exif()
    exif[0x010E] = META   # ImageDescription
    buf = io.BytesIO()
    img.save(buf, "PNG", pnginfo=info, exif=exif, icc_profile=b"\0" * 128 + META.encode())
    return buf.getvalue()


def png_chunks(data: bytes) -> set:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    out, i = set(), 8
    while i < len(data):
        n = int.from_bytes(data[i:i + 4], "big")
        out.add(data[i + 4:i + 8].decode("latin-1"))
        i += 12 + n
    return out


def jpeg_segments(data: bytes) -> set:
    """Marker bytes before the image data: APP1 (0xE1) is EXIF/XMP, APP2 (0xE2) ICC, 0xFE a comment."""
    assert data[:2] == b"\xff\xd8"
    out, i = set(), 2
    while i < len(data) and data[i] == 0xFF and data[i + 1] != 0xDA:
        out.add(data[i + 1])
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return out


PIXELS_ONLY = {"IHDR", "IDAT", "IEND"}
JPEG_META = {0xE1, 0xE2, 0xED, 0xFE}   # EXIF/XMP, ICC, IPTC, comment


def clean(data: bytes) -> bool:
    if data[:2] == b"\xff\xd8":
        return not jpeg_segments(data) & JPEG_META and META.encode() not in data
    return png_chunks(data) <= PIXELS_ONLY and META.encode() not in data


@pytest.fixture
def world(tmp_path, monkeypatch, capsys):
    from atlas import Atlas
    from journey import ArchiveIndex
    from store import Store
    st = Store(tmp_path / "data", max_depth=2, max_chain_days=0, daily_generations=0)
    ix = ArchiveIndex(st)
    monkeypatch.setattr(server, "store", st)
    monkeypatch.setattr(server, "archive_ix", ix)
    monkeypatch.setattr(server, "atlas", Atlas(st, ix, lambda: server.embed_score.MODEL_NAME))
    monkeypatch.setattr(server.embed_score, "MODE", "fake")
    monkeypatch.setattr(server, "ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setattr(server.app, "secret_key", SECRET_KEY)
    for k, v in API_KEYS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setitem(server.generator.GENERATORS, "fake", dirty)
    assert png_chunks(dirty("w", "1:1")) - PIXELS_ONLY >= {"tEXt", "iTXt", "eXIf", "iCCP"}
    adm = {"X-Admin-Token": ADMIN_TOKEN}
    admin = server.app.test_client()
    here = {"environ_base": {"REMOTE_ADDR": IP}}   # every participant comes from one address

    # a public chain and a private seed, both walked to the end (MAX_DEPTH 2)
    pub = st.create_chain("harbour", SEED)
    priv = st.create_chain("stairs", SEED, private=True)
    walker = client()
    walker.get("/api/given", **here)
    for i in range(8):
        x = client()
        if not x.get("/api/given", **here).get_json()["given"]:
            break
        pass_on(x, f"closed words {i}")
    st.clear_assignments()   # who only looked: their time runs out, and the chain they held closes
    st.close_due()
    assert all(c["status"] == "closed" for c in st.all_chains())

    # an image that could not go on: its chain was closed by hand while it was being made
    cut = st.create_chain("cut", SEED)
    lost = client()
    assert lost.get("/api/given", **here).get_json()["given"]

    def closing(prompt, aspect):
        st.save_chain({**st.load_chain(cut["id"]), "status": "closed"})
        return dirty(prompt, aspect)
    monkeypatch.setitem(server.generator.GENERATORS, "fake", closing)
    r = lost.post("/api/generate", json={"prompt": ABANDONED}, **here)
    assert r.status_code == 409 and "did not go on" in r.get_json()["error"]
    monkeypatch.setitem(server.generator.GENERATORS, "fake", dirty)

    # a raw provider error, logged by kind only
    def boom(prompt, aspect):
        raise RuntimeError(f"Image generation failed (402): {RAW_ERROR}")
    open_chain = st.create_chain("late", SEED)
    monkeypatch.setitem(server.generator.GENERATORS, "comfy", boom)
    monkeypatch.setenv("GENERATOR", "comfy")
    failing = client()
    failing.get("/api/given", **here)
    assert failing.post("/api/generate", json={"prompt": "w"}, **here).status_code == 502
    monkeypatch.setenv("GENERATOR", "fake")
    failing.post("/api/skip", **here)
    st.clear_assignments()

    # an open chain with words in it, and someone holding its end right now
    pass_on(client(), OPEN_WORDS)
    holder = client()
    assert holder.get("/api/given", **here).get_json()["given"]

    # curation on the closed chains: notes, marks, a fixed reading
    end = st.leaves(st.load_chain(pub["id"]))[0]["id"]
    assert admin.post(f"/api/admin/nodes/{pub['id']}/{end}", headers=adm,
                      json={"curator_note": CURATOR, "branch_note": BRANCH}).status_code == 200
    for ch in (pub, priv):
        for n in st.leaves(st.load_chain(ch["id"])):
            admin.post("/api/admin/reading/draft/mark", headers=adm, json={"chain": ch["id"], "end": n["id"], "mark": "keep"})
    admin.post("/api/admin/reading/draft", json={"title": "First", "intro": "Kept."}, headers=adm)
    assert admin.post("/api/admin/reading/draft/fix", headers=adm).status_code == 200

    pids = {n["author"] for c in st.all_chains() for n in c["nodes"].values() if n.get("author")}
    pids |= {d["participant"] for d in st.all_drafts()} | set(st.all_consents())
    pids |= {e["participant"] for e in st.all_events() if e["participant"]}
    assert len(pids) >= 5 and st.all_events() and st.all_consents()
    ip_hash = hmac.new(SECRET_KEY.encode(), IP.encode(), hashlib.sha256).hexdigest()[:16]
    private = {CURATOR, BRANCH, RAW_ERROR, ABANDONED, ADMIN_TOKEN, SECRET_KEY, IP, ip_hash,
               *API_KEYS.values(), *pids, *(d["id"] for d in st.all_drafts())}
    log = capsys.readouterr()
    return {"log": log.out + log.err, "store": st, "tmp": tmp_path, "adm": adm, "open": open_chain["id"], "priv": priv,
            "private": private, "abandoned_draft": next(d["id"] for d in st.all_drafts() if d["prompt"] == ABANDONED)}


def public_gets(st):
    """Every GET route anyone may ask for, filled with every id the archive has."""
    chains = st.all_chains()
    fill = {"cid": [c["id"] for c in chains],
            "nid": sorted({n for c in chains for n in c["nodes"]}),
            "rid": [r["id"] for r in st.readings()]}
    for rule in server.app.url_map.iter_rules():
        if "GET" not in rule.methods or rule.endpoint == "static" or rule.rule.startswith(("/admin", "/api/admin")):
            continue
        args = sorted(rule.arguments)
        combos = [{}]
        for a in args:
            combos = [{**c, a: v} for c in combos for v in fill[a]]
        for c in combos:
            path = rule.rule
            for a, v in c.items():
                path = re.sub(rf"<(?:\w+:)?{a}>", v, path)
            yield path


def test_live_run_leaks_nothing(world):
    st, anyone = world["store"], server.app.test_client()
    forbidden = world["private"] | {OPEN_WORDS}
    open_ids = set(st.load_chain(world["open"])["nodes"])
    priv_seed = world["priv"]["seed"]
    seen = 0
    for path in public_gets(st):
        r = anyone.get(path)
        if path.startswith("/img/"):
            nid = path.rsplit("/", 1)[-1].removesuffix(".png")
            if nid in open_ids or nid == priv_seed:
                assert r.status_code == 404, path   # open chain images, private seeds: nobody else's
            continue
        body = r.get_data(as_text=True)
        seen += 1
        for m in forbidden:
            assert m not in body, (path, m)
        assert "curator_note" not in body and "branch_note" not in body, path
        assert not re.search(r'"(scores?|similarity|match|to_seed)"', body), path   # for the research only
    assert seen >= 10


def test_archive_copy_leaks_nothing(world, capsys):
    st, tmp = world["store"], world["tmp"]
    st.close_all()
    rows = st.nodes_without_embedding(server.embed_score.MODEL_NAME)
    st.put_embeddings(server.embed_score.MODEL_NAME,
                      [(r["id"], k, [random.random() for _ in range(8)]) for r in rows for k in ("image", "text")])
    server.archive_ix.checked, server.atlas.payload = 0, None
    out = server.export_static(tmp / "site")
    files = [p for p in out.rglob("*") if p.is_file()]
    names = {p.relative_to(out).as_posix() for p in files}
    assert not any(n.startswith(("drafts", "data")) or n.endswith((".db", ".csv", ".env", ".zip")) for n in names)
    assert not any(n.startswith(f"img/{world['priv']['id']}/{world['priv']['seed']}-") for n in names)
    roots = {str(tmp), str(server.ROOT), str(server.DATA_DIR), str(Path.home())}
    roots |= {r.replace("\\", "/") for r in roots} | {json.dumps(r)[1:-1] for r in roots}   # as JSON escapes them
    for p in files:
        raw = p.read_bytes()
        text = raw.decode("utf-8", "replace")
        for m in world["private"] | roots:
            assert m not in text, (p.relative_to(out).as_posix(), m)
        if p.suffix in (".html", ".css", ".js", ".json"):
            assert not THIRD_PARTY.search(text), (p.name, THIRD_PARTY.search(text)[0])
            # anything loaded from elsewhere: <script src>, <link href>, <img src>, url(), @import
            loads = re.findall(r'(?:src|<link[^>]+href)\s*=\s*"(https?:[^"]+)"|url\(\s*["\']?(https?:[^)"\']+)|@import', text)
            assert not loads, (p.name, loads)
    for p in out.glob("api/**/*.json"):
        assert not re.search(r'"(scores?|similarity|match|to_seed)"', p.read_text(encoding="utf-8")), p
    # the words of the chain that was open are public now (the whole archive is revealed at the end)
    assert OPEN_WORDS in (out / "api/archive.json").read_text(encoding="utf-8")


def test_research_bundle_stays_private(world):
    """export.py writes what is kept, not what is published: admin only, never in the static copy.
    Its participants are keyed hashes in the CSVs, but archive.db and drafts/ keep the raw ids."""
    import export
    anyone = server.app.test_client()
    for path in ("/api/admin/export.zip", "/api/admin/export.csv", "/api/admin/events.csv"):
        assert anyone.get(path).status_code == 403, path
    z = export.write_bundle(world["store"], world["tmp"] / "bundle.zip", "key")
    with zipfile.ZipFile(z) as f:
        csvs = f.read("research.csv").decode() + f.read("events.csv").decode()
    st = world["store"]
    pids = {d["participant"] for d in st.all_drafts()} | {e["participant"] for e in st.all_events() if e["participant"]}
    for m in pids | {RAW_ERROR, IP, *API_KEYS.values(), ADMIN_TOKEN, SECRET_KEY}:
        assert m not in csvs, m


def test_log_keeps_no_words(world):
    log = world["log"]
    assert "[passed on]" in log and "chars=" in log
    for words in (OPEN_WORDS, ABANDONED, "closed words"):
        assert words not in log, words
    assert RAW_ERROR in log   # the provider's own error stays in the server log, for the admin


def test_images_carry_pixels_only(world):
    """Everything served comes from these files: the steps, the JPEG and thumbnail copies."""
    st, anyone = world["store"], server.app.test_client()
    files = [*st.chains_dir.rglob("*.png"), *st.drafts_dir.rglob("*.png")]
    assert len(files) >= 8
    for f in files:
        assert clean(f.read_bytes()), f
    pub = next(c for c in st.all_chains("closed") if not c.get("seed_private"))
    for nid in pub["nodes"]:
        assert clean(anyone.get(f"/img/{pub['id']}/{nid}.png").data)
        for w in (*server.JPEG_WIDTHS, *server.THUMB_WIDTHS):
            r = anyone.get(f"/img/{pub['id']}/{nid}.png?w={w}")
            assert r.status_code == 200 and clean(r.data), (nid, w)
    # an image stored before the files were cleaned: the copies made from it are clean anyway
    nid = next(n for n in pub["nodes"] if n != pub["seed"])
    st.node_image(pub["id"], nid).write_bytes(dirty("old", "1:1"))
    server._thumb.cache_clear()
    for w in (*server.JPEG_WIDTHS, *server.THUMB_WIDTHS):
        assert clean(anyone.get(f"/img/{pub['id']}/{nid}.png?w={w}").data), w


def test_static_jpegs_carry_pixels_only(world):
    st = world["store"]
    st.close_all()
    rows = st.nodes_without_embedding(server.embed_score.MODEL_NAME)
    st.put_embeddings(server.embed_score.MODEL_NAME, [(r["id"], "image", [random.random() for _ in range(8)]) for r in rows])
    server.archive_ix.checked, server.atlas.payload = 0, None
    out = server.export_static(world["tmp"] / "site")
    jpgs = list((out / "img").rglob("*.jpg"))
    assert jpgs and all(clean(p.read_bytes()) for p in jpgs)


def test_admin_cookie_keeps_no_token(monkeypatch):
    monkeypatch.setattr(server, "ADMIN_TOKEN", ADMIN_TOKEN)
    c = server.app.test_client()
    assert c.get(f"/admin?token={ADMIN_TOKEN}").status_code == 302
    cookie = c.get_cookie(server.app.config["SESSION_COOKIE_NAME"]).value
    data = server.app.session_interface.get_signing_serializer(server.app).loads(cookie)
    assert data.get("admin") and ADMIN_TOKEN not in json.dumps(data) and ADMIN_TOKEN not in cookie
    assert c.get("/admin").status_code == 200                    # the cookie alone lets the admin in
    monkeypatch.setattr(server, "ADMIN_TOKEN", "zqanothertokenq")
    assert c.get("/admin").status_code == 403                    # a new token ends the old session
