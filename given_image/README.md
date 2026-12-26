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
| `/` | participants | The given image at the top of a red line, a place to write beside it. The words are written once: after the first image is made they are locked, and "try again" makes a new image from the same words. Each try appears under the given image without its score: the choice is made by looking. Earlier tries stay as small prints to choose from. "Pass on" sends the chosen image into the chain. New images take the given image's format. |
| `/chains` | public (not linked from `/`: a participant knows only the given image) | Every chain is a red line going down, one step per unit. An open chain shows only its shape: the line, its forks and its ends (dashed square: waiting; red dot: being described now). A closed chain shows its images; click it to read it beside the field, straight down the line: image, words, image, words, so the words lie between the image they describe and the one they made. Open chains come first. While the page is open it asks every 15 s whether anything changed: a new step grows down its line, and a chain that closes lights up from top to bottom where it stands. A chain that reached its length ends in a red bar, one stopped earlier in a grey bar. The button at the top (or `?view=map`) turns to the map: every image of the closed chains as a point in 3D, placed by how the machine (SigLIP 2) sees it, so how far a chain drifted is a distance you can see. Drag to turn, scroll or pinch to zoom; open circles show where the machine places the words themselves; `?drift=1` turns the map slowly by itself. The address follows what you read (`/chains/<chain>/<step>`); the shuffle button opens a chain at random; `?reading=<id>` shows only the branches kept in that reading. |
| `/screen` | installation | Full screen on a dark ground, closed chains only, one at a time: the view goes down the red line on the words alone, lights the last image, and travels back up with every image lit as it passes: to a fork and down the next branch in words, at last to the first image. `?seconds=8` sets how long an image is held (the way up takes half of that per step), `?chain=<id>` shows one chain, `?reading=<id>` one reading. |
| `/admin` | you | Start chains from seed images, close/reopen chains, take down the words or the image of one step (the chain goes on; the public gets `prompt`/`url` null and `redacted`), hide a step with everything after it (the extreme case), release held images, download the archive. |

## How a chain moves

- **Who gets what.** A participant is given the open chain end that has waited
  longest, so stalled chains get picked up first. Nobody is given an image they
  made. A participant may refuse one image ("Not this one"); the next one stays with
  them until they have described it or its time runs out. The server holds this, so a reload does not
  give a new refusal (a browser that clears its cookie is a new participant).
- **Holding.** A given image is held for that participant for 30 minutes
  (renewed while their page is open), so two people normally don't work on the same end.
- **Branching.** If every open end is already held, the next person is given
  one anyway. Both images then follow the same one and the chain **splits into a
  tree**. The archive shows splits as stacked branches. Set
  `BRANCH_ON_CONFLICT=0` to keep chains strictly linear (people then wait).
- **Private seeds.** A chain's seed can be kept private (a personal photo, for
  example): only the first person given it ever sees it. The archive and `/screen`
  start that chain at step 1, with the words someone wrote about an image the
  reader never sees, and the server answers 404 to anyone else asking for the
  seed image. Set it with `python server.py add-seed --private photo.jpg`, the
  checkbox when uploading in `/admin`, or "Keep seed private" on an existing chain.
- **The return.** When a chain someone wrote in has closed, `/` tells them once, before it gives
  them a new image, and links to their step. Only in the same browser. What they were told is kept
  in their own cookie, not on the server.
- **A shared device.** Open `/?shared=1` on a device many visitors use: once the next image is asked for it is a
  new participant, with their own consent and no return. Opening that address again does the same
  for someone who walked away.
- **One image.** The words make one image, and it is the chain's next step the moment it is made,
  whether or not the page is still open. There is no second try and no choice. Its maker sees it
  for a moment (the server gives it to them for two minutes); after that it is closed to them too
  until the chain has closed. If no image could be made, nothing is counted and the words can be
  changed and sent again. If the chain was closed by hand meanwhile, the image is kept but goes nowhere.
- **Machine reading (SigLIP 2).** Every generation is scored by a multimodal
  embedding model and stored with every step. The scores are for the research (research.csv) and
  the admin only: never shown to a participant, on `/chains`, or in the static copy.
  - *Resemblance to the given image*: cosine similarity between the new image and the one the participant was given, i.e. how far this step drifted in the machine's eyes.
  - *Match with the words*: SigLIP's probability that the image and the description belong together.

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
`[score] disabled ...` with the reason; without it the app runs without scores until it is
restarted. `/admin` shows the same, and how many steps have no place on the map yet.

## Settings (environment variables or `.env`)

| Variable | Default | |
|---|---|---|
| `STABILITY_API_KEY` | — | Required with `GENERATOR=stability`. |
| `ADMIN_TOKEN` | — | Needed for `/admin`; without it nobody is admin, also on your own machine (for local work put e.g. `ADMIN_TOKEN=dev` in `.env`). Open `/admin?token=...` once: the token is kept in the session cookie and taken out of the address. |
| `DAILY_GENERATIONS` | `110` | Images made per day on the whole site, so also the steps the chains can grow in a day: one image per step (about 1000 € / 20,000 images over six months). When they are used up, participants are told to come back tomorrow. `0`: no cap. The day turns at the server's midnight (set `TZ`). |
| `SECRET_KEY` | generated | Signs the anonymous participant cookie. Generated once into `data/.secret_key` if unset. |
| `PORT` | `5070` | |
| `DATA_DIR` | `./data` | Where the database and the images are stored. |
| `DEMO` | `0` | `1` serves the sample chains in `DEMO_DATA_DIR` instead of the archive, to try out layouts. The real archive is never touched; `/admin` says when demo data is on. |
| `DEMO_DATA_DIR` | `./data-demo` | The sample data folder. Any data folder works here, including an old one of JSON files (it is imported on first start). |
| `ARCHIVE_PUBLIC` | `1` | `0` hides `/chains` and `/screen` from the public (admin can still see them with the token). With `1`, a closed chain is public whole (images, words, its place on the map); an open chain only as its shape (steps, branches, times), so nobody reads the words before writing their own. Reopening a chain by hand closes it again if it is due. |
| `LEASE_MINUTES` | `30` | How long a given image is held for one participant. |
| `PHASE` | `running` | `archive` once the run is over (after `python server.py close-all`): `/` goes to `/chains`, taking part answers 410, the model is not loaded; admin can still hide a step and export. |
| `CONSENT_VERSION` | `draft-2` | The version of the terms on `/privacy`. A participant agrees to it (`POST /api/consent`) before any image is made, since the words leave this server then; a new version asks everyone again. research.csv records which version applied to each image. |
| `GENERATIONS_PER_IP_HOUR` | `20` | Images one address may make in an hour (counted under a keyed hash, never the IP itself). Over it, `/api/generate` answers 429 with `limit: "ip"`. `0`: no limit. |
| `GENERATIONS_AT_ONCE` | `5` | Images made at the same time. Over it, `/api/generate` answers 429 with `limit: "busy"` and `retry_after` (seconds); the words are kept and nothing is counted. Each image holds a server thread, so keep it below `threads` in `gunicorn.conf.py` (8), or the other pages wait too. `0`: no limit. |
| `RATE_EXEMPT_IPS` | — | Comma-separated addresses the hourly limit does not apply to, e.g. the venue's network, where every visitor shares one address. The daily cap still applies. |
| `TRUSTED_PROXIES` | `0` | How many proxies (Caddy, nginx) stand in front of the app; `1` behind one. Needed for the limit above, else every request comes from the proxy's address. Never set it higher than true: the address could then be faked. |
| `MAX_DEPTH` | `12` | A chain grows this many steps: an end this deep is not given out, and the chain closes when every end has reached it. `0`: no limit. (Not decided yet.) |
| `MAX_CHAIN_DAYS` | `30` | A chain closes this many days after it started (checked every minute), wherever its ends are, so a stalled end does not hold it open. It waits only for people who hold an image from it: they can still pass on, nobody new joins. `0`: no limit. (Not decided yet.) |
| `BRANCH_ON_CONFLICT` | `1` | `0` = never split chains. |
| `GENERATOR` | `stability` | `comfy` to generate on Comfy Cloud with SD3.5 open weights (chosen for the six months), `fake` for placeholder images. |
| `FAKE_POOL` | — | With `GENERATOR=fake`: a folder of PNGs to return instead of placeholders (for demos). |
| `COMFY_API_KEY` | — | Required with `GENERATOR=comfy` (from platform.comfy.org; needs a Comfy Cloud subscription). |
| `COMFY_CKPT` | `sd3.5_medium_incl_clips_t5xxlfp8scaled.safetensors` | Checkpoint on Comfy Cloud. |
| `COMFY_STEPS` | `28` | Sampling steps (more is slower and finer). |
| `COMFY_TIMEOUT` | `120` | Seconds to wait for one image (one takes about 40). A failed status request is asked again until then. Then the job is cancelled on Comfy Cloud (best effort) and nothing is counted. |
| `STABILITY_MODEL` | `sd3.5-flash` | |
| `SCORER` | `siglip2` | `off` to skip scoring, `fake` for made-up scores while testing. |
| `EMBED_MODEL` | `google/siglip2-base-patch16-224` | Any SigLIP / SigLIP 2 checkpoint name or local folder, e.g. `google/siglip2-so400m-patch14-384` for a larger model. |
| `EMBED_DEVICE` | auto | `cuda`, `mps` or `cpu`. |

## The map

Each step's image, and the words that made it, are embedded with the same SigLIP 2
model that scores them (table `embeddings`). The map is a principal-component
projection of all image embeddings to three axes, rebuilt when the archive changes
(`atlas.py`). New steps are embedded in the background after they are passed on;
`python server.py embed` embeds everything not yet on the map (for an imported
archive, or after changing `EMBED_MODEL`). Without the model (`SCORER=fake` or `off`)
nothing is measured and the map says so, laying chains out by order and depth only.
Private seeds are never on the map.

## Data on disk

```
data/
  archive.db            # SQLite: chains, steps, every image made, who holds which image, map embeddings
  chains/<chain_id>/nodes/<node_id>.png   # the image of each step
  drafts/<participant>/<draft_id>.png     # an image that could not go on (its chain had closed)
  thumbs/               # smaller copies, made on demand (safe to delete)
```

The database has five tables: `embeddings` (for the map), `chains`, `nodes` (each step: its parent, the
words that made it, SigLIP scores, author, time, hidden or not), `drafts` (every
image made, linked to the image it answers and to the step it
became) and `assignments` (who holds which image until when). SQLite is part of
Python: there is no database server to install or run.

"Download the archive" in `/admin` (or `python server.py export-bundle out.zip`) gives a zip
anyone can read without the app: `archive.db`, `chains/<id>/chain.json`, every image (the steps, and
the few that could not go on), `research.csv` and `events.csv`. It is written to `DATA_DIR/exports/` first.

`research.csv` alone: `/api/admin/export.csv` or `python server.py export-csv out.csv`. One row per
image made: the words, word and token counts (`siglip_truncated`: SigLIP read only the first 64
tokens), the scores, the generator and scorer models (recorded from this version on) and the
time it took (`chosen` is 0 for an image that could not go on). Participants are a keyed hash, the same in every export. Note that
`archive.db` and the draft folders still hold the raw anonymous ids.

`events.csv` (`/api/admin/events.csv`; `export-csv out.csv` writes it beside, as
`out-events.csv`) is what left no image behind: `given` (with `branch`: the end was already held,
and `depth`), `skip`, `generate_failed` (the kind of error only, never the provider's message),
`lease_expired` (let go without an image; `expired_at`: when, since the
row's time is when it was noticed) and `paused` (no image to give
today; at most once an hour per participant). One row per event, with time, participant (the same
keyed hash), chain and step. No words: what was written and not sent is not kept. Never public.

At the end of the run: `python server.py close-all`, `python server.py embed` (every step needs
its place on the map), then `python server.py export-static site/`. It writes what the public
API gives as JSON at the same paths (`api/archive.json`, `api/map.json`,
`api/map/chain/<cid>.json`) and every public image as `img/<cid>/<nid>-<w>.jpg` (160, 320, 960
wide), no drafts; `static.json` says what is there. It refuses while a chain is open or a step
has no place. With it come the pages: `index.html` (the chains; a chain's address is
`index.html#/<chain>/<step>`), `screen.html` (the installation), `impressum.html`, `privacy.html`,
and `static/` with the fonts (Anton, Courier Prime, Archivo Narrow, SIL Open Font License, licences
in `static/fonts/`), so the copy asks nothing of Google or of this server. Any static host will do;
to look at it here, run this beside `site/` and open http://localhost:8000/index.html
(`python -m http.server` turns away some of a browser's requests, and the page can stay empty):

```bash
python -c "from flask import Flask; Flask('__main__', static_folder='site', static_url_path='').run(port=8000)"
```

Curation (`/admin/curate`): a branch is named by its chain and its end (the last step's id) and
marked keep or out (or left undecided) in one draft, with a title and an introduction. Only a closed
chain can be marked. Fixing the draft copies the kept branches into a read-only reading named by
the day (`2026-12-19`, a second one that day `2026-12-19-2`); the draft stays. The public reads
the fixed readings at `/api/readings` and `/api/reading/<id>`, and the static copy writes them as
`api/readings.json` and `api/reading/<id>.json`; it warns (on the console and in `static.json`)
about a kept branch whose end has been hidden since. `static.json`'s `default_reading` is still
`null`. The curator's notes on a step (`curator_note`, `branch_note`) are shown on the admin
pages only, never in a public API or the static copy. Marking, fixing and notes stay possible with
`PHASE=archive`.

A data folder from an earlier version (`chains/*/chain.json`) is imported into
`archive.db` the first time the app starts on it; the old files are kept,
renamed `chain.imported.json`.

Participants are anonymous: a random id in a cookie, never shown publicly.

## Moving to a server

1. Stop the app (or take a consistent copy while it runs:
   `python server.py backup archive-copy.db`, then copy the image folders).
2. Copy the whole `data/` folder to the server.
3. Start the app there with `DATA_DIR` pointing at it. Nothing else moves:
   everything the archive is lives in that folder.

Run one server process, for example:

```bash
pip install gunicorn
gunicorn -b 0.0.0.0:5070 server:app    # in this folder: gunicorn.conf.py sets one process, 8 threads
```

Put it behind HTTPS (e.g. Caddy or nginx), set `ADMIN_TOKEN` and `SECRET_KEY`
(and `TRUSTED_PROXIES=1` behind one proxy), and back up `data/` every night (below).

`/healthz` is for a monitor (an uptime service, or a cron job with `curl -f`): 200 with
`{"ok", "db", "phase", "scorer", "daily_generations", "generations_today"}`, 503 if the database
cannot be read. It gives no content.

### Nightly backup

`python server.py backup <file>` copies the database with SQLite's own backup API: a whole,
consistent copy even while the app is writing (WAL mode), so the app keeps running. The images
are plain files that are only ever added, so `rsync` copies the new ones. Keep the copies on
another machine: a backup on the same disk is lost with it.

An example (every name and path below is a placeholder; put in your own):

```sh
#!/bin/sh
# backup.sh: the database, then the images, to another machine
set -eu
APP=/srv/ekphrasis/given_image             # where server.py is
DATA=/srv/ekphrasis/data                   # DATA_DIR
KEEP=/srv/ekphrasis/backups                # database copies on this machine
DEST="backup-user@BACKUP-HOST:ekphrasis"   # the other machine (placeholder)
DAYS=14                                    # how many nightly database copies to keep

mkdir -p "$KEEP"
cd "$APP" && DATA_DIR="$DATA" python server.py backup "$KEEP/archive-$(date +%F).db"
find "$KEEP" -name 'archive-*.db' -mtime +"$DAYS" -delete
rsync -a --delete "$KEEP/" "$DEST/db/"                 # the same DAYS copies there
rsync -a "$DATA/chains" "$DATA/drafts" "$DEST/images/" # never --delete: images are kept
```

```cron
# crontab -e on the server: every night at 03:30 (server time)
30 3 * * * /srv/ekphrasis/backup.sh >> /var/log/ekphrasis-backup.log 2>&1
```

To restore: stop the app, put a copy back as `DATA_DIR/archive.db` and the image folders back in
`DATA_DIR`, start the app. Try a restore once on another machine before the run starts.

## Running the six months

What to run, and when. `APP-HOST` is the server, `example.org` its public address and
`ARCHIVE-HOST` wherever the static copy will live: placeholders, replace them with your own.
Commands run on `APP-HOST` in the app folder, with the same `.env` the app uses.
`test_server.py::test_six_months` walks this whole path on fake data.

**Before the opening**

1. In `.env`: `GENERATOR=comfy` and `COMFY_API_KEY`, `ADMIN_TOKEN`, `SECRET_KEY`, `CONSENT_VERSION` (the version
   of the text on `/privacy`), `TRUSTED_PROXIES=1` behind Caddy or nginx, `RATE_EXEMPT_IPS` for
   the venue's network. Keep `DAILY_GENERATIONS`, `MAX_DEPTH` and `MAX_CHAIN_DAYS` unless the
   budget or the plan changes.
2. Start the app (see "Moving to a server") and check `https://example.org/healthz`.
3. Seeds: `python server.py add-seed seeds/*.jpg` (`--private` for a seed only the first
   participant sees).
4. Set up the nightly backup (below) and restore it once on another machine.
5. Walk through it once yourself: agree, describe, see it go. Then `/admin?token=...`.

**Months 1 to 4: running**

- Look at `/admin` now and then: take down words or an image that should not be public, hide a
  step if it must go with everything after it. Chains close by themselves (depth or days).
- `/healthz` shows the images made today against `DAILY_GENERATIONS`: each is one step of a chain.
- New seeds whenever the open chains run low: `python server.py add-seed ...`.
- If the terms on `/privacy` change, raise `CONSENT_VERSION` and restart: everyone is asked again.
- For the research, any time: `python server.py export-csv research-$(date +%F).csv` (also writes
  `research-<date>-events.csv`).

**Month 4: the selection**

- `/admin/curate`: mark the ends of closed chains keep or out, give the reading a title and an
  introduction, fix it. A fixed reading is public at `/api/readings`; the draft stays, so a
  later reading can be fixed the same way.

**Month 6: the end**

1. `python server.py close-all`: every open chain closes; nobody is holding an image any more.
   Leave some days before the next step: only while `/` is still there are people told that the
   chain they wrote in has closed.
2. Set `PHASE=archive` in `.env` and restart: taking part ends, the archive stays readable,
   hiding a step and curation still work.
3. `python server.py embed`: every step gets its place on the map (slow on a CPU; it can run
   while the archive is online).
4. The last selection in `/admin/curate`, if there is one.
5. Keep everything: `python server.py export-bundle ekphrasis-final.zip`,
   `python server.py export-csv research-final.csv`, `python server.py backup archive-final.db`,
   and copy them off `APP-HOST`.
6. `python server.py export-static site/`. If an image file is missing or broken it stops and names
   the step: restore the file from a backup, or hide that image in `/admin`. Read its warnings (a kept branch hidden since it was
   fixed). Look at it (the command is under "Data on disk"), then copy `site/` to `ARCHIVE-HOST`
   (any static host; no server, no database). Which reading it opens with
   (`default_reading` in `static.json`) is still to be decided.
7. Once the copy is online and checked, `APP-HOST` can be shut down. The bundle and the backup
   are the archive from then on; the API keys can be revoked.

## Design

Black on off-white paper, square and straight, with one red: a thin line, the
slope, running from the given image down to the one made from the words, and
in `/chains` down through every image. What people write is set in Courier
Prime; the interface, kept small, in Archivo Narrow. Buttons are icons where
they can be. The type size never changes with the length of the words. Images
are never cropped.
`/screen` is the same line on a dark ground (`static/screen.css`); `/admin` keeps the earlier
plain look (`static/style.css`).

Motion is plain CSS, a fade, and only in answer to an action (a new image
appearing, the image passed on). The fonts are served from `static/fonts`,
never from Google. If the visitor prefers reduced motion, the pages work the
same without animation.
