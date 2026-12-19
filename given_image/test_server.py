"""What the public, a participant and the admin may see of open and closed chains.
Run: pytest given_image/test_server.py   (needs flask: the given-image environment)"""
import os
import tempfile

# before server is imported: it reads these at import time
os.environ.update(DATA_DIR=tempfile.mkdtemp(), GENERATOR="fake", SCORER="off", ADMIN_TOKEN="secret",
                  DEMO="0", ARCHIVE_PUBLIC="1", MAX_DEPTH="2", MAX_CHAIN_DAYS="0", DAILY_GENERATIONS="0")

import server  # noqa: E402

SEED = server.generator._fake("a seed", "1:1")   # a real PNG: the static copy makes JPEGs of it

SECRET = ("prompt", "url", "score", "scores", "title", "w", "h")


def client():
    c = server.app.test_client()
    c.get("/")   # a participant id in the session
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
        assert client().get("/api/given").get_json() == {"given": None, "day_left": 1, "paused": "day"}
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
        assert c.get("/api/given").get_json() == {"given": None, "day_left": 0, "paused": "day"}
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


def test_archive_phase():
    server.ARCHIVE_PHASE = True
    try:
        c, adm = client(), {"X-Admin-Token": "secret"}
        assert c.get("/").status_code == 302 and c.get("/").location.endswith("/chains")
        assert c.get("/api/given").status_code == 410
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
    meta = json.loads((out / "static.json").read_text(encoding="utf-8"))
    assert meta["images"] == len(public) and not (out / "drafts").exists()
    with pytest.raises(RuntimeError, match="not empty"):
        server.export_static(out)
