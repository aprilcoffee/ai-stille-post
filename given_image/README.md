# The Given Image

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
| `/` | participants | Shows the given image. Write a description, generate (a few tries), pass one image on. |
| `/archive` | public | Every chain from its seed to its newest end, with each description. Updates live. |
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
- **Generations.** Each participant can generate up to 8 drafts per given image
  (`MAX_DRAFTS`), which caps API cost, then passes one on.
- **CLIP hint.** If the optional CLIP packages are installed, each draft shows a
  small "machine match" score: how close the model thinks the image is to the
  words. It's stored with every step for later analysis.

## Run it

```bash
cd given_image
pip install -r requirements.txt          # add requirements-clip.txt for the CLIP score
python server.py                          # http://localhost:5070
```

Add seed images, either in `/admin` or from the command line:

```bash
python server.py add-seed ../archive/stille_post/initial/*.png
```

To try it without an API key or spending credits, use placeholder images:

```bash
GENERATOR=fake python server.py
```

## Settings (environment variables or `.env`)

| Variable | Default | |
|---|---|---|
| `STABILITY_API_KEY` | — | Required unless `GENERATOR=fake`. |
| `ADMIN_TOKEN` | — | **Set this on a public server.** Admin is then at `/admin?token=...`. Without it, admin only works from the same machine. |
| `SECRET_KEY` | generated | Signs the anonymous participant cookie. Generated once into `data/.secret_key` if unset. |
| `PORT` | `5070` | |
| `DATA_DIR` | `./data` | Where chains, images and drafts are stored. |
| `ARCHIVE_PUBLIC` | `1` | `0` hides `/archive` and `/screen` from the public (admin can still see them with the token). |
| `LEASE_MINUTES` | `30` | How long a given image is held for one participant. |
| `MAX_DRAFTS` | `8` | Generations per participant per given image. |
| `BRANCH_ON_CONFLICT` | `1` | `0` = never split chains. |
| `GENERATOR` | `stability` | `fake` for placeholder images. |
| `STABILITY_MODEL` | `sd3.5-flash` | |
| `CLIP` | `on` | `off` to skip scoring even if installed. |
| `CLIP_MODEL` | `openai/clip-vit-base-patch32` | |

## Data on disk

```
data/
  chains/<chain_id>/
    chain.json          # title, status, and every step: parent, description, CLIP score, time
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
