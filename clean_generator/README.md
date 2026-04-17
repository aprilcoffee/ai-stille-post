# clean_generator

Plain & simple Gradio image generator using the Stability AI API.

## Setup

1. From the repo root, ensure `.env` contains:
   ```
   STABILITY_API_KEY=sk-...
   ```
2. Install:
   ```bash
   pip install -r requirements.txt
   ```
3. Run:
   ```bash
   python app.py
   ```

## Public IP access

`app.py` binds to `0.0.0.0:7860`, so it is reachable at `http://<your-public-ip>:7860`
as long as port 7860 is open in your firewall / security group.

If you don't have a public IP, set `share=True` in `demo.launch(...)` to get a
temporary `*.gradio.live` URL, or run behind a tunnel (e.g. cloudflared, ngrok).

## Usage

1. Type a prompt.
2. Pick an aspect ratio.
3. Click **Generate**.
4. Use the download icon on the image (top-right) to save the PNG.
