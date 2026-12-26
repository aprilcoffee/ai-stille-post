"""generator.py with GENERATOR=comfy: submit, poll, view, against a fake Comfy Cloud (no network,
no key, nothing paid).  Run: pytest given_image/test_generator.py"""
from types import SimpleNamespace

import pytest

import generator


class Res:
    def __init__(self, status=200, data=None, content=b"", text=""):
        self.status_code, self._data, self.content, self.text = status, data, content, text

    def json(self):
        return self._data


DONE = {"status": "completed",
        "outputs": {"7": {"images": [{"filename": "given_0001.png", "subfolder": "", "type": "output"}]}}}


@pytest.fixture
def cloud(monkeypatch):
    """A fake Comfy Cloud: set its answers in cloud["submit"], ["jobs"] (a list, one per poll), ["view"]."""
    calls = {"post": [], "get": []}
    answers = {"submit": Res(data={"prompt_id": "p1"}), "jobs": [Res(data={"status": "running"}), Res(data=DONE)],
               "view": Res(content=b"\x89PNG made"), "calls": calls}

    def post(url, headers=None, json=None, timeout=None):
        calls["post"].append((url, headers, json))
        return answers["submit"]

    def get(url, headers=None, timeout=None, params=None):
        calls["get"].append((url, params))
        if url.endswith("/api/view"):
            return answers["view"]
        job = answers["jobs"].pop(0) if len(answers["jobs"]) > 1 else answers["jobs"][0]
        if isinstance(job, Exception):
            raise job
        return job

    monkeypatch.setattr(generator.requests, "post", post)
    monkeypatch.setattr(generator.requests, "get", get)
    clock = [0.0]   # sleeping moves the clock, so waiting until the deadline takes no time
    monkeypatch.setattr(generator, "time", SimpleNamespace(
        time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    monkeypatch.setenv("COMFY_API_KEY", "k")
    monkeypatch.setenv("GENERATOR", "comfy")
    return answers


def test_submit_poll_view(cloud):
    assert generator.generate("a red house", "16:9") == b"\x89PNG made"
    url, headers, body = cloud["calls"]["post"][0]
    assert url.endswith("/api/prompt") and headers == {"X-API-Key": "k"}
    wf = body["prompt"]
    assert wf["2"]["inputs"]["text"] == "a red house"
    assert (wf["4"]["inputs"]["width"], wf["4"]["inputs"]["height"]) == (1344, 768)
    gets = [u.rsplit("/api/", 1)[1] for u, _ in cloud["calls"]["get"]]
    assert gets == ["jobs/p1", "jobs/p1", "view"]
    assert cloud["calls"]["get"][-1][1]["filename"] == "given_0001.png"
    assert generator.name() == f"comfy/{generator.COMFY_CKPT}"


@pytest.mark.parametrize("change, message", [
    ({"submit": Res(500, data={}, text="quota")}, "Image generation failed \\(500\\)"),
    ({"submit": Res(200, data={})}, "Image generation failed"),                      # no prompt_id
    ({"jobs": [Res(data={"status": "failed"})]}, "failed on Comfy Cloud"),
    ({"jobs": [Res(503, text="busy")]}, "timed out on Comfy Cloud \\(last answer 503"),   # to the deadline
    ({"jobs": [Res(data={"status": "completed", "outputs": {}})]}, "no image"),
    ({"view": Res(404)}, "Could not download"),
])
def test_failures_raise(cloud, change, message):
    cloud.update(change)
    with pytest.raises(RuntimeError, match=message):
        generator.generate("w", "1:1")


def test_a_failed_poll_is_asked_again(cloud):
    cloud["jobs"] = [Res(503, text="busy"), generator.requests.ConnectionError("down"), Res(data=DONE)]
    assert generator.generate("w", "1:1") == b"\x89PNG made"
    assert len(cloud["calls"]["post"]) == 1   # not submitted twice, not cancelled


def test_timeout_cancels_the_job(cloud, monkeypatch):
    assert generator.COMFY_TIMEOUT > 0
    monkeypatch.setattr(generator, "COMFY_TIMEOUT", -1)   # COMFY_TIMEOUT: already past
    cloud["jobs"] = [Res(data={"status": "running"})]     # never finishes
    with pytest.raises(RuntimeError, match="timed out"):
        generator.generate("w", "1:1")
    url, headers, body = cloud["calls"]["post"][-1]
    assert url.endswith("/api/queue") and body == {"delete": ["p1"]} and headers == {"X-API-Key": "k"}


def test_a_failed_cancel_still_reports_the_timeout(cloud, monkeypatch):
    cloud["jobs"] = [Res(data={"status": "running"})]
    posts = []

    def post(url, headers=None, json=None, timeout=None):
        posts.append(url)
        if url.endswith("/api/queue"):
            raise ConnectionError("down")
        return cloud["submit"]
    monkeypatch.setattr(generator.requests, "post", post)
    with pytest.raises(RuntimeError, match="timed out"):
        generator._comfy("w", "1:1", timeout=-1)
    assert posts[-1].endswith("/api/queue")


def test_no_cancel_when_it_finishes(cloud):
    generator.generate("w", "1:1")
    assert [u for u, _, _ in cloud["calls"]["post"]] == [f"{generator.COMFY_URL}/api/prompt"]


def test_no_key(cloud, monkeypatch):
    monkeypatch.delenv("COMFY_API_KEY")
    with pytest.raises(RuntimeError, match="COMFY_API_KEY"):
        generator.generate("w", "1:1")
    assert not cloud["calls"]["post"]


def test_names_and_choice(monkeypatch):
    monkeypatch.setenv("GENERATOR", "fake")
    assert generator.name() == "fake" and generator.generate("w", "1:1")[:4] == b"\x89PNG"
    monkeypatch.setenv("GENERATOR", "stability")
    assert generator.name() == f"stability/{generator.MODEL}"
