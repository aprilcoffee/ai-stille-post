# Stille Post

A multiplayer image-telephone game. Each round, every group receives the previous
group's image as inspiration, writes a text prompt, and generates a new image. Concepts
mutate as they travel around the room.

---

## 1 — Prerequisites

- Python 3.10 or newer
- A [Stability AI](https://platform.stability.ai) account with an API key

---

## 2 — API key (.env)

Create a file called `.env` in the **root of the repository** (the same folder
that contains `clean_generator/` and `stille_post/`):

```
STABILITY_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

> The server looks for `.env` in its own folder first, then up to two levels up.
> Never commit this file — it is already listed in `.gitignore`.

---

## 3 — Initial images

Each group starts the game with their own seed image. Place them in:

```
stille_post/initial/
```

**Naming** — one file per group letter:

| Group | File name |
|-------|-----------|
| A     | `A.png` or `A.jpg` |
| B     | `B.png` or `B.jpg` |
| C     | `C.png` or `C.jpg` |
| …     | … |

**Accepted formats:** PNG or JPG/JPEG (any mix is fine).  
**Recommended size:** at least 512 × 512 px, roughly square.  
**Placeholder images** for groups A–H are already in the folder — replace them
with your own before starting the game.

If a group letter is missing (e.g. you have 6 groups but only placed A–D), the
server falls back to any image it finds in the folder.

---

## 4 — Install & run

```bash
cd stille_post
pip install -r requirements.txt
python server.py
```

The server starts on port **5050** and is reachable from any device on the same
network at `http://<your-computer-ip>:5050`.

To find your IP: **System Settings → Network → Wi-Fi → Details → IP Address**
(e.g. `192.168.1.42`).

---

## 5 — How to run a game

There are three pages, all served from the same server:

| Page | URL | Who uses it |
|------|-----|-------------|
| Admin | `http://<host>:5050/` | You (game host) |
| Player | `http://<host>:5050/play?group=A` | Each group |
| Results | `http://<host>:5050/results` | Everyone — view any game |

### Server / admin (you)

Open `http://localhost:5050/` in your browser.

1. **All games** — shows every past game. Click **Activate** to resume a previous
   game, or start fresh below.
2. **Start a new game** — enter the number of groups (2–8) and click **Start new game**.
3. **Active game panel** shows:
   - Which group is working on which concept this round.
   - Submission status per group (✓ submitted / … waiting).
   - **Advance to next round** — click when everyone is done (or whenever you
     want to move on).
   - **Concept chains** — a visual timeline showing how each idea mutated.

### Players

Each group opens their own URL on their own device:

| Group | URL |
|-------|-----|
| A | `http://<host>:5050/play?group=A` |
| B | `http://<host>:5050/play?group=B` |
| C | `http://<host>:5050/play?group=C` |
| … | … |

**Each round:**
1. Look at the **source image** shown on screen.
2. Write a prompt describing what you want to make (you are inspired by the source,
   but generation is purely text — your prompt is all that matters).
3. Click **Generate**. You can generate as many times as you like.
4. When you're happy, click **Submit**. The UI shows "Submitted ✓" and waits.
5. Once the admin advances, your screen refreshes with the next round's source image.

> If you refresh or lose connection, your last draft and prompt are automatically
> restored — you won't lose your work.

---

### Results gallery (everyone)

Open `http://<host>:5050/results` — works during and after the game, no login needed.

- **Left sidebar** lists all games, newest first. The active game has a green dot.
- **Click any game** to load its full concept chains.
- Each concept shows a scrollable row: seed → round 1 → round 2 → … with arrows
  between each step.
- The page refreshes automatically every 5 seconds, so you can leave it on a
  screen and watch submissions appear in real time.

---

## 6 — How concepts travel

With 4 groups (A, B, C, D) over 4 rounds:

| Round | A works on | B works on | C works on | D works on |
|-------|------------|------------|------------|------------|
| 1     | concept A  | concept B  | concept C  | concept D  |
| 2     | concept D  | concept A  | concept B  | concept C  |
| 3     | concept C  | concept D  | concept A  | concept B  |
| 4     | concept B  | concept C  | concept D  | concept A  |

After 4 rounds every concept has passed through every group exactly once.

---

## 7 — Where files are saved

```
stille_post/
  initial/          ← put your seed images here
  games/            ← created automatically, ignored by git
    <game-id>/
      meta.json     ← game state
      concepts/
        concept_A/
          r0_origin.png       ← your seed image
          r1_groupA.png       ← group A's round-1 submission
          r1_groupA.json      ← prompt + timestamp
          r2_groupB.png       ← group B's round-2 submission
          …
      drafts/       ← temporary, safe to delete
```

Open `concepts/concept_X/` to see the full chain of mutations for one idea.
