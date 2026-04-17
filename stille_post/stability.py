"""Stability AI v2beta wrappers used by the stille-post server.

- text_to_image: not used directly by the game (round 1 still uses the seed image)
- image_to_image: used every round to mutate the source image with a prompt
"""
import os
import requests

T2I_URL = "https://api.stability.ai/v2beta/stable-image/generate/core"
SD3_URL = "https://api.stability.ai/v2beta/stable-image/generate/sd3"


def _api_key() -> str:
    key = os.environ.get("STABILITY_API_KEY")
    if not key:
        raise RuntimeError("STABILITY_API_KEY is not set (check your .env file)")
    return key


def text_to_image(prompt: str, aspect_ratio: str = "1:1") -> bytes:
    r = requests.post(
        T2I_URL,
        headers={"Authorization": f"Bearer {_api_key()}", "Accept": "image/*"},
        files={"none": ""},
        data={"prompt": prompt, "aspect_ratio": aspect_ratio, "output_format": "png"},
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
            "strength": str(strength),
            "model": "sd3.5-large",
            "output_format": "png",
        },
        timeout=180,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Stability API error {r.status_code}: {r.text}")
    return r.content
