"""Text-to-image generation.

GENERATOR=stability (default)  Stability AI API, SD3.5 (STABILITY_API_KEY)
GENERATOR=comfy                Comfy Cloud running SD3.5 open weights (COMFY_API_KEY)
GENERATOR=fake                 placeholder images, no key (local testing, rehearsals)

A generator is one function (prompt, aspect ratio) -> PNG bytes that raises on failure, and a name
kept with every image it makes. Another one (a model run on this machine, say) is one more entry in
GENERATORS and NAMES.
"""
from __future__ import annotations

import io
import os
import random
from pathlib import Path
import textwrap
import time
import zlib

import requests
from PIL import Image, ImageDraw

SD3_URL = "https://api.stability.ai/v2beta/stable-image/generate/sd3"
MODEL = os.environ.get("STABILITY_MODEL", "sd3.5-flash")
ASPECT_RATIOS = ["1:1", "3:2", "2:3", "16:9", "9:16"]


def mode() -> str:
    m = os.environ.get("GENERATOR", "stability").lower()
    return m if m in GENERATORS else "stability"


def name() -> str:
    """Which model makes the images, kept with every draft (export.py)."""
    return NAMES[mode()]()


def generate(prompt: str, aspect_ratio: str = "1:1") -> bytes:
    if aspect_ratio not in ASPECT_RATIOS:
        aspect_ratio = "1:1"
    return GENERATORS[mode()](prompt, aspect_ratio)


def _stability(prompt: str, aspect_ratio: str) -> bytes:
    key = os.environ.get("STABILITY_API_KEY")
    if not key:
        raise RuntimeError("STABILITY_API_KEY is not set (check your .env file)")
    r = requests.post(
        SD3_URL,
        headers={"Authorization": f"Bearer {key}", "Accept": "image/*"},
        files={"none": ""},
        data={"prompt": prompt, "mode": "text-to-image", "model": MODEL,
              "aspect_ratio": aspect_ratio, "output_format": "png"},
        timeout=120,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Image generation failed ({r.status_code}): {r.text[:300]}")
    return r.content


# ---------------------------------------------------------------- Comfy Cloud
COMFY_URL = os.environ.get("COMFY_URL", "https://cloud.comfy.org")
COMFY_CKPT = os.environ.get("COMFY_CKPT", "sd3.5_medium_incl_clips_t5xxlfp8scaled.safetensors")
COMFY_STEPS = int(os.environ.get("COMFY_STEPS", 28))
# seconds to wait for one image (one took about 37 s); the page tells people "up to a minute"
COMFY_TIMEOUT = float(os.environ.get("COMFY_TIMEOUT", 120))
# about one megapixel, sides divisible by 64, as SD3.5 expects
COMFY_SIZES = {"1:1": (1024, 1024), "3:2": (1216, 832), "2:3": (832, 1216),
               "16:9": (1344, 768), "9:16": (768, 1344)}


def _comfy_workflow(prompt: str, aspect_ratio: str, seed: int) -> dict:
    w, h = COMFY_SIZES[aspect_ratio]
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": COMFY_CKPT}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": ""}},
        "4": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0],
            "seed": seed, "steps": COMFY_STEPS, "cfg": 4.5, "sampler_name": "euler",
            "scheduler": "sgm_uniform", "denoise": 1}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "given"}},
    }


def _comfy_cancel(pid: str, headers: dict) -> None:
    """Ask Comfy Cloud to drop a job we no longer wait for, so it stops using GPU time.
    POST /api/queue {"delete": [id]} is documented (docs.comfy.org/development/cloud/api-reference,
    "Cancel a Job") but under the v1 API, which "may change without notice"; whether GPU time used
    before the cancel is billed is not documented. Best effort: a failure here is only logged."""
    try:
        r = requests.post(f"{COMFY_URL}/api/queue", headers=headers, json={"delete": [pid]}, timeout=10)
        if r.status_code != 200:
            print(f"[comfy] cancel {pid} answered {r.status_code}")
    except Exception as e:   # noqa: BLE001  the timeout is the error to report, not this
        print(f"[comfy] cancel {pid} failed: {type(e).__name__}")


def _comfy_get(path: str, headers: dict, timeout: float, params: dict | None = None):
    """(answer, "") or (None, what went wrong). A failed request does not mean a failed image: ask again."""
    try:
        r = requests.get(f"{COMFY_URL}{path}", headers=headers, timeout=timeout, params=params)
        return (r, "") if r.status_code == 200 else (None, f"{r.status_code}: {r.text[:300]}")
    except requests.RequestException as e:
        return None, type(e).__name__


def _comfy(prompt: str, aspect_ratio: str, timeout: float | None = None) -> bytes:
    key = os.environ.get("COMFY_API_KEY")
    if not key:
        raise RuntimeError("COMFY_API_KEY is not set (check your .env file)")
    headers = {"X-API-Key": key}
    wf = _comfy_workflow(prompt, aspect_ratio, random.randrange(2**31))
    r = requests.post(f"{COMFY_URL}/api/prompt", headers=headers, json={"prompt": wf}, timeout=30)
    if r.status_code != 200 or not r.json().get("prompt_id"):
        raise RuntimeError(f"Image generation failed ({r.status_code}): {r.text[:300]}")
    pid = r.json()["prompt_id"]
    deadline = time.time() + (COMFY_TIMEOUT if timeout is None else timeout)
    while True:
        r, problem = _comfy_get(f"/api/jobs/{pid}", headers, 30)
        job = r.json() if r else {}
        status = job.get("status")
        if status == "completed":
            break
        if status in ("failed", "error", "cancelled"):
            raise RuntimeError(f"Image generation failed on Comfy Cloud ({status})")
        if time.time() > deadline:
            _comfy_cancel(pid, headers)
            raise RuntimeError("Image generation timed out on Comfy Cloud"
                               + (f" (last answer {problem})" if problem else ""))
        time.sleep(2)
    images = [img for out in (job.get("outputs") or {}).values() for img in out.get("images", [])]
    if not images:
        raise RuntimeError("Comfy Cloud returned no image")
    img = images[0]
    # /api/view redirects to a signed storage URL; requests follows it
    for _ in range(3):   # the image is made: one failed download must not lose it
        v, problem = _comfy_get("/api/view", headers, 60, {
            "filename": img["filename"], "subfolder": img.get("subfolder", ""), "type": img.get("type", "output")})
        if v and v.content:
            return v.content
        time.sleep(2)
    raise RuntimeError(f"Could not download the image from Comfy Cloud ({problem or 'empty'})")


def _fake(prompt: str, aspect_ratio: str) -> bytes:
    # FAKE_POOL: a folder of PNGs to hand back instead of a coloured card,
    # so a demo looks like the work. Chosen by the words, so it is repeatable.
    pool = os.environ.get("FAKE_POOL")
    if pool:
        files = sorted(Path(pool).glob("*.png"))
        if files:
            return files[zlib.crc32(prompt.encode()) % len(files)].read_bytes()
    w, h = (int(x) for x in aspect_ratio.split(":"))
    scale = 512 / max(w, h)
    size = (round(w * scale), round(h * scale))
    seed = zlib.crc32(prompt.encode())
    color = ((seed >> 16) & 255, (seed >> 8) & 255, seed & 255)
    img = Image.new("RGB", size, color)
    d = ImageDraw.Draw(img)
    text = "\n".join(textwrap.wrap(prompt, 40)[:12])
    d.multiline_text((16, 16), "[fake]\n" + text, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


GENERATORS = {"stability": _stability, "comfy": _comfy, "fake": _fake}
NAMES = {"stability": lambda: f"stability/{MODEL}", "comfy": lambda: f"comfy/{COMFY_CKPT}",
         "fake": lambda: "fake"}
