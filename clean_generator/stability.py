"""Stability AI v2beta — text-to-image using SD3.5 Flash."""
import os
import requests

# All SD3 family models go through the same endpoint; the `model` field selects.
SD3_URL = "https://api.stability.ai/v2beta/stable-image/generate/sd3"
MODEL = "sd3.5-flash"   # change here if Stability renames it


def generate(prompt: str, aspect_ratio: str = "1:1", output_format: str = "png") -> bytes:
    """Generate an image from a text prompt. Returns raw image bytes."""
    api_key = os.environ.get("STABILITY_API_KEY")
    if not api_key:
        raise RuntimeError("STABILITY_API_KEY is not set (check your .env file)")

    response = requests.post(
        SD3_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "image/*",
        },
        files={"none": ""},  # forces multipart/form-data
        data={
            "prompt": prompt,
            "mode": "text-to-image",
            "model": MODEL,
            "aspect_ratio": aspect_ratio,
            "output_format": output_format,
        },
        timeout=120,
    )

    if response.status_code != 200:
        raise RuntimeError(f"Stability API error {response.status_code}: {response.text}")

    return response.content
