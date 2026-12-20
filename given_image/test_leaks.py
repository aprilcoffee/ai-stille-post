"""Leak audit: plant unique markers in every private field of a small six-month archive, then look
for them in everything the public can get, while the run is live and in the static copy after it.
Run: pytest given_image/test_leaks.py   (needs flask: the given-image environment)"""
import hashlib
import hmac
import json
import random
import re
import zipfile
from pathlib import Path

import pytest

from test_server import SEED, client, pass_on, server   # same environment as test_server (set at import)

OPEN_WORDS = "zqopenwordsq"        # passed on in a chain that stays open
ABANDONED = "zqabandoneddraftq"    # a draft made, never chosen
CURATOR = "zqcuratornoteq"
BRANCH = "zqbranchnoteq"
RAW_ERROR = "zqrawprovidererrorq"
ADMIN_TOKEN = "zqadmintokenq"
SECRET_KEY = "zqsecretkeyq"
API_KEYS = {"COMFY_API_KEY": "zqcomfykeyq", "STABILITY_API_KEY": "zqstabilitykeyq"}   # what .env holds
IP = "203.0.113.77"                # TEST-NET-3: a documentation address
THIRD_PARTY = re.compile(r"googleapis|gstatic|cdn\.|cdnjs|jsdelivr|unpkg|cloudflare|typekit|fontawesome", re.I)


@pytest.fixture
def world(tmp_path, monkeypatch):
    from atlas import Atlas
    from journey import ArchiveIndex
    from store import Store
    st = Store(tmp_path / "data", max_drafts=2, max_depth=2, max_chain_days=0, daily_generations=0)
    ix = ArchiveIndex(st)
    monkeypatch.setattr(server, "store", st)
    monkeypatch.setattr(server, "archive_ix", ix)
    monkeypatch.setattr(server, "atlas", Atlas(st, ix, lambda: server.embed_score.MODEL_NAME))
    monkeypatch.setattr(server.embed_score, "MODE", "fake")
    monkeypatch.setattr(server, "ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setattr(server.app, "secret_key", SECRET_KEY)
    for k, v in API_KEYS.items():
        monkeypatch.setenv(k, v)
    adm = {"X-Admin-Token": ADMIN_TOKEN}
    admin = server.app.test_client()
    here = {"environ_base": {"REMOTE_ADDR": IP}}   # every participant comes from one address

    # a public chain and a private seed, both walked to the end (MAX_DEPTH 2); a draft never chosen
    pub = st.create_chain("harbour", SEED)
    priv = st.create_chain("stairs", SEED, private=True)
    walker = client()
    walker.get("/api/given", **here)
    lost = client()
    assert lost.get("/api/given", **here).get_json()["given"]
    assert lost.post("/api/generate", json={"prompt": ABANDONED}, **here).status_code == 200
    lost.post("/api/skip", **here)                   # gave it back without choosing
    for i in range(8):
        x = client()
        if not x.get("/api/given", **here).get_json()["given"]:
            break
        pass_on(x, f"closed words {i}")
    assert all(c["status"] == "closed" for c in st.all_chains())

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
    return {"store": st, "tmp": tmp_path, "adm": adm, "open": open_chain["id"], "priv": priv,
            "private": private, "abandoned_draft": next(d["id"] for d in st.all_drafts() if d["prompt"] == ABANDONED)}


def public_gets(st):
    """Every GET route anyone may ask for, filled with every id the archive has."""
    chains = st.all_chains()
    fill = {"cid": [c["id"] for c in chains],
            "nid": sorted({n for c in chains for n in c["nodes"]}),
            "rid": [r["id"] for r in st.readings()],
            "did": [d["id"] for d in st.all_drafts()]}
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
        if path.startswith(("/img/", "/draft/")):
            nid = path.rsplit("/", 1)[-1].removesuffix(".png")
            if path.startswith("/draft/") or nid in open_ids or nid == priv_seed:
                assert r.status_code == 404, path   # open chain images, private seeds, drafts: nobody else's
            continue
        body = r.get_data(as_text=True)
        seen += 1
        for m in forbidden:
            assert m not in body, (path, m)
        assert "curator_note" not in body and "branch_note" not in body, path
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
