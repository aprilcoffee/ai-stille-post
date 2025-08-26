# �� AI Image Generator - Clean Server

A simple, clean Gradio-based web server for generating AI images with group-based submissions.

## Features

- **Simple Interface**: Clean, intuitive UI for image generation
- **Group Management**: Submit images for specific groups (0-10)
- **Automatic Polling**: Images appear automatically when ready
- **Background Processing**: Non-blocking image generation
- **File Management**: Automatic saving and organization of submitted images

## Prerequisites

- Python 3.8 or higher
- CUDA-capable GPU (recommended for faster generation)
- At least 4GB VRAM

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

Run the clean server:
```bash
python clean_server.py
```

The server will start on `http://localhost:7860` and create a shareable link.

### First Run

On the first run, the application will download the Stable Diffusion 2.1 model (~4GB). This may take several minutes depending on your internet connection.

### Using the Interface

1. **Select Group**: Choose your group number (0-10)
2. **Enter Prompt**: Describe the image you want to generate
3. **Generate**: Click "Generate" to start image creation
4. **Wait**: The image will automatically appear when ready (checks every 2 seconds)
5. **Submit**: Click "Submit" to save the image to your group folder

### File Organization

Generated images are automatically saved in the `submitted_images/` directory with the naming format:
```
group_{group_number}_{timestamp}.png
```

A `submissions.json` file tracks all submissions with metadata.

## Example Prompts

- `"A beautiful sunset over mountains, digital art, highly detailed"`
- `"A cute robot playing with a cat in a cozy living room"`
- `"A futuristic cityscape at night with neon lights"`
- `"A serene Japanese garden with cherry blossoms"`
- `"An astronaut riding a bicycle on the moon"`

## Tips for Better Results

- Be specific about style, lighting, and composition
- Include artistic terms like "digital art", "oil painting", "photorealistic"
- Specify camera angles: "wide shot", "close-up", "aerial view"
- Add lighting details: "golden hour", "dramatic lighting", "soft shadows"

## Technical Details

- **Model**: Stable Diffusion 2.1 with DPM-Solver++ scheduler
- **Image Size**: 768x768 pixels (higher resolution)
- **Inference Steps**: 20 (optimized for DPM-Solver++)
- **Guidance Scale**: 7.5 (balanced creativity/prompt adherence)
- **Auto-polling**: Checks for completed images every 2 seconds

## Troubleshooting

- **Model Loading Issues**: Ensure you have sufficient disk space (~4GB) and a stable internet connection
- **GPU Issues**: The server will fall back to CPU if CUDA is not available
- **Memory Issues**: Close other applications to free up VRAM

## License

This project is licensed under the MIT License - see the LICENSE file for details.
