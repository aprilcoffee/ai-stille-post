"""Plain, simple Gradio image generator. Public-IP friendly."""
import io
import os
from pathlib import Path

import gradio as gr
from dotenv import load_dotenv
from PIL import Image

import stability

# Load .env from current dir or one level up
ROOT = Path(__file__).resolve().parent
for env_path in (ROOT / ".env", ROOT.parent / ".env"):
    if env_path.exists():
        load_dotenv(env_path)
        break


ASPECT_RATIOS = ["1:1", "16:9", "9:16", "3:2", "2:3", "4:5", "5:4", "21:9"]


def generate(prompt: str, aspect_ratio: str):
    if not prompt.strip():
        raise gr.Error("Please enter a prompt.")
    try:
        png_bytes = stability.generate(prompt.strip(), aspect_ratio=aspect_ratio)
    except Exception as e:
        raise gr.Error(str(e))
    return Image.open(io.BytesIO(png_bytes))


with gr.Blocks(title="AI Image Generator") as demo:
    gr.Markdown("# AI Image Generator\nType a prompt, generate, then right-click the image to save it (or use the download link below).")

    with gr.Row():
        with gr.Column(scale=1):
            prompt = gr.Textbox(label="Prompt", lines=3, placeholder="A serene Japanese garden at dusk, watercolor")
            aspect = gr.Dropdown(choices=ASPECT_RATIOS, value="1:1", label="Aspect ratio")
            btn = gr.Button("Generate", variant="primary")
        with gr.Column(scale=1):
            out = gr.Image(label="Result", type="pil", height=600)
            download = gr.File(label="Download PNG", interactive=False)

    def generate_and_save(p, a):
        img = generate(p, a)
        # Save to a temp file so gr.File can serve it
        import tempfile
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".png")
        img.save(tmp.name)
        return img, tmp.name

    btn.click(fn=generate_and_save, inputs=[prompt, aspect], outputs=[out, download])


if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",        # bind to all interfaces -> reachable on public IP
        server_port=int(os.environ.get("PORT", 7860)),
        share=True,                    # gives you a free https://*.gradio.live public URL
        show_error=True,
        theme=gr.themes.Soft(),
    )
