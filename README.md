# ai-stille-post

Two small projects sharing one Stability AI key (in `.env`):

## [`clean_generator/`](clean_generator/)

Plain Gradio web app: type a prompt, get an image, download it.
Binds to `0.0.0.0:7860`, so it's reachable on your public IP out of the box.

```bash
cd clean_generator
pip install -r requirements.txt
python app.py
```

## [`stille_post/`](stille_post/)

Multiplayer "telephone game" with images. A central Flask server orchestrates
rounds; each group's image gets passed to the next group, who must reinterpret
it through a new prompt.

```bash
cd stille_post
pip install -r requirements.txt
python server.py
```

Then open:
- **Server / admin**: `http://<host>:5050/`
- **Players**: `http://<host>:5050/play?group=A` (one URL per group)

The on-disk layout (`stille_post/games/<id>/concepts/concept_X/`) is organised
by **concept**, not by round, so you can scroll one folder to watch a single
idea mutate as it travels through the groups.

See each subfolder's README for details.

## Configuration

Repo root `.env`:
```
STABILITY_API_KEY=sk-...
```

## Legacy

The previous local-Stable-Diffusion scripts live in [`legacy/`](legacy/) for
reference. Nothing in the new projects depends on them.
