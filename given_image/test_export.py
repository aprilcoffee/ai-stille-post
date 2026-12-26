"""export.py: research.csv rows and the bundle.  Run: pytest given_image/test_export.py"""
import csv
import io
import zipfile

import export
from store import Store

PNG = b"\x89PNG fake"


def made(tmp_path):
    """Two images: one that became a step, one whose chain closed while it was being made."""
    s = Store(tmp_path)
    chain = s.create_chain("t", PNG)
    info = {"prompt": "word " * 80, "generator": "stability/sd3.5-flash", "scorer": "google/siglip2-base-patch16-224"}
    s.pass_on("p1", s.given_for("p1"), PNG, {**info, "scores": {"match": .1, "text_tokens": 81}})
    x = s.given_for("p2")
    s.close_all()
    s.pass_on("p2", x, PNG, {**info, "scores": {"match": .2, "text_tokens": 81}})
    return s, chain


def test_csv(tmp_path):
    s, chain = made(tmp_path)
    out = io.StringIO()
    assert export.write_csv(s, out, "key") == 2
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert [r["chosen"] for r in rows] == ["1", "0"]
    r = rows[0]
    assert r["node"] and r["given_depth"] == "0" and r["seconds_spent"] == "0" and not rows[1]["node"]
    assert r["words"] == "80" and r["siglip_truncated"] == "1" and r["match"] == "0.1"
    assert r["generator"] == "stability/sd3.5-flash" and r["scorer"].startswith("google/")
    assert r["participant"] == export.pseudonym("p1", "key") != "p1"


def test_consent_in_csv(tmp_path):
    s = Store(tmp_path)
    s.agree("p1", "draft-1")                           # before the drafts below
    s.create_chain("t", PNG)
    s.pass_on("p1", s.given_for("p1"), PNG, {"prompt": "w"})
    made = s.all_drafts()[0]["created_at"]
    with s.tx() as db:   # a later version, agreed to after the draft (an explicit time: no clock ties)
        db.execute("INSERT INTO consents VALUES ('p1', 'draft-2', ?)", (made + 60,))
    s.agree("p1", "draft-2")                           # agreeing again keeps the first time
    out = io.StringIO()
    export.write_csv(s, out, "key")
    r = list(csv.DictReader(io.StringIO(out.getvalue())))[0]
    assert r["consent_version"] == "draft-1" and r["consent_at"].endswith("Z")
    assert len(s.all_consents()["p1"]) == 2


def test_bundle(tmp_path):
    s, chain = made(tmp_path / "data")
    path = export.write_bundle(s, tmp_path / "out" / "archive.zip", "key")
    names = set(zipfile.ZipFile(path).namelist())
    assert {"archive.db", "research.csv", "events.csv", f"chains/{chain['id']}/chain.json"} <= names
    events = zipfile.ZipFile(path).read("events.csv").decode()
    assert events.startswith("at,participant,chain,node,kind,data") and ",given," in events
    assert "p1" not in events                                        # participants as keyed hashes
    assert sum(n.startswith("drafts/") for n in names) == 1           # the image that could not go on is kept
    assert sum(n.startswith("chains/") and n.endswith(".png") for n in names) == 2   # seed + step
    assert list((tmp_path / "out").iterdir()) == [path]                # no temp file left behind
