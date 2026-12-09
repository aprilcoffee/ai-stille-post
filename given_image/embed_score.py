"""Multimodal embedding score for each generated image (SigLIP 2 by default).

For every generation we compute, with one forward pass:

  match       SigLIP's own probability (0..1) that the image and the
              participant's words belong together, i.e. how the machine reads
              the image against the description.
  similarity  cosine similarity between the generated image and the image the
              participant was given (how far this step drifted, in the
              machine's eyes).

Settings (environment / .env):
  SCORER=siglip2 (default) | off | fake
  EMBED_MODEL=google/siglip2-base-patch16-224  (any SigLIP/SigLIP 2 checkpoint
              name from the Hugging Face cache, or a local folder)
  EMBED_DEVICE=cuda | mps | cpu  (default: best available)

Needs torch + transformers (>= 4.49 for SigLIP 2). If loading fails, scoring
is switched off and the app keeps working without scores.

Note: SigLIP reads at most 64 text tokens, so a long description is scored on
its first ~45 words only. The full text is still used to generate the image.
"""
from __future__ import annotations

import io
import os
import threading
import zlib

MODEL_NAME = os.environ.get("EMBED_MODEL", "google/siglip2-base-patch16-224")
MODE = os.environ.get("SCORER", "siglip2").lower()

_lock = threading.Lock()
_model = _processor = _device = None
_failed = False


def enabled() -> bool:
    return MODE not in ("off", "0", "false", "none") and not _failed


def name() -> str:
    if not enabled():
        return "off"
    return "fake" if MODE == "fake" else MODEL_NAME


def _load() -> None:
    global _model, _processor, _device, _failed
    with _lock:
        if _model is not None or _failed:
            return
        try:
            import torch
            from transformers import AutoModel, AutoProcessor
            _device = os.environ.get("EMBED_DEVICE") or (
                "cuda" if torch.cuda.is_available()
                else "mps" if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()
                else "cpu")
            _processor = AutoProcessor.from_pretrained(MODEL_NAME)
            _model = AutoModel.from_pretrained(MODEL_NAME).to(_device).eval()
            print(f"[score] loaded {MODEL_NAME} on {_device}")
        except Exception as e:  # missing packages, model not downloaded, ...
            _failed = True
            print(f"[score] disabled, could not load {MODEL_NAME}: {e}")


def preload_in_background() -> None:
    if enabled() and MODE != "fake":
        threading.Thread(target=_load, daemon=True).start()


def score(prompt: str, generated_png: bytes, given_png: bytes | None) -> dict | None:
    """Return {"match": 0..1, "similarity": -1..1 or None}, or None if scoring is off."""
    if not enabled():
        return None
    if MODE == "fake":
        h = zlib.crc32(prompt.encode())
        return {"match": round((h % 1000) / 1000, 3), "similarity": round(((h >> 10) % 1000) / 1000, 3)}
    _load()
    if _model is None:
        return None

    import torch
    from PIL import Image

    images = [Image.open(io.BytesIO(generated_png)).convert("RGB")]
    if given_png:
        images.append(Image.open(io.BytesIO(given_png)).convert("RGB"))
    inputs = _processor(text=[prompt], images=images, padding="max_length",
                        max_length=64, truncation=True, return_tensors="pt").to(_device)
    with torch.no_grad():
        out = _model(**inputs)
    match = torch.sigmoid(out.logits_per_image[0, 0]).item()
    emb = out.image_embeds / out.image_embeds.norm(dim=-1, keepdim=True)
    similarity = float(emb[0] @ emb[1]) if given_png else None
    return {"match": round(match, 4),
            "similarity": None if similarity is None else round(similarity, 4)}
