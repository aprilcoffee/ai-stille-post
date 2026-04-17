"""Tiny wrapper around Stability AI v2beta text-to-image."""
import os
import requests

API_URL = "https://api.stability.ai/v2beta/stable-image/generate/core"


def generate(prompt: str, aspect_ratio: str = "1:1", output_format: str = "png") -> bytes:
    """Generate an image from a text prompt. Returns raw image bytes."""
    api_key = os.environ.get("STABILITY_API_KEY")
    if not api_key:
        raise RuntimeError("STABILITY_API_KEY is not set (check your .env file)")

    response = requests.post(
        API_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "image/*",
        },
        files={"none": ""},  # required by API to force multipart/form-data
        data={
            "prompt": prompt,
            "aspect_ratio": aspect_ratio,
            "output_format": output_format,
        },
        timeout=120,
    )

    if response.status_code != 200:
        raise RuntimeError(f"Stability API error {response.status_code}: {response.text}")

    return response.content
