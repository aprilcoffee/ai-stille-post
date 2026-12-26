"""Store: passing on, the cap per day, and giving back a failed generation.
Run: pytest given_image/test_store.py   (or: python given_image/test_store.py, without pytest)"""
from concurrent.futures import ThreadPoolExecutor

from store import Store, today


def png() -> bytes:
    return b"\x89PNG fake"   # the store never decodes images


def setup(root, daily=0, people=("p1",)):
    s = Store(root, daily_generations=daily)
    chain = s.create_chain("t", png())
    for p in people:   # all given the seed (branching is on)
        x = s.given_for(p)
        assert x and x["node"] == chain["seed"]
    return s, chain


def test_events_given_skip_expired_paused(tmp_path):
    s = Store(tmp_path)
    a = s.create_chain("a", png())
    b = s.create_chain("b", png())
    kinds = lambda: [(e["participant"], e["kind"]) for e in s.all_events()]   # noqa: E731
    x1 = s.given_for("p1")
    x2 = s.given_for("p2")
    x3 = s.given_for("p3")                       # both ends held: p3 is given one too (a branch)
    ev = s.all_events()
    assert [e["kind"] for e in ev] == ["given"] * 3
    assert [e["data"]["branch"] for e in ev] == [False, False, True] and ev[0]["data"]["depth"] == 0
    assert {(e["chain"], e["node"]) for e in ev} == {(x["chain"], x["node"]) for x in (x1, x2, x3)}
    assert s.given_for("p1") == x1 and len(s.all_events()) == 3     # asking again is not an event

    s.given_for("p2", skip=True)
    skip = [e for e in s.all_events() if e["kind"] == "skip"]
    assert len(skip) == 1 and skip[0]["node"] == x2["node"]

    with s.tx() as db:                           # p1's lease runs out
        db.execute("UPDATE assignments SET expires = 0 WHERE participant = 'p1'")
    s.given_for("p9")
    gone = [e for e in s.all_events() if e["kind"] == "lease_expired"]
    assert [(e["participant"], e["node"], e["data"]) for e in gone] == [("p1", x1["node"], {"expired_at": 0})]
    s.given_for("p9")
    assert len([e for e in s.all_events() if e["kind"] == "lease_expired"]) == 1   # once

    s.take_generation("p9", s.assignments()["p9"])
    s.daily_generations = 1                      # no images left for one more: paused
    s.clear_assignments()
    assert s.given_for("p5") is None and s.given_for("p5") is None
    assert kinds().count(("p5", "paused")) == 1  # the page asking again is not counted again
    assert {a["id"], b["id"]} >= {e["chain"] for e in s.all_events() if e["chain"]}


def test_one_refusal_then_the_image_stays(tmp_path):
    s = Store(tmp_path)
    skips = lambda: len([e for e in s.all_events() if e["kind"] == "skip"])   # noqa: E731
    s.create_chain("a", png())
    x = s.given_for("p")
    assert s.given_for("p", skip=True) == x and skips() == 0     # nothing else to give: not used up
    for t in "bcd":
        s.create_chain(t, png())
    y = s.given_for("p", skip=True)
    assert y["node"] != x["node"] and skips() == 1
    assert s.given_for("p", skip=True) == y == s.given_for("p") and skips() == 1   # asked again, or reloaded
    s.save_chain({**s.load_chain(y["chain"]), "status": "closed"})
    z = s.given_for("p", skip=True)                              # y is gone: another image, still no refusal
    assert z["node"] not in (x["node"], y["node"]) and s.given_for("p", skip=True) == z and skips() == 1
    s.pass_on("p", z, png(), {"prompt": "w"})
    w = s.given_for("p")                                         # passed on: one refusal again
    assert s.given_for("p", skip=True)["node"] != w["node"] and skips() == 2


def test_an_image_made_is_a_step(tmp_path):
    s, chain = setup(tmp_path)
    x = s.assignments()["p1"]
    assert s.take_generation("p1", x) == ""
    _, node = s.pass_on("p1", x, png(), {"prompt": "a red square"})
    assert node["parent"] == chain["seed"] and node["depth"] == 1
    assert s.node_image(chain["id"], node["id"]).read_bytes() == png()
    assert [d["node"] for d in s.all_drafts()] == [node["id"]] and not list(s.drafts_dir.rglob("*.png"))
    last = s.last_step_of("p1")
    assert (last["id"], last["prompt"]) == (node["id"], "a red square") and s.last_step_of("p2") is None
    assert s.assignments().get("p1") is None          # the lease is released
    assert s.given_for("p1") is None                  # nobody is given their own image
    assert s.take_generation("p1", x) == "lease"      # one image for one given image


def test_an_image_goes_on_without_its_maker(tmp_path):
    s, chain = setup(tmp_path)
    x = s.assignments()["p1"]
    s.take_generation("p1", x)
    s.clear_assignments()                             # the page is gone and the lease too
    assert s.pass_on("p1", x, png(), {"prompt": "w"})
    # the chain closed while the image was being made: kept, but no step
    y = s.given_for("p2")
    s.take_generation("p2", y)
    s.close_all()
    assert s.pass_on("p2", y, png(), {"prompt": "too late"}) is None
    d = s.all_drafts()[-1]
    assert d["prompt"] == "too late" and not d.get("node") and s.draft_image("p2", d["id"]).exists()
    assert len(s.load_chain(chain["id"])["nodes"]) == 2


def test_only_who_holds_the_image_can_describe_it(tmp_path):
    s, chain = setup(tmp_path)
    x = s.assignments()["p1"]
    assert s.take_generation("nobody", x) == "lease"
    assert s.take_generation("p1", {**x, "node": "another"}) == "lease"
    c = s.load_chain(chain["id"])
    c["nodes"][chain["seed"]]["redact_image"] = True  # taken down while they wrote
    s.save_chain(c)
    assert s.take_generation("p1", x) == "lease" and s.generations_on(today()) == 0


def test_day_cap_holds_in_parallel(tmp_path):
    people = [f"p{i}" for i in range(10)]
    s, _ = setup(tmp_path, people=people)             # images given before the cap is set:
    s.daily_generations = 4                           # with it, new ones stop at 4 held
    a = s.assignments()
    with ThreadPoolExecutor(10) as ex:
        got = list(ex.map(lambda p: s.take_generation(p, a[p]), people))
    assert got.count("") == 4 and got.count("day") == 6
    assert s.generations_on(today()) == 4 and s.day_left() == 0


def test_no_daily_cap(tmp_path):
    s, _ = setup(tmp_path)
    assert s.day_left() is None


def test_no_new_image_when_the_day_is_nearly_used(tmp_path):
    s, _ = setup(tmp_path, daily=3, people=("p1", "p2"))
    s.create_chain("u", png())                        # free ends are there
    assert s.given_for("p3")                          # 3 left, 2 held: one more is given
    assert s.given_for("p4") is None and s.paused()   # 3 left, 3 held: no new image
    assert s.given_for("p1")                          # an image already held is kept
    s.take_generation("p1", s.assignments()["p1"])    # 2 left, 3 held
    assert s.given_for("p5") is None


def test_day_used_up_frees_the_ends(tmp_path):
    s, _ = setup(tmp_path, people=("p1", "p2"))
    s.daily_generations = 1                           # both hold an image; one is left today
    s.take_generation("p1", s.assignments()["p1"])
    assert s.day_left() == 0
    assert s.given_for("p2") is None and "p2" not in s.assignments()


def test_failed_generation_is_given_back(tmp_path):
    s, _ = setup(tmp_path, daily=1)
    x = s.assignments()["p1"]
    assert s.take_generation("p1", x) == "" and s.take_generation("p1", x) == "day"
    s.refund_generation()
    s.refund_generation()                             # never below zero
    assert s.generations_on(today()) == 0 and "p1" in s.assignments()
    assert s.take_generation("p1", x) == ""           # room again, and the image is still theirs


def pass_on(s, pid, words="words"):
    x = s.given_for(pid)
    assert x, f"{pid} was given nothing"
    assert s.take_generation(pid, x) == ""
    return s.pass_on(pid, x, png(), {"prompt": words})[1]


def test_chain_closes_when_every_end_is_deep_enough(tmp_path):
    s = Store(tmp_path, max_depth=2)
    chain = s.create_chain("t", png())
    assert pass_on(s, "p1")["depth"] == 1
    assert pass_on(s, "p2")["depth"] == 2
    c = s.load_chain(chain["id"])
    assert c["status"] == "closed" and c["closed_by"] == "depth"
    assert s.given_for("p3") is None


def test_an_end_at_max_depth_is_not_given(tmp_path):
    s = Store(tmp_path, max_depth=2)
    chain = s.create_chain("t", png())
    s.given_for("p1"), s.given_for("p2")              # both given the seed: the chain branches
    a, b = pass_on(s, "p1"), pass_on(s, "p2")
    deep = pass_on(s, "p3")                           # one of the two ends, now at depth 2
    other = b if deep["parent"] == a["id"] else a      # (which one: a clock tick may tie them)
    assert s.load_chain(chain["id"])["status"] == "open"   # the other is still at depth 1
    assert s.given_for("p4")["node"] == other["id"]   # the depth-2 end is not given out


def test_chain_closes_after_its_days(tmp_path):
    s = Store(tmp_path, max_chain_days=1)
    chain = s.create_chain("t", png())
    c = s.load_chain(chain["id"])
    c["created_at"] -= 2 * 86400
    s.save_chain(c)
    assert s.given_for("p1") is None
    c = s.load_chain(chain["id"])
    assert c["status"] == "closed" and c["closed_by"] == "days"


def test_a_chain_closes_on_time_without_visitors(tmp_path):
    s = Store(tmp_path, max_chain_days=1)
    old, new = s.create_chain("old", png()), s.create_chain("new", png())
    c = s.load_chain(old["id"])
    c["created_at"] -= 2 * 86400
    s.save_chain(c)
    assert s.close_due() == 1 and s.close_due() == 0
    c = s.load_chain(old["id"])
    assert c["status"] == "closed" and c["closed_by"] == "days"
    assert s.load_chain(new["id"])["status"] == "open"


def test_a_due_chain_waits_for_whoever_holds_its_image(tmp_path):
    s = Store(tmp_path, max_chain_days=1)

    def held_and_due(pid):
        cid = s.create_chain("t", png())["id"]
        assert s.given_for(pid)["chain"] == cid
        c = s.load_chain(cid)
        c["created_at"] -= 2 * 86400
        s.save_chain(c)
        return cid
    # passed on: the step is kept, then it closes at once
    cid = held_and_due("p1")
    assert s.close_due() == 0 and s.given_for("p2") is None   # nobody new joins it
    assert s.given_for("p1")["chain"] == cid
    pass_on(s, "p1")
    c = s.load_chain(cid)
    assert c["status"] == "closed" and len(c["nodes"]) == 2
    # let go: it closes when the time to write has run out, which an open page no longer extends
    cid = held_and_due("p1")
    until = s.assignments()["p1"]["expires"]
    assert s.close_due() == 0 and s.touch("p1")["expires"] == until
    with s.tx() as db:
        db.execute("UPDATE assignments SET expires = 0")
    assert s.close_due() == 1 and s.load_chain(cid)["closed_by"] == "days"


def test_a_taken_down_image_is_not_given(tmp_path):
    s = Store(tmp_path)
    chain = s.create_chain("t", png())
    a = pass_on(s, "p1")
    c = s.load_chain(chain["id"])
    c["nodes"][a["id"]]["redact_text"] = True          # words only: the image can still go on
    s.save_chain(c)
    assert s.given_for("p2")["node"] == a["id"]
    c["nodes"][a["id"]]["redact_image"] = True
    s.save_chain(c)
    assert s.given_for("p2") is None                   # held, but no longer valid: not given
    assert s.given_for("p3") is None


def test_hits(tmp_path):
    s = Store(tmp_path)
    assert s.hit("k", 2, 60) and s.hit("k", 2, 60) and not s.hit("k", 2, 60)
    assert s.hit("other", 2, 60)
    assert s.hit("k", 2, -1)                           # every earlier hit is out of the window


def test_backup_while_writing(tmp_path):
    import sqlite3
    import threading
    import time
    s = Store(tmp_path / "data")
    stop, written = threading.Event(), [0]

    def write():
        while not stop.is_set():   # another connection (thread), writing all the time
            s.put_embeddings("m", [(f"n{written[0]}", "image", [0.5] * 256)])
            written[0] += 1

    t = threading.Thread(target=write)
    t.start()
    time.sleep(0.2)
    s.backup(tmp_path / "copy.db")
    stop.set()
    t.join()
    copy = sqlite3.connect(tmp_path / "copy.db")
    assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    n = copy.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
    copy.close()
    assert 0 < n <= written[0]                         # a moment of the database, whole


def test_open_chains_only(tmp_path):
    s = Store(tmp_path)
    shut = s.create_chain("shut", png())
    a = pass_on(s, "p1")                               # the only chain yet: it gets a step
    live = s.create_chain("live", png())
    c = s.load_chain(shut["id"])
    c["status"] = "closed"
    s.save_chain(c)
    got = s.all_chains("open")
    assert [c["id"] for c in got] == [live["id"]] and list(got[0]["nodes"]) == [live["seed"]]
    every = {c["id"]: c for c in s.all_chains()}
    assert set(every) == {shut["id"], live["id"]} and len(every[shut["id"]]["nodes"]) == 2
    assert s.given_for("p2")["chain"] == live["id"]    # a closed chain's end is never given
    assert a["id"] not in {x["node"] for x in s.assignments().values()}


if __name__ == "__main__":
    import tempfile
    from pathlib import Path
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:  # Windows keeps the db open
                f(Path(d))
            print("ok", name)
