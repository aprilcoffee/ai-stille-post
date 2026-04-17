"""Stability AI v2beta wrappers used by the stille-post server.

All requests go through the SD3 endpoint, which accepts both text-to-image and
image-to-image modes and the `model` field to pick a variant.
"""
import os
import requests

SD3_URL = "https://api.stability.ai/v2beta/stable-image/generate/sd3"
MODEL = "sd3.5-flash"   # change here if Stability renames it


def _api_key() -> str:
    key = os.environ.get("STABILITY_API_KEY")
    if not key:
        raise RuntimeError("STABILITY_API_KEY is not set (check your .env file)")
    return key


def text_to_image(prompt: str, aspect_ratio: str = "1:1") -> bytes:
    r = requests.post(
        SD3_URL,
        headers={"Authorization": f"Bearer {_api_key()}", "Accept": "image/*"},
        files={"none": ""},
        data={
            "prompt": prompt,
            "mode": "text-to-image",
            "model": MODEL,
            "aspect_ratio": aspect_ratio,
            "output_format": "png",
        },
        timeout=120,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Stability API error {r.status_code}: {r.text}")
    return r.content


def image_to_image(prompt: str, image_bytes: bytes, strength: float = 0.7) -> bytes:
    """Mutate an input image with a prompt. strength 0.0 = unchanged, 1.0 = ignore source."""
    r = requests.post(
        SD3_URL,
        headers={"Authorization": f"Bearer {_api_key()}", "Accept": "image/*"},
        files={"image": ("source.png", image_bytes, "image/png")},
        data={
            "prompt": prompt,
            "mode": "image-to-image",
            "model": MODEL,
            "strength": str(strength),
            "output_format": "png",
        },
        timeout=180,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Stability API error {r.status_code}: {r.text}")
    return r.content
