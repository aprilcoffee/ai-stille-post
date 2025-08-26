# 🎨 AI Image Generator Server

A powerful Gradio-based web server for generating stunning AI images using state-of-the-art diffusion models.

## Features

- **Multiple Models**: Support for Stable Diffusion 2.1 and Stable Diffusion XL
- **Customizable Parameters**: Control over image size, inference steps, guidance scale, and more
- **Negative Prompts**: Specify what to avoid in your generated images
- **Seed Control**: Reproducible results with custom seeds
- **Image Upscaling**: Post-process generated images with high-quality upscaling
- **Gallery View**: Keep track of your recent generations
- **Modern UI**: Beautiful, responsive interface built with Gradio

## Prerequisites

- Python 3.8 or higher
- CUDA-capable GPU (recommended for faster generation)
- At least 8GB VRAM for SDXL, 4GB for SD 2.1

## Installation

1. **Clone the repository**:
   ```bash
   git clone <your-repo-url>
   cd ai-stille-post
   ```

2. **Create a virtual environment** (recommended):
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

## Usage

### Starting the Server

Run the main application:
```bash
python app.py
```

The server will start on `http://localhost:7860` by default.

### First Run

On the first run, the application will download the AI models:
- **Stable Diffusion 2.1**: ~4GB download
- **Stable Diffusion XL**: ~6GB download

This may take several minutes depending on your internet connection.

### Using the Interface

1. **Enter a Prompt**: Describe the image you want to generate
   - Be specific and detailed for better results
   - Include artistic styles, lighting, and composition details

2. **Choose a Model**:
   - **Stable Diffusion 2.1**: Good for most use cases, faster generation
   - **Stable Diffusion XL**: Higher quality, better at complex scenes

3. **Adjust Parameters**:
   - **Width/Height**: Image dimensions (SDXL works best at 1024x1024)
   - **Inference Steps**: More steps = better quality but slower generation
   - **Guidance Scale**: Higher values = more prompt adherence
   - **Seed**: Use the same seed to reproduce results

4. **Generate**: Click the "Generate Image" button and wait for your image

5. **Post-Processing**: Use the upscale feature to increase image resolution

## Example Prompts

- `"A majestic dragon flying over a medieval castle, fantasy art, highly detailed, epic lighting"`
- `"A serene Japanese garden with cherry blossoms, watercolor style, peaceful atmosphere"`
- `"A futuristic cityscape at night with neon lights, cyberpunk aesthetic, rain on streets"`
- `"A cute robot playing with a cat in a cozy living room, digital art, warm lighting"`
- `"An astronaut riding a bicycle on the moon, surreal art, dreamlike atmosphere"`

## Tips for Better Results

### Writing Effective Prompts
- Be specific about style, lighting, and composition
- Include artistic terms like "digital art", "oil painting", "photorealistic"
- Specify camera angles: "wide shot", "close-up", "aerial view"
- Add lighting details: "golden hour", "dramatic lighting", "soft shadows"

### Negative Prompts
Use negative prompts to avoid common issues:
- `"blurry, low quality, distorted, deformed, ugly, bad anatomy"`
- `"watermark, signature, text, logo"`

### Parameter Guidelines
- **Guidance Scale**: 7-12 for balanced results, 15+ for strict prompt following
- **Inference Steps**: 30-50 for good quality, 50+ for best quality
- **Seed**: Use -1 for random, or save good seeds for reproduction

## Troubleshooting

### Common Issues

**"CUDA out of memory"**
- Reduce image dimensions
- Use fewer inference steps
- Try Stable Diffusion 2.1 instead of SDXL

**Slow generation**
- Ensure you're using a GPU
- Reduce inference steps
- Use smaller image dimensions

**Model loading fails**
- Check internet connection
- Ensure sufficient disk space (~10GB free)
- Try running with `--no-cache-dir` flag

### Performance Optimization

For better performance:
1. Use a GPU with at least 8GB VRAM
2. Keep image dimensions reasonable (512x512 or 1024x1024)
3. Use fewer inference steps for faster generation
4. Consider using CPU if GPU memory is limited

## API Usage

The server can also be used programmatically. Here's a simple example:

```python
import requests

def generate_image_api(prompt, model="Stable Diffusion 2.1"):
    url = "http://localhost:7860/api/predict"
    data = {
        "data": [prompt, "", model, 50, 7.5, 512, 512, -1]
    }
    response = requests.post(url, json=data)
    return response.json()
```

## Contributing

Feel free to contribute by:
- Adding new models
- Improving the UI
- Adding new features
- Fixing bugs

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Acknowledgments

- [Stability AI](https://stability.ai/) for the Stable Diffusion models
- [Gradio](https://gradio.app/) for the web interface framework
- [Hugging Face](https://huggingface.co/) for the diffusers library
