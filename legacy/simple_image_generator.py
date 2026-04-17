import gradio as gr
import torch
from diffusers import StableDiffusionPipeline, DPMSolverMultistepScheduler
from PIL import Image
import os
import time
import threading
import queue
import uuid

# Global variables
sd_pipeline = None
generation_queue = queue.Queue()

# Ensure output directory exists
output_dir = "generated_images"
os.makedirs(output_dir, exist_ok=True)

class SimpleGenerationManager:
    """Simple generation manager"""
    
    def __init__(self):
        self.active_generations = {}
        self.generation_results = {}
    
    def start_generation(self, prompt: str) -> str:
        """Start an image generation task"""
        generation_id = str(uuid.uuid4())
        
        self.active_generations[generation_id] = {
            'prompt': prompt,
            'status': 'queued',
            'start_time': time.time()
        }
        
        generation_queue.put(generation_id)
        return generation_id
    
    def get_generation_status(self, generation_id: str) -> dict:
        """Get the current status of a generation"""
        if generation_id in self.active_generations:
            return self.active_generations[generation_id]
        elif generation_id in self.generation_results:
            return self.generation_results[generation_id]
        else:
            return {'status': 'not_found'}
    
    def complete_generation(self, generation_id: str, image: Image.Image, error: str = None):
        """Mark generation as complete"""
        if generation_id in self.active_generations:
            generation_info = self.active_generations[generation_id]
            generation_info['status'] = 'completed' if error is None else 'failed'
            generation_info['end_time'] = time.time()
            
            if error is None:
                generation_info['image'] = image
                print(f"✅ Generation {generation_id} completed")
            else:
                generation_info['error'] = error
                print(f"❌ Generation {generation_id} failed: {error}")
            
            self.generation_results[generation_id] = generation_info
            del self.active_generations[generation_id]

# Initialize manager
generation_manager = SimpleGenerationManager()

def load_models():
    """Load Stable Diffusion 2.1 model"""
    global sd_pipeline
    
    print("Loading Stable Diffusion 2.1 model...")
    
    if torch.cuda.is_available():
        gpu_name = torch.cuda.get_device_name(0)
        gpu_memory = torch.cuda.get_device_properties(0).total_memory / 1024**3
        print(f"✅ GPU: {gpu_name} ({gpu_memory:.1f}GB)")
    
    try:
        model_id = "stabilityai/stable-diffusion-2-1"
        sd_pipeline = StableDiffusionPipeline.from_pretrained(
            model_id, 
            torch_dtype=torch.float16
        )
        
        # Use DPM-Solver++ scheduler
        sd_pipeline.scheduler = DPMSolverMultistepScheduler.from_config(sd_pipeline.scheduler.config)
        
        if torch.cuda.is_available():
            sd_pipeline = sd_pipeline.to("cuda")
            try:
                sd_pipeline.enable_xformers_memory_efficient_attention()
                print("✓ Enabled xformers memory efficient attention")
            except:
                print("ℹ️ xformers not available, using standard attention")
            print("✓ Stable Diffusion 2.1 loaded on GPU")
        else:
            print("✓ Stable Diffusion 2.1 loaded on CPU")
        
    except Exception as e:
        print(f"✗ Failed to load model: {e}")
        sd_pipeline = None

def generate_image_worker(generation_id: str):
    """Generate image in background"""
    try:
        generation_info = generation_manager.active_generations[generation_id]
        
        if sd_pipeline is None:
            raise Exception("Model not loaded")
        
        with torch.no_grad():
            print(f"🔄 Generating: {generation_info['prompt'][:50]}...")
            image = sd_pipeline(
                prompt=generation_info['prompt'],
                num_inference_steps=20,
                guidance_scale=7.5,
                width=768,  # Base width
                height=512  # 3:2 aspect ratio (768 * 2/3 = 512)
            ).images[0]
        
        generation_manager.complete_generation(generation_id, image)
        
    except Exception as e:
        error_msg = str(e)
        print(f"❌ Generation error: {error_msg}")
        
        if "out of memory" in error_msg.lower() or "cuda" in error_msg.lower():
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                print("🧹 Cleared GPU cache")
        
        generation_manager.complete_generation(generation_id, None, error_msg)

def background_worker():
    """Background worker"""
    while True:
        try:
            generation_id = generation_queue.get(timeout=1)
            if generation_id:
                generate_image_worker(generation_id)
        except queue.Empty:
            continue
        except Exception as e:
            print(f"Worker error: {e}")

# Start background worker
worker_thread = threading.Thread(target=background_worker, daemon=True)
worker_thread.start()

def generate_image(prompt: str):
    """Generate an image"""
    if not prompt.strip():
        return None, "Please enter a prompt."
    
    if sd_pipeline is None:
        return None, "Model not loaded. Please restart the server."
    
    # Start generation
    generation_id = generation_manager.start_generation(prompt)
    return generation_id, f"🚀 Started generating image..."

def check_status(generation_id: str):
    """Check generation status"""
    if not generation_id:
        return None, "No generation in progress"
    
    status = generation_manager.get_generation_status(generation_id)
    
    if status['status'] == 'not_found':
        return None, "Generation not found"
    elif status['status'] == 'queued':
        return None, "Queued..."
    elif status['status'] == 'completed':
        image = status.get('image')
        if image is not None:
            if hasattr(image, 'mode') and image.mode != 'RGB':
                image = image.convert('RGB')
        return image, "✅ Generation completed!"
    elif status['status'] == 'failed':
        return None, f"❌ Generation failed: {status.get('error', 'Unknown error')}"
    else:
        return None, "🔄 Generating..."

# Load models
load_models()

# Create simple interface
with gr.Blocks(
    title="Simple Image Generator",
    theme=gr.themes.Soft(),
    css="""
    .gradio-container {
        max-width: 800px !important;
        margin: 0 auto !important;
    }
    """
) as demo:
    
    gr.HTML("""
    <div style="text-align: center; margin-bottom: 2rem;">
        <h1>🎨 Simple Image Generator</h1>
        <p>Enter a text prompt and generate images with AI</p>
    </div>
    """)
    
    # State
    current_generation_id = gr.State("")
    
    with gr.Row():
        with gr.Column(scale=1):
            # Text Prompt
            gr.Markdown("### 📝 Text Prompt")
            prompt_input = gr.Textbox(
                label="Describe your image",
                placeholder="A beautiful sunset over mountains, a cat sitting on a chair...",
                lines=3
            )
            
            # Generate Button
            generate_btn = gr.Button("🚀 Generate Image", variant="primary", size="lg")
        
        with gr.Column(scale=1):
            # Status
            gr.Markdown("### 📊 Status")
            status_display = gr.Textbox(
                label="Status",
                interactive=False,
                value="Ready to generate"
            )
            
            # Generated Image
            gr.Markdown("### 🖼️ Generated Image")
            image_display = gr.Image(
                label="Image",
                type="pil",
                height=500
            )
    
    # Event handlers
    def handle_generate(prompt):
        generation_id, message = generate_image(prompt)
        return generation_id, message
    
    def poll_status(generation_id):
        image, message = check_status(generation_id)
        return image, message
    
    # Connect events
    generate_btn.click(
        fn=handle_generate,
        inputs=[prompt_input],
        outputs=[current_generation_id, status_display]
    )
    
    # Auto-poll for status
    timer = gr.Timer(2.0)  # Check every 2 seconds
    timer.tick(
        fn=poll_status,
        inputs=[current_generation_id],
        outputs=[image_display, status_display]
    )

if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",
        server_port=7860,
        share=True,
        show_error=True,
        inbrowser=True,
        auth=None
    )
