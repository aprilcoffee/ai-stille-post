# stille_post

A multiplayer "telephone game" with images. One central server, many players.
Each round, every group's image is passed to the next group, who must reinterpret
it through a new prompt. Concepts mutate as they travel around the table.

## Setup

1. Repo root `.env` must contain `STABILITY_API_KEY=...`
2. Drop seed images into `initial/` named `A.png` … `H.png` (max 8 groups).
   Falls back to any `.png` in the folder if a specific letter is missing.
3. Install:
   ```bash
   pip install -r requirements.txt
   ```
4. Run:
   ```bash
   python server.py
   ```
   Server listens on `0.0.0.0:5050`. Reachable at `http://<host>:5050/`.

## Roles

* **Admin / server**: open `http://<host>:5050/`. Set the number of groups
  (2–8), click *Start*. Watch submission status. Click *Advance* to move to
  the next round once everyone has submitted.
* **Players**: open `http://<host>:5050/play?group=A` (or `?group=B`, etc.) on
  each player's device.

## How a round works

1. Each player sees a **source image** (round 1 = the seed, later rounds = the
   previous group's submission).
2. They write a prompt and click **Generate**. They can regenerate as many
   times as they want.
3. When happy, they click **Submit**. That draft is locked into the chain.
4. The admin advances the round when everyone has submitted.

## Concept routing

In round R, group G works on **concept (G − R + 1) mod N** — i.e. the concept
that was *seeded* by group `(G − R + 1) mod N`. With 4 groups (A,B,C,D):

| Round | A works on | B works on | C works on | D works on |
|-------|------------|------------|------------|------------|
| 1     | concept A  | concept B  | concept C  | concept D  |
| 2     | concept D  | concept A  | concept B  | concept C  |
| 3     | concept C  | concept D  | concept A  | concept B  |
| 4     | concept B  | concept C  | concept D  | concept A  |

So with 4 rounds, every concept passes through every group exactly once.

## On-disk layout

```
games/<game-id>/
  meta.json
  concepts/
    concept_A/
      r0_origin.png        # initial/A.png
      r1_groupA.png        # group A's first generation
      r1_groupA.json       # prompt, strength, timestamps
      r2_groupB.png        # group B saw r1_groupA, made this
      r3_groupC.png
      r4_groupD.png
    concept_B/ ...
    concept_C/ ...
    concept_D/ ...
  drafts/                  # transient pre-submit drafts; safe to delete
    r1/groupA/draft_<uuid>.png
```

To trace **the journey of one concept**, just open `concepts/concept_X/` —
the files are sorted by round and tagged with the group that handled each step.

## Notes

* Drafts are kept on disk until the game ends; if you want to clean up, just
  `rm -rf games/<id>/drafts`.
* Strength controls how much the source is preserved (0.3 = subtle changes,
  0.95 = mostly ignore the source).
* The Stability call uses the SD3.5-Large `image-to-image` endpoint.
