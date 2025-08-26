"""
Configuration file for the AI Image Generator Server
"""

# Server Configuration
SERVER_HOST = "0.0.0.0"
SERVER_PORT = 7860
SHARE_SERVER = False  # Set to True to create a public link

# Model Configuration
MODELS = {
    "Stable Diffusion 2.1": {
        "model_id": "stabilityai/stable-diffusion-2-1",
        "scheduler": "EulerDiscreteScheduler",
        "torch_dtype": "float16",
        "max_width": 1024,
        "max_height": 1024,
        "default_width": 512,
        "default_height": 512,
        "min_steps": 10,
        "max_steps": 100,
        "default_steps": 50,
        "min_guidance": 1.0,
        "max_guidance": 20.0,
        "default_guidance": 7.5,
        "requires_gpu": True,
        "min_vram_gb": 4
    },
    "Stable Diffusion XL": {
        "model_id": "stabilityai/stable-diffusion-xl-base-1.0",
        "scheduler": None,  # Uses default scheduler
        "torch_dtype": "float16",
        "variant": "fp16",
        "use_safetensors": True,
        "max_width": 1024,
        "max_height": 1024,
        "default_width": 1024,
        "default_height": 1024,
        "min_steps": 10,
        "max_steps": 100,
        "default_steps": 50,
        "min_guidance": 1.0,
        "max_guidance": 20.0,
        "default_guidance": 7.5,
        "requires_gpu": True,
        "min_vram_gb": 8
    }
}

# Default Generation Parameters
DEFAULT_PROMPT = "A beautiful sunset over mountains, digital art, highly detailed"
DEFAULT_NEGATIVE_PROMPT = "blurry, low quality, distorted, deformed, ugly, bad anatomy"
DEFAULT_MODEL = "Stable Diffusion 2.1"

# UI Configuration
UI_THEME = "Soft"  # Gradio theme
MAX_GALLERY_IMAGES = 8
GALLERY_COLUMNS = 2

# Upscaling Configuration
MAX_UPSCALE_FACTOR = 4.0
DEFAULT_UPSCALE_FACTOR = 2.0
UPSCALE_METHOD = "lanczos"  # Options: "lanczos", "bicubic", "bilinear"

# Performance Configuration
ENABLE_ATTENTION_SLICING = True
ENABLE_MEMORY_EFFICIENT_ATTENTION = True
ENABLE_XFORMERS = True  # Requires xformers package
USE_CPU_OFFLOAD = False  # Offload to CPU to save VRAM

# Example Prompts
EXAMPLE_PROMPTS = [
    "A majestic dragon flying over a medieval castle, fantasy art, highly detailed, epic lighting",
    "A serene Japanese garden with cherry blossoms, watercolor style, peaceful atmosphere",
    "A futuristic cityscape at night with neon lights, cyberpunk aesthetic, rain on streets",
    "A cute robot playing with a cat in a cozy living room, digital art, warm lighting",
    "An astronaut riding a bicycle on the moon, surreal art, dreamlike atmosphere",
    "A magical forest with glowing mushrooms and fairy lights, fantasy landscape",
    "A steampunk airship floating above Victorian London, detailed mechanical design",
    "A cozy coffee shop interior with warm lighting, people reading books, intimate atmosphere"
]

# Negative Prompt Templates
NEGATIVE_PROMPT_TEMPLATES = {
    "general": "blurry, low quality, distorted, deformed, ugly, bad anatomy",
    "artistic": "watermark, signature, text, logo, artist name",
    "photorealistic": "cartoon, anime, illustration, painting, drawing",
    "portrait": "extra limbs, missing limbs, floating limbs, disconnected limbs"
}

# File Paths
OUTPUT_DIR = "generated_images"
CACHE_DIR = ".cache"
MODEL_CACHE_DIR = ".cache/models"

# Logging Configuration
LOG_LEVEL = "INFO"
LOG_FILE = "server.log"

# Security Configuration
ENABLE_API = True
API_RATE_LIMIT = 10  # requests per minute
ALLOWED_ORIGINS = ["*"]  # CORS settings

# Advanced Configuration
ENABLE_MODEL_CACHING = True
AUTO_DOWNLOAD_MODELS = True
CLEANUP_CACHE_ON_STARTUP = False
