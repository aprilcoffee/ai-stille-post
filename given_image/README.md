# Ekphrasis Slide

A public, asynchronous web app built around one repeated act: **describing what you see**.

A participant is given one image: the current end of a chain. They describe it,
a generative model turns the description back into an image, and that image
becomes the new end of the chain, given to the next, unrelated participant.
Nobody sees the earlier descriptions or the start of the chain, only the given image.
Several chains run in parallel and continuously.

This grows out of the workshop prototype in [`../archive/stille_post/`](../archive/stille_post/),
which ran in synchronous rounds with fixed groups. Here there are no rounds and
no groups: anyone can join at any time.

## Pages

| Page | Who | What |
|---|---|---|
| `/` | participants | The given image at the top of a red slide, a place to write beside it. The words are written once: after the first image is made they are locked, and "try again" makes a new image from the same words. Each try lands on the slide under the given image with its SigLIP 2 resemblance as a stamp; earlier tries stay as small prints to choose from. "Pass on" sends the chosen image down the slide into the chain. New images take the given image's format. |
| `/chains` | public, linked from `/` | One long page that scrolls downward and never ends: words, then the image made from them, then the next words, along a red slide. At a chain's end it jumps to another chain through a fork, a shared word, or at random. Click any image to change chain there. The address always points at the image you are on, so it can be shared; the dice starts somewhere at random; `?drift=1` scrolls by itself. |
| `/screen` | installation | Full-screen slideshow: each chain from seed to newest end, image and description. `?seconds=8` sets the time per image, `?chain=<id>` shows one chain. |
| `/admin` | you | Start chains from seed images, close/reopen chains, hide unwanted images, release held images, download the archive. |

## How a chain moves

- **Who gets what.** A participant is given the open chain end that has waited
  longest, so stalled chains get picked up first. Nobody is given an image they
  made, and "Give me a different image" skips one.
- **Holding.** A given image is held for that participant for 30 minutes
  (renewed while their page is open), so two people normally don't work on the same end.
- **Branching.** If every open end is already held, the next person is given
  one anyway. Both then submit onto the same image and the chain **splits into a
  tree**. The archive shows splits as stacked branches. Set
  `BRANCH_ON_CONFLICT=0` to keep chains strictly linear (people then wait).
- **Private seeds.** A chain's seed can be kept private (a personal photo, for
  example): only the first person given it ever sees it. The archive and `/screen`
  start that chain at step 1, with the words someone wrote about an image the
  reader never sees, and the server answers 404 to anyone else asking for the
  seed image. Set it with `python server.py add-seed --private photo.jpg`, the
  checkbox when uploading in `/admin`, or "Keep seed private" on an existing chain.
- **Generations.** Each participant can generate up to 8 drafts per given image
  (`MAX_DRAFTS`), which caps API cost, then passes one on.
- **Machine reading (SigLIP 2).** Every generation is scored by a multimodal
  embedding model, shown under the image and stored with every step:
  - *Resemblance to the given image* (shown): cosine similarity between the new image and the one the participant was given, i.e. how far this step drifted in the machine's eyes.
  - *Match with the words* (stored only, for analysis): SigLIP's probability that the image and the description belong together.

  SigLIP reads at most 64 text tokens, so long descriptions are scored on their first ~45 words (the image is still generated from the full text).

## Run it

```bash
cd given_image
pip install -r requirements.txt          # add requirements-score.txt for SigLIP 2 scores
python server.py                          # http://localhost:5070
```

Add seed images, either in `/admin` or from the command line:

```bash
python server.py add-seed ../archive/stille_post/initial/*.png
```

To try it without an API key or spending credits, use placeholder images
(and `SCORER=fake` for made-up scores if SigLIP 2 isn't installed):

```bash
GENERATOR=fake python server.py
```

SigLIP 2 loads in the background when the server starts (from your Hugging Face
cache, or downloaded on first use). The terminal prints `[score] loaded ...`, or
`[score] disabled ...` with the reason; without it the app runs without scores.

## Settings (environment variables or `.env`)

| Variable | Default | |
|---|---|---|
| `STABILITY_API_KEY` | — | Required unless `GENERATOR=fake`. |
| `ADMIN_TOKEN` | — | **Set this on a public server.** Admin is then at `/admin?token=...`. Without it, admin only works from the same machine. |
| `SECRET_KEY` | generated | Signs the anonymous participant cookie. Generated once into `data/.secret_key` if unset. |
| `PORT` | `5070` | |
| `DATA_DIR` | `./data` | Where chains, images and drafts are stored. |
| `ARCHIVE_PUBLIC` | `1` | `0` hides `/chains` and `/screen` from the public (admin can still see them with the token). With `1`, participants can read earlier descriptions in `/chains` before writing their own. |
| `LEASE_MINUTES` | `30` | How long a given image is held for one participant. |
| `MAX_DRAFTS` | `8` | Generations per participant per given image. |
| `BRANCH_ON_CONFLICT` | `1` | `0` = never split chains. |
| `GENERATOR` | `stability` | `fake` for placeholder images. |
| `FAKE_POOL` | — | With `GENERATOR=fake`: a folder of PNGs to return instead of placeholders (for demos). |
| `STABILITY_MODEL` | `sd3.5-flash` | |
| `SCORER` | `siglip2` | `off` to skip scoring, `fake` for made-up scores while testing. |
| `EMBED_MODEL` | `google/siglip2-base-patch16-224` | Any SigLIP / SigLIP 2 checkpoint name or local folder, e.g. `google/siglip2-so400m-patch14-384` for a larger model. |
| `EMBED_DEVICE` | auto | `cuda`, `mps` or `cpu`. |

## Data on disk

```
data/
  chains/<chain_id>/
    chain.json          # title, status, and every step: parent, description, SigLIP scores, time
    nodes/<node_id>.png
  drafts/<participant>/ # every generated draft, including ones not passed on
  assignments.json      # who currently holds which image
```

Everything is plain JSON and PNG, so the archive stays readable without the app.
Participants are anonymous: a random id in a cookie, never shown publicly.

## Running publicly

Run one server process (state is kept in files with a process-wide lock), for example:

```bash
pip install gunicorn
gunicorn -w 1 --threads 8 -b 0.0.0.0:5070 server:app
```

Put it behind HTTPS (e.g. Caddy or nginx), set `ADMIN_TOKEN`, and back up `data/`.

## Design

A photocopied zine on a playground: off-white paper with grain, black ink, and
one red, the slide. Three voices, three typefaces: what people write in
Courier Prime, shouts and labels in Anton, the interface, kept small, in
Archivo Narrow. Buttons are icons where they can be. The type size never
changes with the length of the words. A ladder beside the words gains a red
rung for every line written. Images are taped prints and are never cropped.
The SigLIP score is a red rubber stamp and is only shown when it is real.
`/screen` and `/admin` keep the earlier plain look (`static/style.css`).

Animation uses [Motion](https://motion.dev), vendored in `static/vendor/`, only
in answer to an action (a new image sliding down to land, the chosen image sliding on into the chain).
If the font service can't be reached, or the visitor prefers reduced motion,
the pages work the same with fallback fonts and without animation.
