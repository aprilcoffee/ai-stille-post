"""export.py: research.csv rows and the bundle.  Run: pytest given_image/test_export.py"""
import csv
import io
import zipfile

import export
from store import Store

PNG = b"\x89PNG fake"


def made(tmp_path):
    s = Store(tmp_path)
    chain = s.create_chain("t", PNG)
    x = s.given_for("p1")
    long_words = "word " * 80
    info = {"generator": "stability/sd3.5-flash", "scorer": "google/siglip2-base-patch16-224"}
    s.take_draft("p1")
    s.save_draft("p1", x, PNG, {"prompt": long_words, "scores": {"match": .1, "text_tokens": 81}, **info})
    s.take_draft("p1")
    chosen = s.save_draft("p1", x, PNG, {"prompt": long_words, "scores": {"match": .2, "text_tokens": 81}, **info})
    s.submit("p1", chosen)
    return s, chain, chosen


def test_csv(tmp_path):
    s, chain, chosen = made(tmp_path)
    out = io.StringIO()
    assert export.write_csv(s, out, "key") == 2
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert [r["chosen"] for r in rows] == ["0", "1"]
    r = rows[1]
    assert r["draft"] == chosen and r["given_depth"] == "0" and r["drafts_made"] == "2"
    assert r["words"] == "80" and r["siglip_truncated"] == "1" and r["match"] == "0.2"
    assert r["generator"] == "stability/sd3.5-flash" and r["scorer"].startswith("google/")
    assert r["participant"] == export.pseudonym("p1", "key") != "p1"
    assert rows[0]["participant"] == r["participant"]          # the same person, the same id


def test_bundle(tmp_path):
    s, chain, chosen = made(tmp_path / "data")
    path = export.write_bundle(s, tmp_path / "out" / "archive.zip", "key")
    names = set(zipfile.ZipFile(path).namelist())
    assert {"archive.db", "research.csv", f"chains/{chain['id']}/chain.json"} <= names
    assert sum(n.startswith("drafts/") for n in names) == 2           # the try not chosen is kept
    assert sum(n.startswith("chains/") and n.endswith(".png") for n in names) == 2   # seed + step
    assert list((tmp_path / "out").iterdir()) == [path]                # no temp file left behind
