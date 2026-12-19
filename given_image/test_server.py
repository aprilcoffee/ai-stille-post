"""What the public, a participant and the admin may see of open and closed chains.
Run: pytest given_image/test_server.py   (needs flask: the given-image environment)"""
import os
import tempfile

# before server is imported: it reads these at import time
os.environ.update(DATA_DIR=tempfile.mkdtemp(), GENERATOR="fake", SCORER="off", ADMIN_TOKEN="secret",
                  DEMO="0", ARCHIVE_PUBLIC="1", MAX_DEPTH="2", MAX_CHAIN_DAYS="0", DAILY_GENERATIONS="0",
                  GENERATIONS_PER_IP_HOUR="0", TRUSTED_PROXIES="1")

import server  # noqa: E402

SEED = server.generator._fake("a seed", "1:1")   # a real PNG: the static copy makes JPEGs of it

SECRET = ("prompt", "url", "score", "scores", "title", "w", "h")


def client(agree=True):
    c = server.app.test_client()
    c.get("/")   # a participant id in the session
    if agree:
        assert c.post("/api/consent", json={"version": server.CONSENT_VERSION}).get_json() == {"ok": True}
    return c


def pass_on(c, words):
    assert c.get("/api/given").get_json()["given"]
    r = c.post("/api/generate", json={"prompt": words})
    assert r.status_code == 200, r.get_json()
    did = r.get_json()["drafts"][0]["id"]
    assert c.post("/api/submit", json={"draft_id": did}).status_code == 200


def leaks(d):
    """Every secret key found anywhere in a JSON value."""
    if isinstance(d, dict):
        return {k for k in d if k in SECRET and d[k] is not None} | set().union(*map(leaks, d.values()))
    if isinstance(d, list):
        return set().union(set(), *map(leaks, d))
    return set()


def test_open_chain_is_shape_only_then_whole_when_closed():
    chain = server.store.create_chain("a seed title", SEED)
    cid, seed = chain["id"], chain["seed"]
    stranger, p1, p2 = client(), client(), client()

    pass_on(p1, "first words")
    step1 = [n for n in server.store.load_chain(cid)["nodes"].values() if n["depth"] == 1][0]["id"]

    # open: the public gets the shape only, nowhere an image, words, score, title or place
    arch = stranger.get("/api/archive").get_json()["chains"][0]
    assert arch["shape"] and not leaks(arch)
    assert {n["id"] for n in arch["nodes"]} == {seed, step1}
    m = stranger.get("/api/map").get_json()["chains"][0]
    assert m["shape"] and "title" not in m and all(n[3:] == [None] * 6 for n in m["nodes"])
    one = stranger.get(f"/api/map/chain/{cid}").get_json()
    assert one["shape"] and not leaks(one) and len(one["items"]) == 2
    assert stranger.get(f"/img/{cid}/{seed}.png").status_code == 404
    assert stranger.get(f"/img/{cid}/{step1}.png").status_code == 404

    # the participant still sees the image they passed on (the hand-over)
    assert p1.get(f"/img/{cid}/{seed}.png").status_code == 200
    # the next participant sees what they are given, nothing before it
    assert p2.get("/api/given").get_json()["given"]["url"] == f"/img/{cid}/{step1}.png"
    assert p2.get(f"/img/{cid}/{step1}.png").status_code == 200
    assert p2.get(f"/img/{cid}/{seed}.png").status_code == 404
    # admin sees everything
    adm = stranger.get("/api/archive", headers={"X-Admin-Token": "secret"}).get_json()["chains"][0]
    assert not adm.get("shape") and adm["title"] == "a seed title"

    # MAX_DEPTH=2: the second step closes the chain, and all of it is public
    pass_on(p2, "second words")
    assert server.store.load_chain(cid)["status"] == "closed"
    server.archive_ix.checked, server.atlas.payload = 0, None   # the map's caches (up to 20 s in use)
    arch = stranger.get("/api/archive").get_json()["chains"][0]
    assert not arch.get("shape") and arch["title"] == "a seed title"
    assert arch["closed_by"] == "depth" and arch["closed_at"]
    assert {n["prompt"] for n in arch["nodes"]} == {None, "first words", "second words"}
    m = stranger.get("/api/map").get_json()["chains"][0]
    assert "shape" not in m and all(n[3] is not None for n in m["nodes"])
    assert stranger.get(f"/img/{cid}/{step1}.png").status_code == 200


def test_paused_payload():
    server.store.daily_generations = server.store.generations_on(server.store_today()) + 1   # 1 left
    try:
        c = client()
        server.store.create_chain("b", SEED)
        assert c.get("/api/given").get_json()["given"]                    # 1 left, none held
        g = client().get("/api/given").get_json()
        assert {k: g[k] for k in ("given", "day_left", "paused")} == {"given": None, "day_left": 1, "paused": "day"}
    finally:
        server.store.daily_generations = 0
        server.store.clear_assignments()


def test_day_used_up_releases_an_empty_lease():
    server.store.daily_generations = server.store.generations_on(server.store_today()) + 1
    try:
        server.store.create_chain("c", SEED)
        c = client()
        assert c.get("/api/given").get_json()["given"]
        server.store.daily_generations -= 1                                # the day is used up
        g = c.get("/api/given").get_json()
        assert {k: g[k] for k in ("given", "day_left", "paused")} == {"given": None, "day_left": 0, "paused": "day"}
        assert not server.store.assignments()
    finally:
        server.store.daily_generations = 0
        server.store.clear_assignments()


def test_journey_routes_are_gone():
    c = client()
    for path in ("/api/journey/x", "/api/journey/elsewhere", "/api/archive/random"):
        assert c.get(path).status_code == 404


def test_exports_are_admin_only():
    c = client()
    assert c.get("/api/admin/export.csv").status_code == 403
    r = c.get("/api/admin/export.csv", headers={"X-Admin-Token": "secret"})
    assert r.status_code == 200 and r.data.decode().startswith("chain,chain_status,draft")
    r = c.get("/api/admin/export.zip", headers={"X-Admin-Token": "secret"})
    assert r.status_code == 200 and r.data[:2] == b"PK"
    r.close()


TAKEN_DOWN = "zebracrossingwords"   # must never reach anything public


def test_taking_down_one_step_keeps_the_chain():
    adm = {"X-Admin-Token": "secret"}
    server.store.close_all()   # earlier tests' chains: only this one is given out
    cid = server.store.create_chain("d", SEED)["id"]
    p1, p2, stranger = client(), client(), client()
    pass_on(p1, f"the words {TAKEN_DOWN}")
    step1 = [n for n in server.store.load_chain(cid)["nodes"].values() if n["depth"] == 1][0]["id"]
    r = stranger.post(f"/api/admin/nodes/{cid}/{step1}", json={"redact_text": True, "redact_image": True},
                      headers=adm)
    assert r.status_code == 200
    assert p2.get("/api/given").get_json()["given"] is None   # its only end: a taken-down image is not given
    # undo the image, give step 1 on, close the chain (MAX_DEPTH=2), take the image down again
    stranger.post(f"/api/admin/nodes/{cid}/{step1}", json={"redact_image": False}, headers=adm)
    server.store.clear_assignments()
    pass_on(p2, "the next words")
    stranger.post(f"/api/admin/nodes/{cid}/{step1}", json={"redact_image": True}, headers=adm)
    assert server.store.load_chain(cid)["status"] == "closed"
    server.archive_ix.checked, server.atlas.payload = 0, None

    arch = [c for c in stranger.get("/api/archive").get_json()["chains"] if c["id"] == cid][0]
    n1 = [n for n in arch["nodes"] if n["id"] == step1][0]
    n2 = [n for n in arch["nodes"] if n["depth"] == 2][0]
    assert n1["redacted"] == ["text", "image"] and n1["prompt"] is n1["url"] is n1["scores"] is None
    assert n2["prompt"] == "the next words" and n2["url"]          # what came after stays public
    one = stranger.get(f"/api/map/chain/{cid}").get_json()
    assert [it["depth"] for it in one["items"]] == [0, 1, 2]
    m = [c for c in stranger.get("/api/map").get_json()["chains"] if c["id"] == cid][0]
    assert [n[3:] for n in m["nodes"] if n[0] == step1] == [[None] * 6]
    assert stranger.get(f"/img/{cid}/{step1}.png").status_code == 404
    assert stranger.get(f"/img/{cid}/{step1}.png", headers=adm).status_code == 200
    for path in ("/api/archive", "/api/map", f"/api/map/chain/{cid}"):
        assert TAKEN_DOWN not in stranger.get(path).get_data(as_text=True)
    # admin and research keep the words
    assert TAKEN_DOWN in stranger.get("/api/archive", headers=adm).get_data(as_text=True)
    csv_text = stranger.get("/api/admin/export.csv", headers=adm).get_data(as_text=True)
    assert TAKEN_DOWN in csv_text and "text image" in csv_text


def test_hiding_needs_the_key_and_a_seed_is_never_hidden():
    adm = {"X-Admin-Token": "secret"}
    chain = server.store.create_chain("e", SEED)
    c = client()
    assert c.post(f"/api/admin/nodes/{chain['id']}/{chain['seed']}", json={"redact_image": True},
                  headers=adm).status_code == 200                 # a seed's image can be taken down
    assert c.post(f"/api/admin/nodes/{chain['id']}/{chain['seed']}", json={"hidden": True},
                  headers=adm).status_code == 400
    assert server.store.load_chain(chain["id"])["nodes"][chain["seed"]]["redact_image"]
    c.post(f"/api/admin/nodes/{chain['id']}/{chain['seed']}", json={"redact_image": False}, headers=adm)


def test_generations_per_ip():
    server.GENERATIONS_PER_IP_HOUR = 2
    try:
        server.store.create_chain("f", SEED)
        here, there = {"X-Forwarded-For": "203.0.113.7"}, {"X-Forwarded-For": "198.51.100.9"}
        a, b = client(), client()
        assert a.get("/api/given").get_json()["given"] and b.get("/api/given").get_json()["given"]
        for _ in range(2):
            assert a.post("/api/generate", json={"prompt": "w"}, headers=here).status_code == 200
        r = a.post("/api/generate", json={"prompt": "w"}, headers=here)
        assert r.status_code == 429 and r.get_json()["limit"] == "ip"
        r = b.post("/api/generate", json={"prompt": "w"}, headers=here)       # another person, same place
        assert r.status_code == 429
        assert b.post("/api/generate", json={"prompt": "w"}, headers=there).status_code == 200
        assert "203.0.113.7" not in str(server.store.db.execute("SELECT * FROM hits").fetchall())
    finally:
        server.GENERATIONS_PER_IP_HOUR = 0
        server.store.clear_assignments()


def test_exempt_address():
    server.GENERATIONS_PER_IP_HOUR, server.RATE_EXEMPT_IPS = 1, {"192.0.2.1"}
    try:
        server.store.create_chain("g", SEED)
        venue = {"X-Forwarded-For": "192.0.2.1"}
        a = client()
        assert a.get("/api/given").get_json()["given"]
        for _ in range(3):   # over the hourly limit of 1, from the venue
            assert a.post("/api/generate", json={"prompt": "w"}, headers=venue).status_code == 200
    finally:
        server.GENERATIONS_PER_IP_HOUR, server.RATE_EXEMPT_IPS = 0, set()
        server.store.clear_assignments()


def test_healthz():
    r = client().get("/healthz")
    d = r.get_json()
    assert r.status_code == 200 and d["ok"] and d["db"] and d["phase"] == "running"
    assert set(d) == {"ok", "db", "phase", "scorer", "daily_generations", "generations_today"}


def test_a_failed_generation_tells_the_public_nothing(monkeypatch):
    def boom(prompt, aspect):
        raise RuntimeError("Image generation failed (402): raw provider text with account details")
    monkeypatch.setitem(server.generator.GENERATORS, "comfy", boom)
    monkeypatch.setenv("GENERATOR", "comfy")
    server.store.create_chain("h", SEED)
    c = client()
    left = c.get("/api/given").get_json()["drafts_left"]
    r = c.post("/api/generate", json={"prompt": "w"})
    assert r.status_code == 502 and "raw provider" not in r.get_data(as_text=True)
    assert c.get("/api/given").get_json()["drafts_left"] == left          # given back
    server.store.clear_assignments()


def test_closed_by_and_being_described():
    adm = {"X-Admin-Token": "secret"}
    cid = server.store.create_chain("i", SEED)["id"]
    holder, stranger = client(), client()
    server.store.close_all()                     # only chain "i" open from here
    server.store.save_chain({**server.store.load_chain(cid), "status": "open"})
    assert holder.get("/api/given").get_json()["given"]["url"].startswith(f"/img/{cid}/")
    arch = {c["id"]: c for c in stranger.get("/api/archive").get_json()["chains"]}
    assert [n["being_described"] for n in arch[cid]["nodes"]] == [True]
    stranger.post(f"/api/admin/chains/{cid}", json={"status": "closed"}, headers=adm)
    c = {c["id"]: c for c in stranger.get("/api/archive").get_json()["chains"]}[cid]
    assert c["closed_by"] == "hand" and c["closed_at"]
    stranger.post(f"/api/admin/chains/{cid}", json={"status": "open"}, headers=adm)
    c = {c["id"]: c for c in stranger.get("/api/archive", headers=adm).get_json()["chains"]}[cid]
    assert c["status"] == "open" and c["closed_by"] is None
    server.store.clear_assignments()


def test_consent_before_any_words_leave():
    server.store.create_chain("j", SEED)
    c = client(agree=False)
    g = c.get("/api/given").get_json()
    assert g["given"] and g["consent"] == {"version": server.CONSENT_VERSION, "agreed": False}
    r = c.post("/api/generate", json={"prompt": "w"})
    assert r.status_code == 403 and r.get_json()["limit"] == "consent"
    assert c.get("/api/given").get_json()["drafts_left"] == g["drafts_left"]   # nothing counted
    assert c.post("/api/consent", json={"version": "an-old-one"}).status_code == 409
    assert c.post("/api/consent", json={"version": server.CONSENT_VERSION}).status_code == 200
    assert c.get("/api/given").get_json()["consent"]["agreed"] is True
    assert c.post("/api/generate", json={"prompt": "w"}).status_code == 200
    # a new version asks again
    old, server.CONSENT_VERSION = server.CONSENT_VERSION, "draft-2"
    try:
        assert c.post("/api/generate", json={"prompt": "w"}).get_json()["limit"] == "consent"
    finally:
        server.CONSENT_VERSION = old
        server.store.clear_assignments()
    assert c.get("/impressum").status_code == 200 and c.get("/privacy").status_code == 200


def test_no_page_loads_fonts_from_elsewhere():
    # a font from Google sends every visitor's IP there (LG Muenchen I, 2022): all fonts are ours
    names = [t for t in server.app.jinja_env.list_templates() if t.endswith(".html")]
    assert {"base.html", "participate.html", "chains.html", "screen.html", "admin.html"} <= set(names)
    with server.app.test_request_context("/"):
        for t in names:
            html = server.render_template(t, consent_version="x")
            assert "fonts.googleapis" not in html and "fonts.gstatic" not in html, t
    css = "".join(f.read_text(encoding="utf-8") for f in (server.ROOT / "static").glob("*.css"))
    assert "googleapis" not in css and "gstatic" not in css and "@import" not in css


def test_archive_phase():
    server.ARCHIVE_PHASE = True
    try:
        c, adm = client(agree=False), {"X-Admin-Token": "secret"}
        assert c.get("/").status_code == 302 and c.get("/").location.endswith("/chains")
        assert c.get("/api/given").status_code == 410
        assert c.post("/api/consent", json={"version": server.CONSENT_VERSION}).status_code == 410
        assert c.get("/privacy").status_code == 200
        assert c.post("/api/generate", json={"prompt": "x"}).status_code == 410
        assert c.get("/draft/abc.png").status_code == 410
        assert c.post("/api/admin/chains/x", json={"status": "open"}, headers=adm).status_code == 410
        assert c.post("/api/admin/nodes/x/y", json={"hidden": True}, headers=adm).status_code == 404  # allowed, no such step
        assert c.get("/api/archive").status_code == 200
        assert c.get("/api/admin/export.csv", headers=adm).status_code == 200
    finally:
        server.ARCHIVE_PHASE = False


def test_close_all_then_static_copy(tmp_path):   # last: it closes every chain
    import json
    import random
    import pytest
    server.store.given_for("someone")
    with pytest.raises(RuntimeError, match="still open"):
        server.export_static(tmp_path)
    assert server.store.close_all() >= 1 and not server.store.assignments()
    with pytest.raises(RuntimeError, match="no place on the map"):
        server.export_static(tmp_path)
    rows = server.store.nodes_without_embedding(server.embed_score.MODEL_NAME)
    server.store.put_embeddings(server.embed_score.MODEL_NAME,
                                [(r["id"], "image", [random.random() for _ in range(8)]) for r in rows])
    server.archive_ix.checked, server.atlas.payload = 0, None

    out = server.export_static(tmp_path / "site")
    arch = json.loads((out / "api/archive.json").read_text(encoding="utf-8"))
    amap = json.loads((out / "api/map.json").read_text(encoding="utf-8"))
    assert arch["chains"] and not any(c.get("shape") for c in arch["chains"] + amap["chains"])
    assert amap["measured"]
    for c in amap["chains"]:
        assert (out / f"api/map/chain/{c['id']}.json").exists()
    public = [(c["id"], n["id"]) for c in arch["chains"] for n in c["nodes"] if n.get("url")]
    jpgs = {p.relative_to(out / "img").as_posix() for p in (out / "img").rglob("*.jpg")}
    assert jpgs == {f"{cid}/{nid}-{w}.jpg" for cid, nid in public for w in server.STATIC_WIDTHS}
    for page in ("index.html", "screen.html", "impressum.html", "privacy.html"):
        html = (out / page).read_text(encoding="utf-8")
        assert "data-static" in html and 'href="/' not in html and 'src="/' not in html
        assert "googleapis" not in html and "gstatic" not in html
    assert (out / "static/fonts.css").exists() and len(list((out / "static/fonts").glob("*.woff2"))) == 10
    assert len(list((out / "static/fonts").glob("OFL-*.txt"))) == 3
    assert not (out / "static/participate.js").exists() and not (out / "static/admin.js").exists()
    with pytest.raises(RuntimeError, match="Google"):
        server.static_html("/x", '<html lang="en"><link href="https://fonts.googleapis.com/css2">')
    with pytest.raises(RuntimeError, match="cannot serve"):
        server.static_html("/x", '<html lang="en"><a href="/admin">')
    meta = json.loads((out / "static.json").read_text(encoding="utf-8"))
    assert meta["images"] == len(public) and not (out / "drafts").exists()
    for f in out.rglob("*.json"):
        assert TAKEN_DOWN not in f.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="not empty"):
        server.export_static(out)
