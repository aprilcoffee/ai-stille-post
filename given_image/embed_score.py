"""Multimodal embedding score for each generated image (SigLIP 2 by default).

For every generation we compute, with one forward pass:

  match       SigLIP's own probability (0..1) that the image and the
              participant's words belong together, i.e. how the machine reads
              the image against the description.
  similarity  cosine similarity between the generated image and the image the
              participant was given (how far this step drifted, in the
              machine's eyes).
  to_seed     cosine similarity between the generated image and the chain's
              seed image (how far the chain has drifted so far). Only when the
              caller passes the seed; its embedding is cached per seed_key.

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
_failed = ""   # why the model could not be loaded
_seed_embs: dict = {}   # seed_key -> normalised image embedding of that chain's seed


def enabled() -> bool:
    return MODE not in ("off", "0", "false", "none") and not _failed


def name() -> str:
    if not enabled():
        return "off"
    return "fake" if MODE == "fake" else MODEL_NAME


def status() -> str:
    """For the admin: is the scorer working, and if not, why."""
    if _failed:
        return f"not working: {_failed}"
    if not enabled() or MODE == "fake":
        return name()
    return MODEL_NAME if _model is not None else f"{MODEL_NAME}, not loaded yet"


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
            _failed = f"{type(e).__name__}: {e}"
            print(f"[score] disabled, could not load {MODEL_NAME}: {e}")


def preload_in_background() -> None:
    if enabled() and MODE != "fake":
        threading.Thread(target=_load, daemon=True).start()


def score(prompt: str, generated_png: bytes, given_png: bytes | None,
          seed_png: bytes | None = None, seed_key: str | None = None) -> dict | None:
    """Return {"match": 0..1, "similarity": -1..1 or None[, "to_seed": -1..1]},
    or None if scoring is off. to_seed is added only when seed_png is given."""
    if not enabled():
        return None
    if MODE == "fake":
        h = zlib.crc32(prompt.encode())
        # fake: true (additive) marks numbers that were not measured; the archive ignores their
        # to_seed for the turn and the drift ruler, so a demo submission never draws a false turn
        out = {"match": round((h % 1000) / 1000, 3), "similarity": round(((h >> 10) % 1000) / 1000, 3),
               "fake": True}
        if seed_png is not None:
            # plausible, not measured: SigLIP 2 to-seed values in the demo run from about .5 to .85
            out["to_seed"] = round(0.5 + ((h >> 20) % 350) / 1000, 3)
        return out
    _load()
    if _model is None:
        return None

    import torch
    from PIL import Image

    images = [Image.open(io.BytesIO(generated_png)).convert("RGB")]
    if given_png:
        images.append(Image.open(io.BytesIO(given_png)).convert("RGB"))
    cached_seed = _seed_embs.get(seed_key) if seed_key else None
    embed_seed = seed_png is not None and cached_seed is None
    if embed_seed:
        images.append(Image.open(io.BytesIO(seed_png)).convert("RGB"))
    inputs = _processor(text=[prompt], images=images, padding="max_length",
                        max_length=64, truncation=True, return_tensors="pt").to(_device)
    with torch.no_grad():
        out = _model(**inputs)
    match = torch.sigmoid(out.logits_per_image[0, 0]).item()
    emb = out.image_embeds / out.image_embeds.norm(dim=-1, keepdim=True)
    similarity = float(emb[0] @ emb[1]) if given_png else None
    result = {"match": round(match, 4),
              "similarity": None if similarity is None else round(similarity, 4),
              # over 64, SigLIP read only the start of the words (export.py: siglip_truncated)
              "text_tokens": len(_processor.tokenizer(prompt)["input_ids"])}
    if seed_png is not None:
        seed_emb = emb[-1].detach() if embed_seed else cached_seed
        if embed_seed and seed_key:
            _seed_embs[seed_key] = seed_emb
        result["to_seed"] = round(float(emb[0] @ seed_emb.to(emb.device)), 4)
    return result


def embed(pngs: list[bytes], texts: list[str]) -> tuple[list[list[float]], list[list[float]]] | None:
    """Normalised SigLIP embeddings for images and for texts (in the model's shared space),
    or None when there is no real model (off or fake). Used for the map in /chains."""
    if not enabled() or MODE == "fake":
        return None
    _load()
    if _model is None:
        return None
    import torch
    from PIL import Image

    def norm(e):
        e = getattr(e, "pooler_output", e)
        return (e / e.norm(dim=-1, keepdim=True)).float().cpu().tolist()

    img_out, txt_out = [], []
    with torch.no_grad():
        for i in range(0, len(pngs), 16):
            ims = [Image.open(io.BytesIO(b)).convert("RGB") for b in pngs[i:i + 16]]
            img_out += norm(_model.get_image_features(**_processor(images=ims, return_tensors="pt").to(_device)))
        for i in range(0, len(texts), 32):
            t = _processor(text=texts[i:i + 32], padding="max_length", max_length=64,
                           truncation=True, return_tensors="pt").to(_device)
            txt_out += norm(_model.get_text_features(**t))
    return img_out, txt_out
