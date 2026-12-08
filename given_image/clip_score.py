"""Optional CLIP similarity between a prompt and the image made from it.

Shown to participants only as a small hint: how closely the machine thinks
the image matches the words. Needs the packages in requirements-clip.txt;
without them, or with CLIP=off, scoring is skipped and the app works as normal.
"""
from __future__ import annotations

import io
import os
import threading

MODEL_NAME = os.environ.get("CLIP_MODEL", "openai/clip-vit-base-patch32")
_lock = threading.Lock()
_model = None
_processor = None
_failed = False


def enabled() -> bool:
    return os.environ.get("CLIP", "on").lower() not in ("off", "0", "false") and not _failed


def _load():
    global _model, _processor, _failed
    with _lock:
        if _model is not None or _failed:
            return
        try:
            from transformers import CLIPModel, CLIPProcessor
            _model = CLIPModel.from_pretrained(MODEL_NAME).eval()
            _processor = CLIPProcessor.from_pretrained(MODEL_NAME)
            print(f"[clip] loaded {MODEL_NAME}")
        except Exception as e:  # missing packages, no network, ...
            _failed = True
            print(f"[clip] disabled: {e}")


def score(prompt: str, png: bytes) -> float | None:
    """Cosine similarity (roughly 0.1 to 0.4 in practice), or None if unavailable."""
    if not enabled():
        return None
    _load()
    if _model is None:
        return None
    import torch
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("RGB")
    inputs = _processor(text=[prompt], images=image, return_tensors="pt",
                        padding=True, truncation=True)
    with torch.no_grad():
        out = _model(**inputs)
    img = out.image_embeds / out.image_embeds.norm(dim=-1, keepdim=True)
    txt = out.text_embeds / out.text_embeds.norm(dim=-1, keepdim=True)
    return round(float((img * txt).sum()), 4)


def preload_in_background() -> None:
    if enabled():
        threading.Thread(target=_load, daemon=True).start()
