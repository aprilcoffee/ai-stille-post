import gradio as gr
import torch
from diffusers import StableDiffusionPipeline, EulerDiscreteScheduler
from diffusers import StableDiffusionXLPipeline
import numpy as np
from PIL import Image
import cv2
import os
from typing import Optional, Tuple

# Global variables for models
sd_pipeline = None
sdxl_pipeline = None

def load_models():
    """Load the AI models for image generation"""
    global sd_pipeline, sdxl_pipeline
    
    print("Loading models...")
    
    # Load Stable Diffusion 2.1
    try:
        model_id = "stabilityai/stable-diffusion-2-1"
        scheduler = EulerDiscreteScheduler.from_pretrained(model_id, subfolder="scheduler")
        sd_pipeline = StableDiffusionPipeline.from_pretrained(
            model_id, 
            scheduler=scheduler, 
            torch_dtype=torch.float16
        )
        if torch.cuda.is_available():
            sd_pipeline = sd_pipeline.to("cuda")
        print("✓ Stable Diffusion 2.1 loaded successfully")
    except Exception as e:
        print(f"✗ Failed to load Stable Diffusion 2.1: {e}")
    
    # Load Stable Diffusion XL
    try:
        sdxl_pipeline = StableDiffusionXLPipeline.from_pretrained(
            "stabilityai/stable-diffusion-xl-base-1.0",
            torch_dtype=torch.float16,
            variant="fp16",
            use_safetensors=True
        )
        if torch.cuda.is_available():
            sdxl_pipeline = sdxl_pipeline.to("cuda")
        print("✓ Stable Diffusion XL loaded successfully")
    except Exception as e:
        print(f"✗ Failed to load Stable Diffusion XL: {e}")

def generate_image(
    prompt: str,
    negative_prompt: str = "",
    model_choice: str = "Stable Diffusion 2.1",
    num_inference_steps: int = 50,
    guidance_scale: float = 7.5,
    width: int = 512,
    height: int = 512,
    seed: int = -1
) -> Tuple[Image.Image, str]:
    """
    Generate an image based on the provided parameters
    
    Args:
        prompt: Text description of the image to generate
        negative_prompt: Text description of what to avoid in the image
        model_choice: Which model to use for generation
        num_inference_steps: Number of denoising steps
        guidance_scale: How closely to follow the prompt
        width: Image width
        height: Image height
        seed: Random seed for reproducibility
    
    Returns:
        Tuple of (generated_image, generation_info)
    """
    
    if not prompt.strip():
        return None, "Please provide a prompt for image generation."
    
    # Set random seed if provided
    if seed != -1:
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed(seed)
    
    try:
        if model_choice == "Stable Diffusion 2.1":
            if sd_pipeline is None:
                return None, "Stable Diffusion 2.1 model not loaded. Please check the console for errors."
            
            # Ensure dimensions are multiples of 8
            width = (width // 8) * 8
            height = (height // 8) * 8
            
            image = sd_pipeline(
                prompt=prompt,
                negative_prompt=negative_prompt,
                num_inference_steps=num_inference_steps,
                guidance_scale=guidance_scale,
                width=width,
                height=height
            ).images[0]
            
        elif model_choice == "Stable Diffusion XL":
            if sdxl_pipeline is None:
                return None, "Stable Diffusion XL model not loaded. Please check the console for errors."
            
            # SDXL works best with 1024x1024
            if width != 1024 or height != 1024:
                width, height = 1024, 1024
            
            image = sdxl_pipeline(
                prompt=prompt,
                negative_prompt=negative_prompt,
                num_inference_steps=num_inference_steps,
                guidance_scale=guidance_scale,
                width=width,
                height=height
            ).images[0]
        
        else:
            return None, f"Unknown model: {model_choice}"
        
        # Generate info text
        info = f"Generated with {model_choice}\nPrompt: {prompt}\nSteps: {num_inference_steps}, Guidance: {guidance_scale}\nSize: {width}x{height}"
        if seed != -1:
            info += f"\nSeed: {seed}"
        
        return image, info
        
    except Exception as e:
        return None, f"Error generating image: {str(e)}"

def upscale_image(image: Image.Image, scale_factor: float = 2.0) -> Image.Image:
    """Upscale the generated image using OpenCV"""
    if image is None:
        return None
    
    # Convert PIL to OpenCV format
    img_array = np.array(image)
    img_array = cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)
    
    # Get new dimensions
    height, width = img_array.shape[:2]
    new_width = int(width * scale_factor)
    new_height = int(height * scale_factor)
    
    # Upscale using Lanczos interpolation
    upscaled = cv2.resize(img_array, (new_width, new_height), interpolation=cv2.INTER_LANCZOS4)
    
    # Convert back to PIL
    upscaled_rgb = cv2.cvtColor(upscaled, cv2.COLOR_BGR2RGB)
    return Image.fromarray(upscaled_rgb)

# Load models when the script starts
load_models()

# Create the Gradio interface
with gr.Blocks(
    title="AI Image Generator",
    theme=gr.themes.Soft(),
    css="""
    .gradio-container {
        max-width: 1200px !important;
        margin: 0 auto !important;
    }
    .main-header {
        text-align: center;
        margin-bottom: 2rem;
    }
    """
) as demo:
    
    gr.HTML("""
    <div class="main-header">
        <h1>🎨 AI Image Generator</h1>
        <p>Generate stunning images using state-of-the-art AI models</p>
    </div>
    """)
    
    with gr.Row():
        with gr.Column(scale=1):
            # Input controls
            gr.Markdown("### Generation Settings")
            
            prompt = gr.Textbox(
                label="Prompt",
                placeholder="A beautiful sunset over mountains, digital art, highly detailed",
                lines=3
            )
            
            negative_prompt = gr.Textbox(
                label="Negative Prompt",
                placeholder="blurry, low quality, distorted",
                lines=2
            )
            
            model_choice = gr.Radio(
                choices=["Stable Diffusion 2.1", "Stable Diffusion XL"],
                value="Stable Diffusion 2.1",
                label="Model"
            )
            
            with gr.Row():
                width = gr.Slider(
                    minimum=256, maximum=1024, value=512, step=64,
                    label="Width"
                )
                height = gr.Slider(
                    minimum=256, maximum=1024, value=512, step=64,
                    label="Height"
                )
            
            with gr.Row():
                num_steps = gr.Slider(
                    minimum=10, maximum=100, value=50, step=5,
                    label="Inference Steps"
                )
                guidance_scale = gr.Slider(
                    minimum=1.0, maximum=20.0, value=7.5, step=0.5,
                    label="Guidance Scale"
                )
            
            seed = gr.Number(
                label="Seed (-1 for random)",
                value=-1,
                precision=0
            )
            
            generate_btn = gr.Button("🚀 Generate Image", variant="primary", size="lg")
            
            # Upscale controls
            gr.Markdown("### Post-Processing")
            upscale_factor = gr.Slider(
                minimum=1.0, maximum=4.0, value=2.0, step=0.5,
                label="Upscale Factor"
            )
            upscale_btn = gr.Button("🔍 Upscale Image")
        
        with gr.Column(scale=1):
            # Output area
            gr.Markdown("### Generated Image")
            output_image = gr.Image(label="Generated Image", type="pil")
            output_info = gr.Textbox(label="Generation Info", lines=4, interactive=False)
            
            # Gallery for multiple generations
            gr.Markdown("### Recent Generations")
            gallery = gr.Gallery(
                label="Gallery",
                show_label=False,
                elem_id="gallery",
                columns=2,
                rows=2,
                height="auto"
            )
    
    # Event handlers
    def generate_and_update_gallery(prompt, negative_prompt, model_choice, num_steps, 
                                  guidance_scale, width, height, seed):
        image, info = generate_image(
            prompt, negative_prompt, model_choice, num_steps, 
            guidance_scale, width, height, seed
        )
        if image:
            return image, info, [image]
        return None, info, []
    
    def upscale_current_image(image, factor):
        if image is None:
            return None, "No image to upscale"
        upscaled = upscale_image(image, factor)
        return upscaled, f"Image upscaled by {factor}x"
    
    # Connect events
    generate_btn.click(
        fn=generate_and_update_gallery,
        inputs=[prompt, negative_prompt, model_choice, num_steps, 
                guidance_scale, width, height, seed],
        outputs=[output_image, output_info, gallery]
    )
    
    upscale_btn.click(
        fn=upscale_current_image,
        inputs=[output_image, upscale_factor],
        outputs=[output_image, output_info]
    )
    
    # Add some example prompts
    gr.Examples(
        examples=[
            ["A majestic dragon flying over a medieval castle, fantasy art, highly detailed, epic lighting"],
            ["A serene Japanese garden with cherry blossoms, watercolor style, peaceful atmosphere"],
            ["A futuristic cityscape at night with neon lights, cyberpunk aesthetic, rain on streets"],
            ["A cute robot playing with a cat in a cozy living room, digital art, warm lighting"],
            ["An astronaut riding a bicycle on the moon, surreal art, dreamlike atmosphere"]
        ],
        inputs=prompt,
        label="Example Prompts"
    )

if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",
        server_port=7860,
        share=False,
        show_error=True
    )
