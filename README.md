# ai-stille-post

## [`given_image/`](given_image/) — The Given Image

A public, asynchronous, continuously running image-telephone web app. A
participant is given the current end of a chain, describes it, a model turns the
description into a new image, and that image is given to the next person.
Many chains run in parallel and can branch. See its README to run it.

```bash
cd given_image
pip install -r requirements.txt
python server.py
```

Requires `STABILITY_API_KEY=sk-...` in a `.env` file at the repo root
(or `GENERATOR=fake` to try it without one).

## Archive

[`archive/stille_post/`](archive/stille_post/) — the synchronous workshop
prototype (fixed groups, admin-advanced rounds) that The Given Image grows out of.
No longer actively developed.

The earlier `legacy/` (local Stable Diffusion) scripts and the `clean_generator/`
Gradio app were removed; they remain in git history.
