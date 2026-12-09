"""Text-to-image generation.

Uses the Stability AI API (SD3.5) by default. Set GENERATOR=fake to get
placeholder images without an API key (for local testing and rehearsals).
"""
from __future__ import annotations

import io
import os
from pathlib import Path
import textwrap
import zlib

import requests
from PIL import Image, ImageDraw

SD3_URL = "https://api.stability.ai/v2beta/stable-image/generate/sd3"
MODEL = os.environ.get("STABILITY_MODEL", "sd3.5-flash")
ASPECT_RATIOS = ["1:1", "3:2", "2:3", "16:9", "9:16"]


def generate(prompt: str, aspect_ratio: str = "1:1") -> bytes:
    if aspect_ratio not in ASPECT_RATIOS:
        aspect_ratio = "1:1"
    if os.environ.get("GENERATOR", "stability").lower() == "fake":
        return _fake(prompt, aspect_ratio)
    return _stability(prompt, aspect_ratio)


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
