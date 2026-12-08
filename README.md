# ai-stille-post

## Archive

[`archive/stille_post/`](archive/stille_post/) — a multiplayer image
"telephone game" (Flask + Stability AI API). Each round, every group gets the
previous group's image, writes a new prompt, and generates a new image; concepts
mutate as they travel around the room. No longer actively developed — see its
README for setup and usage.

```bash
cd archive/stille_post
pip install -r requirements.txt
python server.py
```

Requires `STABILITY_API_KEY=sk-...` in a `.env` file at the repo root.

The earlier `legacy/` (local Stable Diffusion) scripts and the `clean_generator/`
Gradio app were removed; they remain in git history.
