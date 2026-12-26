"""What the public, a participant and the admin may see of open and closed chains.
Run: pytest given_image/test_server.py   (needs flask: the given-image environment)"""
import os
import tempfile

import pytest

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
    d = r.get_json()
    assert set(d) == {"gone"} and set(d["gone"]) == {"given", "url", "words", "at"}   # not how deep, no title
    return d["gone"]


def leaks(d):
    """Every secret key found anywhere in a JSON value."""
    if isinstance(d, dict):
        return {k for k in d if k in SECRET and d[k] is not None} | set().union(*map(leaks, d.values()))
    if isinstance(d, list):
        return set().union(set(), *map(leaks, d))
    return set()


def test_open_chain_is_shape_only_then_whole_when_closed(monkeypatch):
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
    assert m["shape"] and "title" not in m and all(n[3:9] == [None] * 6 and n[9] in (True, False) for n in m["nodes"])
    one = stranger.get(f"/api/map/chain/{cid}").get_json()
    assert one["shape"] and not leaks(one) and len(one["items"]) == 2
    assert stranger.get(f"/img/{cid}/{seed}.png").status_code == 404
    assert stranger.get(f"/img/{cid}/{step1}.png").status_code == 404

    # the participant still sees the image they passed on (the hand-over)
    assert p1.get(f"/img/{cid}/{seed}.png").status_code == 200
    # their own image for the look, then it is closed to them too
    assert p1.get(f"/img/{cid}/{step1}.png").status_code == 200
    with monkeypatch.context() as m:
        m.setattr(server, "LOOK_SECONDS", -1)
        assert p1.get(f"/img/{cid}/{step1}.png").status_code == 404
        assert p1.get("/api/given").get_json()["gone"]["url"] is None
    # the next participant sees what they are given, nothing before it
    given = p2.get("/api/given").get_json()["given"]
    assert given["url"] == f"/img/{cid}/{step1}.png"
    assert set(given) == {"url", "waited_days", "expires_in"}   # not its depth: how much came before stays unknown
    assert p2.get(f"/img/{cid}/{step1}.png").status_code == 200
    assert p2.get(f"/img/{cid}/{seed}.png").status_code == 404
    # admin sees everything
    adm = stranger.get("/api/archive", headers={"X-Admin-Token": "secret"}).get_json()["chains"][0]
    assert not adm.get("shape") and adm["title"] == "a seed title" and "scores" in adm["nodes"][0]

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


def test_the_return_is_told_once_and_only_to_who_wrote(monkeypatch):
    server.store.clear_assignments()
    server.store.close_all()
    cid = server.store.create_chain("returning", SEED)["id"]
    c = server.store.load_chain(cid)
    c["nodes"][c["seed"]]["created_at"] -= 3.5 * 86400
    server.store.save_chain(c)
    p1, p2, stranger = client(), client(), client()
    assert p1.get("/api/given").get_json()["given"]["waited_days"] == 3
    pass_on(p1, "first words")
    step = next(n["id"] for n in server.store.load_chain(cid)["nodes"].values() if n["depth"] == 1)

    # open: nobody is told anything, also not that it is still open
    assert p1.get("/api/given?next=1").get_json()["given"] is None
    assert [x.get("/api/given").get_json()["returned"] for x in (p1, stranger)] == [[], []]
    server.store.clear_assignments()
    pass_on(p2, "second words")   # MAX_DEPTH 2: closed
    server.store.create_chain("another", SEED)

    # closed: p1 is told, and holds no new image meanwhile; no words, no depth, no title
    g = p1.get("/api/given").get_json()
    assert g["given"] is None and g["returned"] == [{"chain": cid, "step": step}]
    assert not server.store.assignments()
    assert p1.get(f"/chains/{cid}/{step}").status_code == 200
    g = stranger.get("/api/given").get_json()   # someone who did not write in it
    assert g["given"] and g["returned"] == []
    assert stranger.post("/api/returned", json={"chain": cid}).status_code == 200   # changes nothing for p1
    assert p1.get("/api/given").get_json()["returned"]
    monkeypatch.setattr(server, "ARCHIVE_PUBLIC", False)   # nothing to read: not told
    assert server.store.closed_steps_of("nobody") == []
    with p1.session_transaction() as s:
        pid = s["pid"]
    with server.app.test_request_context():
        assert server.returned_to(pid) == []
    monkeypatch.setattr(server, "ARCHIVE_PUBLIC", True)

    # told once: then a new image
    assert p1.post("/api/returned", json={"chain": cid}).get_json() == {"ok": True}
    g = p1.get("/api/given").get_json()
    assert g["given"] and g["returned"] == []
    g = p2.get("/api/given").get_json()   # p2 closed it a moment ago: first their image, then the return
    assert g["gone"]["words"] == "second words" and g["returned"] == [] and g["given"] is None
    assert p2.get("/api/given?next=1").get_json()["returned"][0]["chain"] == cid
    server.store.clear_assignments()


def test_latest_changes_with_the_chains(monkeypatch):
    server.store.clear_assignments()
    server.store.close_all()
    anyone, seen = server.app.test_client(), []

    def changed():
        d = anyone.get("/api/latest").get_json()
        assert set(d) == {"changed"}
        seen.append(d["changed"])
        return len(seen) < 2 or seen[-1] != seen[-2]
    changed()
    server.store.create_chain("latest", SEED)
    assert changed() and not changed()
    c = client()
    c.get("/api/given")
    assert not changed()   # only given to someone
    pass_on(c, "a step")
    assert changed()
    server.store.close_all()
    assert changed()
    monkeypatch.setattr(server, "ARCHIVE_PUBLIC", False)
    assert anyone.get("/api/latest").status_code == 404


def test_a_shared_device_is_someone_new_each_time():
    server.store.clear_assignments()
    server.store.close_all()
    cid = server.store.create_chain("shared", SEED)["id"]
    d = server.app.test_client()

    def who():
        with d.session_transaction() as s:
            return s["pid"]

    def agree():
        g = d.get("/api/given?next=1").get_json()
        assert g["given"] and not g["consent"]["agreed"] and g["returned"] == []   # each is asked, none is told
        d.post("/api/consent", json={"version": server.CONSENT_VERSION})
    d.get("/?shared=1")
    agree()
    one = who()
    assert d.get("/api/given").get_json()["consent"]["agreed"] and who() == one   # while they hold the image
    pass_on(d, "first visitor")
    assert d.get("/api/given").get_json()["gone"]["words"] == "first visitor" and who() == one   # still their look
    agree()   # the next: is even given the image made here a moment ago
    two = who()
    assert two != one and server.store.assignments()[two]["chain"] == cid
    d.get("/?shared=1")   # walked away: opened again, the image is free at once
    assert two not in server.store.assignments() and who() != two
    agree()
    pass_on(d, "third visitor")   # MAX_DEPTH 2: closed
    assert server.store.load_chain(cid)["status"] == "closed"
    server.store.create_chain("next", SEED)
    agree()
    server.store.clear_assignments()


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
    assert c.get("/api/admin/events.csv").status_code == 403
    r = c.get("/api/admin/events.csv", headers={"X-Admin-Token": "secret"})
    assert r.status_code == 200 and r.data.decode().startswith("at,participant,chain,node,kind,data")


def test_events_keep_no_words_and_stay_private():
    import csv
    import io
    server.store.close_all()
    server.store.create_chain("ev", SEED)
    server.store.create_chain("ev 2", SEED)
    c = client()
    c.get("/api/given")
    unsent = "wordswrittenbutneversent"
    c.post("/api/skip", json={"prompt": unsent})           # whatever the page sends, no words are kept
    pid = next(e["participant"] for e in server.store.all_events()[::-1] if e["kind"] == "skip")
    assert unsent not in str(server.store.all_events())
    rows = list(csv.DictReader(io.StringIO(c.get("/api/admin/events.csv", headers={"X-Admin-Token": "secret"})
                                           .get_data(as_text=True))))
    mine = [r for r in rows if r["participant"] == server.export.pseudonym(pid, server.app.secret_key)]
    assert {"given", "skip"} <= {r["kind"] for r in mine} and pid not in str(rows)   # the same keyed hash
    for path in ("/api/given", "/api/archive", "/api/map", "/api/readings", "/chains", "/healthz"):
        body = c.get(path).get_data(as_text=True)
        assert "lease_expired" not in body and '"events"' not in body and '"skip"' not in body, path
    server.store.clear_assignments()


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
    assert n1["redacted"] == ["text", "image"] and n1["prompt"] is n1["url"] is None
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


def giver(n=1):
    """n clients, each holding the seed of a chain of its own."""
    server.store.clear_assignments()
    server.store.close_all()
    for i in range(n):
        server.store.create_chain(f"for {i}", SEED)
    out = [client() for _ in range(n)]
    assert all(c.get("/api/given").get_json()["given"] for c in out)
    return out


def test_generations_per_ip():
    a, b, c = giver(3)
    server.GENERATIONS_PER_IP_HOUR = 2
    try:
        here, there = {"X-Forwarded-For": "203.0.113.7"}, {"X-Forwarded-For": "198.51.100.9"}
        for x in (a, b):
            assert x.post("/api/generate", json={"prompt": "w"}, headers=here).status_code == 200
        r = c.post("/api/generate", json={"prompt": "w"}, headers=here)       # another person, same place
        assert r.status_code == 429 and r.get_json()["limit"] == "ip"
        assert c.post("/api/generate", json={"prompt": "w"}, headers=there).status_code == 200
        assert "203.0.113.7" not in str(server.store.db.execute("SELECT * FROM hits").fetchall())
    finally:
        server.GENERATIONS_PER_IP_HOUR = 0


def test_exempt_address():
    people = giver(3)
    server.GENERATIONS_PER_IP_HOUR, server.RATE_EXEMPT_IPS = 1, {"192.0.2.1"}
    try:
        venue = {"X-Forwarded-For": "192.0.2.1"}
        for x in people:   # over the hourly limit of 1, from the venue
            assert x.post("/api/generate", json={"prompt": "w"}, headers=venue).status_code == 200
    finally:
        server.GENERATIONS_PER_IP_HOUR, server.RATE_EXEMPT_IPS = 0, set()


def test_busy_uses_up_nothing(monkeypatch):
    import threading
    monkeypatch.setattr(server, "_making", threading.BoundedSemaphore(1))
    monkeypatch.setattr(server, "GENERATIONS_PER_IP_HOUR", 5)
    a, b = giver(2)
    started, go = threading.Event(), threading.Event()

    def slow(prompt, aspect):
        started.set()
        assert go.wait(10)
        return SEED
    monkeypatch.setitem(server.generator.GENERATORS, "fake", slow)
    hits = lambda: server.store.db.execute("SELECT COUNT(*) FROM hits").fetchone()[0]
    a_again = server.app.test_client()   # the same participant after a reload
    with a.session_transaction() as s, a_again.session_transaction() as s2:
        s2.update(s)
    making = lambda c: c.get("/api/given").get_json()["making"]
    assert not making(a_again)
    first = []
    t = threading.Thread(target=lambda: first.append(a.post("/api/generate", json={"prompt": "one"})))
    t.start()
    assert started.wait(10)
    assert making(a_again) is True and making(b) is False   # each knows only of their own image
    for path in ("/api/archive", "/api/map", "/healthz"):
        assert '"making"' not in b.get(path).get_data(as_text=True)
    before = hits()
    r = b.post("/api/generate", json={"prompt": "two"})
    assert r.status_code == 429 and r.get_json()["limit"] == "busy" and r.get_json()["retry_after"] > 0
    assert hits() == before and b.get("/api/given").get_json()["given"]
    # the day's last image is being made: its maker's page asks again and does not lose it
    monkeypatch.setattr(server.store, "daily_generations", server.store.generations_on(server.store_today()))
    assert making(a_again) is True
    monkeypatch.setattr(server.store, "daily_generations", 0)
    go.set()
    t.join(10)
    assert first[0].status_code == 200
    g = a_again.get("/api/given").get_json()   # reloaded while it was made: it has gone, and can be seen
    assert g["gone"] == first[0].get_json()["gone"] and g["given"] is None
    assert a_again.get(g["gone"]["url"]).status_code == 200 and b.get(g["gone"]["url"]).status_code == 404

    def boom(prompt, aspect):
        raise RuntimeError("down")
    monkeypatch.setitem(server.generator.GENERATORS, "fake", boom)
    assert [b.post("/api/generate", json={"prompt": "x"}).status_code for _ in range(2)] == [502, 502]   # still theirs
    assert not making(b)
    monkeypatch.setitem(server.generator.GENERATORS, "fake", lambda p, a: SEED)
    assert b.post("/api/generate", json={"prompt": "other words"}).get_json()["gone"]["words"] == "other words"   # free again


def test_a_second_make_while_the_first_is_running_waits(monkeypatch):
    """From another tab, or after a reload that gave up waiting: the words are written once all the same."""
    import threading
    server.store.clear_assignments()
    server.store.close_all()
    server.store.create_chain("twice", SEED)
    started, go = threading.Event(), threading.Event()

    def slow(prompt, aspect):
        started.set()
        assert go.wait(10)
        return SEED
    monkeypatch.setitem(server.generator.GENERATORS, "fake", slow)
    a, tab = client(), server.app.test_client()
    with a.session_transaction() as s, tab.session_transaction() as s2:
        s2.update(s)
    a.get("/api/given")
    t = threading.Thread(target=lambda: a.post("/api/generate", json={"prompt": "first words"}))
    t.start()
    assert started.wait(10)
    answers = []
    t2 = threading.Thread(target=lambda: answers.append(tab.post("/api/generate", json={"prompt": "other words"})))
    t2.start()
    t2.join(1)
    go.set()
    t.join(10), t2.join(10)
    assert answers[0].status_code == 429 and answers[0].get_json()["limit"] == "busy"
    # asked again: the image has gone on, made from the first words, and nothing else is made
    chain = next(c for c in server.store.all_chains("open") if c["title"] == "twice")
    held = server.node_url(chain["id"], chain["seed"])
    def ask():
        r = tab.post("/api/generate", json={"prompt": "other words", "given": held})
        assert "Nothing was made" in r.get_json()["error"]
        return r.status_code
    assert ask() == 409 and [n["prompt"] for n in server.store.load_chain(chain["id"])["nodes"].values()] == [None, "first words"]
    # also when this person holds another image by now: the words are not about that one
    server.store.create_chain("another", SEED)
    g = tab.get("/api/given?next=1").get_json()
    assert g["given"]["url"] != held and ask() == 409
    server.store.clear_assignments()


def test_gone_is_said_until_the_next_is_asked_for(monkeypatch):
    c, = giver()
    assert c.get("/api/given").get_json().get("gone") is None
    gone = pass_on(c, "w")
    assert c.get("/api/given").get_json()["gone"] == gone and not server.store.assignments()   # nothing new is held
    assert c.get("/api/given?next=1").get_json()["given"] is None   # nothing free: their own image is not given
    assert "gone" not in c.get("/api/given").get_json()   # and it is not said again
    server.store.create_chain("later", SEED)
    pass_on(c, "w")
    monkeypatch.setattr(server, "GONE_SECONDS", -1)
    assert "gone" not in c.get("/api/given").get_json()   # much later
    server.store.clear_assignments()


def test_a_copy_being_sent_is_used_not_replaced(tmp_path, monkeypatch):
    src = tmp_path / "a.png"
    src.write_bytes(SEED)
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)

    def held(tmp, out):   # what Windows does while the first copy is being sent
        out.write_bytes(b"the first copy")
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(server.os, "replace", held)
    out = server._jpeg("c", "n", src, 160)
    assert out.read_bytes() == b"the first copy" and [p.name for p in out.parent.iterdir()] == [out.name]


def test_the_limit_leaves_threads_free():
    import runpy
    assert 0 < server.GENERATIONS_AT_ONCE < runpy.run_path(str(server.ROOT / "gunicorn.conf.py"))["threads"]


def test_skip_once_and_no_scores_for_the_participant(monkeypatch):
    monkeypatch.setattr(server.embed_score, "MODE", "fake")
    server.store.clear_assignments()
    for t in ("skip a", "skip b", "skip c"):
        server.store.create_chain(t, SEED)
    c = client()
    first = c.get("/api/given").get_json()
    assert first["can_skip"] is True
    second = c.post("/api/skip").get_json()
    assert second["given"]["url"] != first["given"]["url"] and second["can_skip"] is False
    r = c.post("/api/skip")
    assert r.status_code == 429 and r.get_json()["limit"] == "skip"
    again = c.get("/api/given").get_json()   # a reload
    assert again["given"]["url"] == second["given"]["url"] and again["can_skip"] is False
    assert "score" not in str(pass_on(c, "w"))
    assert server.store.all_drafts()[-1]["scores"]   # kept, for the research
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
    given, used = c.get("/api/given").get_json()["given"]["url"], server.store.generations_on(server.store_today())
    r = c.post("/api/generate", json={"prompt": "w"})
    assert r.status_code == 502 and "raw provider" not in r.get_data(as_text=True)
    assert c.get("/api/given").get_json()["given"]["url"] == given        # still theirs, nothing counted
    assert server.store.generations_on(server.store_today()) == used
    e = [e for e in server.store.all_events() if e["kind"] == "generate_failed"][-1]
    assert e["data"] == {"error": "RuntimeError"} and e["node"]           # the kind of error only
    assert "raw provider" not in str(server.store.all_events())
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


def test_an_end_at_max_depth_is_full_while_the_chain_is_open(monkeypatch):
    from store import Store
    st = Store(tempfile.mkdtemp(), max_depth=2, branch_on_conflict=True)
    monkeypatch.setattr(server, "store", st)
    monkeypatch.setattr(server, "embed_pending", lambda: 0)   # no map thread outliving this store
    cid = st.create_chain("full", SEED)["id"]
    a, b = client(), client()
    a.get("/api/given"), b.get("/api/given")             # both given the seed: a branch
    pass_on(a, "one")
    pass_on(b, "two")
    pass_on(client(), "three")                           # one branch walked to MAX_DEPTH (2)
    c = st.load_chain(cid)
    assert c["status"] == "open"
    nodes = {n["id"]: n for n in server.app.test_client().get("/api/archive").get_json()["chains"][0]["nodes"]}
    assert set(nodes[next(iter(nodes))]) == {*server.SHAPE_NODE, "being_described", "full"}   # still no words
    assert sorted((n["depth"], n["full"]) for n in nodes.values()) == [(0, False), (1, False), (1, False), (2, True)]
    # the same in the map and in the chain read beside it
    from atlas import SHAPE_ITEM, Atlas
    from journey import ArchiveIndex
    ix = ArchiveIndex(st)
    monkeypatch.setattr(server, "archive_ix", ix)
    monkeypatch.setattr(server, "atlas", Atlas(st, ix, lambda: server.embed_score.MODEL_NAME))
    anyone = server.app.test_client()
    m = anyone.get("/api/map").get_json()["chains"][0]
    assert m["shape"] and sorted((n[1], n[9]) for n in m["nodes"]) == [(0, False), (1, False), (1, False), (2, True)]
    items = anyone.get(f"/api/map/chain/{cid}").get_json()["items"]
    assert set(items[0]) == set(SHAPE_ITEM)
    assert sorted((i["depth"], i["full"]) for i in items) == [(0, False), (1, False), (1, False), (2, True)]


def test_consent_before_any_words_leave():
    server.store.create_chain("j", SEED)
    c = client(agree=False)
    g = c.get("/api/given").get_json()
    assert g["given"] and g["consent"] == {"version": server.CONSENT_VERSION, "agreed": False}
    r = c.post("/api/generate", json={"prompt": "w"})
    assert r.status_code == 403 and r.get_json()["limit"] == "consent"
    assert c.post("/api/consent", json={"version": "an-old-one"}).status_code == 409
    assert c.post("/api/consent", json={"version": server.CONSENT_VERSION}).status_code == 200
    assert c.get("/api/given").get_json()["consent"]["agreed"] is True
    assert c.post("/api/generate", json={"prompt": "w"}).status_code == 200
    # a new version asks again
    old, server.CONSENT_VERSION = server.CONSENT_VERSION, "a-later-one"
    try:
        assert c.post("/api/generate", json={"prompt": "w"}).get_json()["limit"] == "consent"
    finally:
        server.CONSENT_VERSION = old
        server.store.clear_assignments()
    assert c.get("/impressum").status_code == 200 and c.get("/privacy").status_code == 200


NOTE = "curatorsprivatethought"   # the curator's notes must never reach anything public


def test_curation():
    server.store.close_all()
    adm, c, anyone = {"X-Admin-Token": "secret"}, client(), server.app.test_client()
    cid = server.store.create_chain("curated", SEED)["id"]
    pass_on(c, "curation words")
    end = server.store.leaves(server.store.load_chain(cid))[0]["id"]
    seed = server.store.load_chain(cid)["seed"]
    mark = lambda m, e=end, ch=cid: anyone.post("/api/admin/reading/draft/mark", headers=adm,   # noqa: E731
                                                json={"chain": ch, "end": e, "mark": m})
    assert mark("keep").status_code == 409                       # still open
    assert anyone.post(f"/api/admin/chains/{cid}", json={"status": "closed"}, headers=adm).status_code == 200
    assert anyone.post("/api/admin/reading/draft/mark", json={"chain": cid, "end": end, "mark": "keep"}).status_code == 403
    assert anyone.get("/api/admin/reading/draft").status_code == 403
    assert anyone.get("/admin/curate").status_code == 403
    assert mark("maybe").status_code == 400
    assert mark("keep", e=seed).status_code == 400                # not the end of a branch
    assert mark("keep", ch="nochain").status_code == 404
    assert mark("keep").status_code == 200 and mark(None).status_code == 200
    assert cid not in anyone.get("/api/admin/reading/draft", headers=adm).get_json()["marks"]
    assert anyone.post("/api/admin/reading/draft/fix", headers=adm).status_code == 409   # nothing kept
    assert mark("out").status_code == 200 and mark("keep").status_code == 200
    d = anyone.post("/api/admin/reading/draft", json={"title": " First reading ", "intro": "Why these."},
                    headers=adm).get_json()
    assert d == {"title": "First reading", "intro": "Why these.", "marks": {cid: {end: "keep"}}}

    day = server.store_today()
    assert anyone.post("/api/admin/reading/draft/fix", headers=adm).get_json() == {"id": day}
    assert anyone.post("/api/admin/reading/draft/fix", headers=adm).get_json() == {"id": f"{day}-2"}
    assert anyone.get("/api/admin/reading/draft", headers=adm).get_json()["marks"] == {cid: {end: "keep"}}  # kept
    rs = anyone.get("/api/readings").get_json()["readings"]
    assert [r["id"] for r in rs] == [f"{day}-2", day]             # newest first
    assert {k: rs[0][k] for k in ("title", "chains", "branches")} == {"title": "First reading", "chains": 1, "branches": 1}
    r = anyone.get(f"/api/reading/{day}").get_json()
    assert r["branches"] == [{"chain": cid, "end": end}] and r["intro"] == "Why these." and "fixed_at" in r
    assert anyone.get("/api/reading/1999-01-01").status_code == 404

    # notes: the admin sees them (and the marks), nobody else, anywhere
    for k in ("curator_note", "branch_note"):
        assert anyone.post(f"/api/admin/nodes/{cid}/{end}", json={k: f" {NOTE} {k} "}, headers=adm).status_code == 200
    server.archive_ix.checked, server.atlas.payload = 0, None
    a = next(x for x in anyone.get("/api/archive", headers=adm).get_json()["chains"] if x["id"] == cid)
    n = next(x for x in a["nodes"] if x["id"] == end)
    assert n["curator_note"] == f"{NOTE} curator_note" and n["branch_note"] == f"{NOTE} branch_note"
    assert a["marks"] == {end: "keep"}
    for path in ("/api/archive", "/api/map", f"/api/map/chain/{cid}", "/api/readings", f"/api/reading/{day}",
                 "/chains", "/screen"):
        body = anyone.get(path).get_data(as_text=True)
        assert NOTE not in body and "curator_note" not in body and '"marks"' not in body, path
    assert anyone.post(f"/api/admin/nodes/{cid}/{end}", json={"branch_note": ""}, headers=adm).status_code == 200
    assert "branch_note" not in server.store.load_chain(cid)["nodes"][end]   # emptied: gone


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
        assert c.post("/api/admin/chains/x", json={"status": "open"}, headers=adm).status_code == 410
        assert c.post("/api/admin/nodes/x/y", json={"hidden": True}, headers=adm).status_code == 404  # allowed, no such step
        assert c.post("/api/admin/reading/draft/mark", json={"chain": "x"}, headers=adm).status_code == 404  # curating too
        assert c.get("/api/archive").status_code == 200
        assert c.get("/api/admin/export.csv", headers=adm).status_code == 200
    finally:
        server.ARCHIVE_PHASE = False


def test_every_width_the_pages_ask_for_is_a_jpeg():
    # any other width is answered with the full PNG: slow, and the static copy has no such file
    import re
    js = "".join((server.ROOT / "static" / f).read_text(encoding="utf-8") for f in ("chains.js", "chains-chutes.js", "chains-map.js", "screen.js"))
    asked = {int(w) for w in re.findall(r"\bw\s*=\s*(\d+)|thumbUrl\([^()]*,\s*(\d+)\)", js) for w in w if w}
    assert asked and asked <= set(server.JPEG_WIDTHS), asked - set(server.JPEG_WIDTHS)


def test_six_months(tmp_path, monkeypatch, capsys):
    """The whole run on a fresh archive, fake generator and scorer: seeds, consent, images,
    a branch, chains closing by depth, a step taken down, a reading fixed, close-all, the map,
    the static copy; then the copy is checked for broken references and for anything private."""
    import json
    import random
    import re
    from atlas import SHAPE_ITEM, Atlas
    from journey import ArchiveIndex
    from store import Store
    st = Store(tmp_path / "data", max_depth=3, max_chain_days=0, daily_generations=0)
    ix = ArchiveIndex(st)
    monkeypatch.setattr(server, "store", st)
    monkeypatch.setattr(server, "archive_ix", ix)
    monkeypatch.setattr(server, "atlas", Atlas(st, ix, lambda: server.embed_score.MODEL_NAME))
    monkeypatch.setattr(server.embed_score, "MODE", "fake")
    adm = {"X-Admin-Token": "secret"}
    admin = server.app.test_client()

    # month 1: seeds (one private), as `python server.py add-seed [--private] ...` does
    for name, words in (("harbour", "a harbour"), ("stairs", "a stairwell")):
        (tmp_path / f"{name}.png").write_bytes(server.generator._fake(words, "1:1"))
    server.cli_add_seed([str(tmp_path / "harbour.png")])
    server.cli_add_seed(["--private", str(tmp_path / "stairs.png")])
    assert len(st.all_chains("open")) == 2

    # no words leave before consent
    c = client(agree=False)
    assert c.get("/api/given").get_json()["consent"]["agreed"] is False
    assert c.post("/api/generate", json={"prompt": "x"}).get_json()["limit"] == "consent"

    # three at once on two chains: the third is given an end already held, so a chain branches
    first = [client() for _ in range(3)]
    assert all(x.get("/api/given").get_json()["given"] for x in first)
    for i, x in enumerate(first):
        pass_on(x, f"lifecycle start {i}")
    kids = {}
    for ch in st.all_chains():
        for n in ch["nodes"].values():
            kids[n["parent"]] = kids.get(n["parent"], 0) + 1
    assert max(v for k, v in kids.items() if k) == 2   # a branch

    # months 1-4: people come one by one until every end has reached MAX_DEPTH (3)
    for i in range(60):
        x = client()
        if not x.get("/api/given").get_json()["given"]:
            break
        pass_on(x, f"lifecycle words {i}")
    st.clear_assignments()   # who only looked: their time runs out, and the chain they held closes
    st.close_due()
    assert all(ch["status"] == "closed" and ch["closed_by"] == "depth" for ch in st.all_chains())

    # a chain that is still open at the end
    (tmp_path / "late.png").write_bytes(server.generator._fake("a late seed", "3:2"))
    server.cli_add_seed([str(tmp_path / "late.png")])
    pass_on(client(), "lifecycle late words")

    # a step taken down: words of one, image of another
    harbour = next(ch for ch in st.all_chains() if ch["title"] == "harbour")
    steps = sorted((n for n in harbour["nodes"].values() if n["kind"] != "seed"), key=lambda n: n["created_at"])
    gone_words = steps[1]["prompt"]
    assert admin.post(f"/api/admin/nodes/{harbour['id']}/{steps[1]['id']}", json={"redact_text": True},
                      headers=adm).status_code == 200
    gone_image = (harbour["id"], steps[2]["id"])
    assert admin.post(f"/api/admin/nodes/{gone_image[0]}/{gone_image[1]}", json={"redact_image": True},
                      headers=adm).status_code == 200

    # month 4: curation. Every end of the closed chains kept but one, a note, the reading fixed
    ends = [(ch["id"], n["id"]) for ch in st.all_chains("closed") for n in st.leaves(ch)]
    assert len(ends) >= 3
    for k, (cid, end) in enumerate(ends):
        r = admin.post("/api/admin/reading/draft/mark", headers=adm,
                       json={"chain": cid, "end": end, "mark": "out" if k == 0 else "keep"})
        assert r.status_code == 200
    assert admin.post(f"/api/admin/nodes/{ends[1][0]}/{ends[1][1]}", json={"curator_note": NOTE}, headers=adm).status_code == 200
    admin.post("/api/admin/reading/draft", json={"title": "Month four", "intro": "What stayed."}, headers=adm)
    rid = admin.post("/api/admin/reading/draft/fix", headers=adm).get_json()["id"]

    # month 6: close all, the map, the static copy
    assert st.close_all() == 1 and not st.all_chains("open") and not st.assignments()
    assert server.embed_pending() == 0   # fake scorer: no model. `python server.py embed` would place them;
    rows = st.nodes_without_embedding(server.embed_score.MODEL_NAME)   # random places stand in
    st.put_embeddings(server.embed_score.MODEL_NAME,
                      [(r["id"], k, [random.random() for _ in range(8)]) for r in rows for k in ("image", "text")])
    out = server.export_static(tmp_path / "site")
    assert "warning" not in capsys.readouterr().err

    # the copy: every reference resolves
    files = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    data = {f: json.loads((out / f).read_text(encoding="utf-8")) for f in files if f.endswith(".json")}

    def strings(d):
        if isinstance(d, dict):
            for v in d.values():
                yield from strings(v)
        elif isinstance(d, list):
            for v in d:
                yield from strings(v)
        elif isinstance(d, str):
            yield d
    for f, d in data.items():
        for s in strings(d):
            m = re.fullmatch(r"/img/([^/]+)/([^/.]+)\.png", s)
            if m:   # what staticPath() asks for: one of these, by width
                for w in server.STATIC_WIDTHS:
                    assert f"img/{m[1]}/{m[2]}-{w}.jpg" in files, (f, s, w)
            elif re.fullmatch(r"/api/[\w/.-]+", s):
                assert f"{s[1:]}.json" in files, (f, s)
    for f in (f for f in files if f.endswith((".html", ".css"))):
        text = (out / f).read_text(encoding="utf-8")
        base = f.rsplit("/", 1)[0] + "/" if "/" in f else ""
        for ref in re.findall(r'(?:href|src)="([^"#?]+)|url\(([^)]+)\)', text):
            ref = (ref[0] or ref[1]).strip("'\"")
            if not ref or ref.startswith(("http:", "https:", "data:", "mailto:")):
                continue
            assert (out / base / ref).resolve().is_file(), (f, ref)
    arch = {ch["id"]: ch for ch in data["api/archive.json"]["chains"]}
    assert len(arch) == 3 and all(f"api/map/chain/{cid}.json" in files for cid in arch)

    # the reading is there, and every branch in it is in the archive
    assert [r["id"] for r in data["api/readings.json"]["readings"]] == [rid]
    reading = data[f"api/reading/{rid}.json"]
    assert reading["title"] == "Month four" and len(reading["branches"]) == len(ends) - 1
    for b in reading["branches"]:
        assert b["end"] in {n["id"] for n in arch[b["chain"]]["nodes"]}
    assert data["static.json"]["warnings"] == [] and data["static.json"]["default_reading"] is None

    # nothing private: words taken down, the image taken down, the private seed, notes,
    # participants, drafts, the admin's and the participants' pages
    authors = {n["author"] for ch in st.all_chains() for n in ch["nodes"].values() if n.get("author")}
    stairs = next(ch for ch in st.all_chains() if ch["title"] == "stairs")
    assert authors and not any(f.startswith(("drafts", "data")) for f in files)
    assert not any(f.startswith((f"img/{gone_image[0]}/{gone_image[1]}-", f"img/{stairs['id']}/{stairs['seed']}-"))
                   for f in files)
    for f in files:
        if f.endswith((".json", ".html", ".js", ".css")):
            text = (out / f).read_text(encoding="utf-8")
            for secret in (gone_words, NOTE, *authors):
                assert secret not in text, (f, secret)
    assert not {"static/participate.js", "static/admin.js", "static/curate.js"} & files


def test_embedding_keeps_to_its_store(tmp_path, monkeypatch):
    """A test can swap server.store while the map thread runs: it must finish on the store it began with."""
    from store import Store
    st = Store(tmp_path)
    st.create_chain("c", SEED)
    rows = st.nodes_without_embedding(server.embed_score.MODEL_NAME)
    monkeypatch.setattr(server, "store", st)

    def swap(model):
        server.store = Store(tmp_path / "other")
        return rows
    monkeypatch.setattr(st, "nodes_without_embedding", swap)
    monkeypatch.setattr(server.embed_score, "embed", lambda pngs, texts: ([[1.0]] * len(pngs), [[1.0]] * len(texts)))
    assert rows and server.embed_pending() == len(rows)
    assert not Store.nodes_without_embedding(st, server.embed_score.MODEL_NAME)


def test_a_lost_image_does_not_stop_the_map(tmp_path, monkeypatch, capsys):
    from store import Store
    st = Store(tmp_path)
    lost, broken, good = (st.create_chain(t, SEED) for t in "abc")
    st.node_image(lost["id"], lost["seed"]).unlink()
    st.node_image(broken["id"], broken["seed"]).write_bytes(SEED[:len(SEED) // 2])
    monkeypatch.setattr(server, "store", st)
    monkeypatch.setattr(server.embed_score, "embed", lambda pngs, texts: ([[1.0]] * len(pngs), [[1.0]] * len(texts)))
    assert server.embed_pending() == 1
    assert {r["id"] for r in st.nodes_without_embedding(server.embed_score.MODEL_NAME)} == {lost["seed"], broken["seed"]}
    assert lost["seed"] in capsys.readouterr().out
    adm = {"X-Admin-Token": "secret"}
    assert client().get("/api/admin/status", headers=adm).get_json()["settings"]["without_place"] == 2
    # the static copy names them, and goes on once their images are hidden
    st.close_all()
    with pytest.raises(RuntimeError, match=lost["seed"]):
        server.export_static(tmp_path / "site")
    for c in (lost, broken):
        assert client().post(f"/api/admin/nodes/{c['id']}/{c['seed']}", json={"redact_image": True}, headers=adm).status_code == 200
    server.export_static(tmp_path / "site")


def test_scorer_status_says_why(monkeypatch):
    monkeypatch.setattr(server.embed_score, "MODE", "siglip2")
    assert "not loaded yet" in server.embed_score.status()
    monkeypatch.setattr(server.embed_score, "_failed", "OSError: no such model")
    assert server.embed_score.status() == "not working: OSError: no such model"
    assert server.embed_score.name() == "off"


def test_closing_on_time_survives_a_failure(monkeypatch):
    tries, naps = [], []

    def broken():
        tries.append(1)
        raise OSError("database is locked")

    def nap(seconds):
        naps.append(seconds)
        if len(naps) == 2:
            raise KeyboardInterrupt   # the only way out of the loop
    monkeypatch.setattr(server.store, "close_due", broken)
    monkeypatch.setattr(server.time, "sleep", nap)
    with pytest.raises(KeyboardInterrupt):
        server.close_on_time()
    assert len(tries) == 2 and naps == [60, 60]


def test_gunicorn_starts_the_background_work(monkeypatch):
    import runpy
    conf = runpy.run_path(str(server.ROOT / "gunicorn.conf.py"))
    started = []
    monkeypatch.setattr(server, "start_background", lambda: started.append(1))
    conf["post_worker_init"](None)
    assert started and conf["workers"] == 1


def test_close_all_then_static_copy(tmp_path):   # last: it closes every chain
    import json
    import random
    import pytest
    server.store.create_chain("left open", SEED)   # whatever the tests before left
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

    # a branch kept in a fixed reading, hidden afterwards: the copy must say so
    kept = server.store.readings()[0]["branches"][0]
    assert server.app.test_client().post(f"/api/admin/nodes/{kept['chain']}/{kept['end']}", json={"hidden": True},
                                         headers={"X-Admin-Token": "secret"}).status_code == 200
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
    assert meta["default_reading"] is None
    assert any(kept["end"] in w and "hidden" in w for w in meta["warnings"])
    rs = json.loads((out / "api/readings.json").read_text(encoding="utf-8"))["readings"]
    assert rs and all((out / f"api/reading/{r['id']}.json").exists() for r in rs)
    for f in out.rglob("*"):
        if f.is_file() and f.suffix in (".json", ".html", ".js"):
            text = f.read_text(encoding="utf-8")
            assert NOTE not in text and "curator_note" not in text and "branch_note" not in text, f
    assert meta["images"] == len(public) and not (out / "drafts").exists()
    for f in out.rglob("*.json"):
        assert TAKEN_DOWN not in f.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="not empty"):
        server.export_static(out)
