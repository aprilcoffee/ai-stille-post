import gradio as gr
import torch
from diffusers import AutoPipelineForText2Image
import numpy as np
from PIL import Image
import os
import json
import time
from datetime import datetime
from typing import Dict, List, Tuple, Optional
import threading
import queue
import uuid

# Global variables for server state
sd_pipeline = None
user_sessions: Dict[str, Dict] = {}
generation_queue = queue.Queue()
submitted_images: List[Dict] = []
output_dir = "submitted_images"

# Ensure output directory exists
os.makedirs(output_dir, exist_ok=True)

class ImageGenerationManager:
    """Manages image generation with progress tracking"""
    
    def __init__(self):
        self.active_generations: Dict[str, Dict] = {}
        self.generation_results: Dict[str, Dict] = {}
    
    def start_generation(self, session_id: str, prompt: str, group: int, 
                        negative_prompt: str = "", steps: int = 50, 
                        guidance: float = 7.5) -> str:
        """Start an image generation task"""
        
        generation_id = str(uuid.uuid4())
        
        # Store generation info
        self.active_generations[generation_id] = {
            'session_id': session_id,
            'prompt': prompt,
            'group': group,
            'negative_prompt': negative_prompt,
            'steps': steps,
            'guidance': guidance,
            'status': 'queued',
            'progress': 0,
            'start_time': time.time()
        }
        
        # Add to generation queue
        generation_queue.put(generation_id)
        
        return generation_id
    
    def get_generation_status(self, generation_id: str) -> Dict:
        """Get the current status of a generation"""
        if generation_id in self.active_generations:
            return self.active_generations[generation_id]
        elif generation_id in self.generation_results:
            return self.generation_results[generation_id]
        else:
            return {'status': 'not_found'}
    
    def update_progress(self, generation_id: str, progress: int):
        """Update generation progress"""
        if generation_id in self.active_generations:
            self.active_generations[generation_id]['progress'] = progress
    
    def complete_generation(self, generation_id: str, image: Image.Image, error: str = None):
        """Mark generation as complete"""
        if generation_id in self.active_generations:
            generation_info = self.active_generations[generation_id]
            generation_info['status'] = 'completed' if error is None else 'failed'
            generation_info['progress'] = 100 if error is None else 0
            generation_info['end_time'] = time.time()
            
            if error is None:
                generation_info['image'] = image
            
            # Move to results
            self.generation_results[generation_id] = generation_info
            del self.active_generations[generation_id]

# Initialize the manager
generation_manager = ImageGenerationManager()

def clear_cuda_memory():
    """Clear CUDA memory to prevent allocation issues"""
    if torch.cuda.is_available():
        try:
            torch.cuda.empty_cache()
            torch.cuda.synchronize()
        except:
            pass  # Ignore CUDA errors during cleanup

def load_models():
    """Load the AI models for image generation with simple SDXL Turbo"""
    global sd_pipeline
    
    print("Loading SDXL Turbo model...")
    
    # Check GPU availability
    if torch.cuda.is_available():
        gpu_name = torch.cuda.get_device_name(0)
        gpu_memory = torch.cuda.get_device_properties(0).total_memory / 1024**3
        print(f"✅ GPU detected: {gpu_name} ({gpu_memory:.1f}GB)")
    else:
        print("⚠️ No CUDA GPU detected")
    
    try:
        # Set environment variables to avoid CUDA allocator issues
        os.environ['PYTORCH_CUDA_ALLOC_CONF'] = 'max_split_size_mb:64'
        os.environ['CUDA_LAUNCH_BLOCKING'] = '1'
        
        # Try loading with different approach
        print("Loading SDXL Turbo with CUDA 12.6 optimizations...")
        sd_pipeline = AutoPipelineForText2Image.from_pretrained(
            "stabilityai/sdxl-turbo", 
            torch_dtype=torch.float16, 
            variant="fp16",
            device_map="auto"  # Let the model handle device placement
        )
        
        print("✓ SDXL Turbo loaded successfully on GPU")
        
    except Exception as e:
        print(f"✗ Failed to load SDXL Turbo: {e}")
        print("Trying alternative loading method...")
        
        try:
            # Alternative loading without device_map
            sd_pipeline = AutoPipelineForText2Image.from_pretrained(
                "stabilityai/sdxl-turbo", 
                torch_dtype=torch.float16, 
                variant="fp16"
            )
            
            if torch.cuda.is_available():
                sd_pipeline = sd_pipeline.to("cuda")
                print("✓ SDXL Turbo loaded successfully on GPU (alternative method)")
            else:
                print("✓ SDXL Turbo loaded on CPU")
                
        except Exception as e2:
            print(f"✗ Alternative method also failed: {e2}")
            print("Trying CPU fallback...")
            
            try:
                # CPU fallback
                sd_pipeline = AutoPipelineForText2Image.from_pretrained(
                    "stabilityai/sdxl-turbo", 
                    torch_dtype=torch.float32
                )
                print("✓ SDXL Turbo loaded on CPU (slower but functional)")
                
            except Exception as e3:
                print(f"✗ CPU fallback also failed: {e3}")
                sd_pipeline = None
        
    except Exception as e:
        print(f"✗ Failed to load SDXL Turbo: {e}")
        print("Trying to load with CPU fallback...")
        
        try:
            # Try loading on CPU as fallback
            sd_pipeline = AutoPipelineForText2Image.from_pretrained(
                "stabilityai/sdxl-turbo", 
                torch_dtype=torch.float32
            )
            print("✓ SDXL Turbo loaded on CPU (slower but functional)")
            
        except Exception as e2:
            print(f"✗ CPU fallback also failed: {e2}")
            sd_pipeline = None

def generate_image_with_progress(generation_id: str):
    """Generate image with progress updates and error handling"""
    try:
        generation_info = generation_manager.active_generations[generation_id]
        generation_manager.update_progress(generation_id, 10)
        
        if sd_pipeline is None:
            raise Exception("Model not loaded. Please restart the server.")
        
        # Generate image with SDXL Turbo optimized settings
        with torch.no_grad():
            image = sd_pipeline(
                prompt=generation_info['prompt'],
                negative_prompt=generation_info['negative_prompt'],
                num_inference_steps=1,  # SDXL Turbo only needs 1 step
                guidance_scale=generation_info['guidance'],
                width=512,  # SDXL Turbo works best at 512x512
                height=512
            ).images[0]
        
        generation_manager.update_progress(generation_id, 100)
        generation_manager.complete_generation(generation_id, image)
        
    except Exception as e:
        print(f"Generation error for {generation_id}: {e}")
        generation_manager.complete_generation(generation_id, None, str(e))

def background_generation_worker():
    """Background worker for image generation"""
    while True:
        try:
            generation_id = generation_queue.get(timeout=1)
            if generation_id:
                generate_image_with_progress(generation_id)
        except queue.Empty:
            continue
        except Exception as e:
            print(f"Generation worker error: {e}")

# Start background worker
generation_thread = threading.Thread(target=background_generation_worker, daemon=True)
generation_thread.start()

def create_session() -> str:
    """Create a new user session"""
    session_id = str(uuid.uuid4())
    user_sessions[session_id] = {
        'created_at': datetime.now().isoformat(),
        'current_generation': None,
        'submitted_count': 0
    }
    return session_id

def select_group(group: int) -> Tuple[str, str]:
    """Handle group selection"""
    if not (0 <= group <= 10):
        return "Invalid group number. Please select 0-10.", ""
    
    session_id = create_session()
    user_sessions[session_id]['group'] = group
    
    return f"Group {group} selected. Session created.", session_id

def generate_image(prompt: str, group: int, session_id: str, 
                  negative_prompt: str = "", steps: int = 1, 
                  guidance: float = 7.5) -> Tuple[str, str]:
    """Generate an image with progress tracking"""
    
    if not prompt.strip():
        return "Please enter a prompt.", "", None
    
    if session_id not in user_sessions:
        return "Session expired. Please select a group again.", "", None
    
    if sd_pipeline is None:
        return "Model not loaded. Please restart the server.", "", None
    
    # Start generation
    generation_id = generation_manager.start_generation(
        session_id, prompt, group, negative_prompt, steps, guidance
    )
    
    user_sessions[session_id]['current_generation'] = generation_id
    
    return f"Generation started for Group {group}. ID: {generation_id[:8]}...", generation_id, None

def check_generation_status(generation_id: str) -> Tuple[Image.Image, str, int]:
    """Check the status of a generation and return progress"""
    
    if not generation_id:
        return None, "No generation in progress", 0
    
    status = generation_manager.get_generation_status(generation_id)
    
    if status['status'] == 'not_found':
        return None, "Generation not found", 0
    elif status['status'] == 'queued':
        return None, f"Queued... (Position: {list(generation_manager.active_generations.keys()).index(generation_id) + 1})", 5
    elif status['status'] == 'completed':
        return status.get('image'), "Generation completed!", 100
    elif status['status'] == 'failed':
        return None, f"Generation failed: {status.get('error', 'Unknown error')}", 0
    else:
        progress = status.get('progress', 0)
        return None, f"Generating... {progress}%", progress

def submit_image(session_id: str, generation_id: str) -> Tuple[str, str]:
    """Submit the generated image to the server"""
    
    if not session_id or session_id not in user_sessions:
        return "Session expired. Please select a group again.", ""
    
    if not generation_id:
        return "No image to submit. Please generate an image first.", ""
    
    status = generation_manager.get_generation_status(generation_id)
    
    if status['status'] != 'completed':
        return "Image generation not completed yet.", ""
    
    if 'image' not in status:
        return "No image available to submit.", ""
    
    # Create timestamped filename
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    group = user_sessions[session_id]['group']
    filename = f"group_{group}_{timestamp}.png"
    filepath = os.path.join(output_dir, filename)
    
    # Save image
    status['image'].save(filepath)
    
    # Record submission
    submission = {
        'session_id': session_id,
        'generation_id': generation_id,
        'group': group,
        'prompt': status['prompt'],
        'filename': filename,
        'filepath': filepath,
        'submitted_at': datetime.now().isoformat(),
        'generation_time': status.get('end_time', 0) - status.get('start_time', 0)
    }
    
    submitted_images.append(submission)
    user_sessions[session_id]['submitted_count'] += 1
    
    # Save submission log
    with open(os.path.join(output_dir, 'submissions.json'), 'w') as f:
        json.dump(submitted_images, f, indent=2)
    
    return f"Image submitted successfully! Saved as: {filename}", ""

def get_submission_stats() -> str:
    """Get statistics about submissions"""
    if not submitted_images:
        return "No submissions yet."
    
    stats = {}
    for submission in submitted_images:
        group = submission['group']
        if group not in stats:
            stats[group] = 0
        stats[group] += 1
    
    result = "Submission Statistics:\n"
    for group in sorted(stats.keys()):
        result += f"Group {group}: {stats[group]} images\n"
    
    return result

# Load models on startup
load_models()

# Create the Gradio interface
with gr.Blocks(
    title="AI Image Generator - Group Study",
    theme=gr.themes.Soft(),
    css="""
    .gradio-container {
        max-width: 1000px !important;
        margin: 0 auto !important;
    }
    .main-header {
        text-align: center;
        margin-bottom: 2rem;
    }
    .group-section {
        background: #f8f9fa;
        padding: 1rem;
        border-radius: 8px;
        margin-bottom: 1rem;
    }
    """
) as demo:
    
    gr.HTML("""
    <div class="main-header">
        <h1>🎨 AI Image Generator - Group Study</h1>
        <p>Generate and submit images for your assigned group</p>
    </div>
    """)
    
    # Session state
    session_state = gr.State("")
    current_generation_id = gr.State("")
    
    with gr.Row():
        with gr.Column(scale=1):
            # Group selection
            gr.Markdown("### 1. Select Your Group")
            group_selector = gr.Slider(
                minimum=0, maximum=10, value=0, step=1,
                label="Group Number (0-10)"
            )
            group_status = gr.Textbox(
                label="Group Status",
                interactive=False,
                lines=2
            )
            
            # Image generation
            gr.Markdown("### 2. Generate Image")
            prompt_input = gr.Textbox(
                label="Text Prompt",
                placeholder="Describe the image you want to generate...",
                lines=3
            )
            
            negative_prompt_input = gr.Textbox(
                label="Negative Prompt (Optional)",
                placeholder="What to avoid in the image...",
                lines=2
            )
            
            with gr.Row():
                steps_slider = gr.Slider(
                    minimum=1, maximum=4, value=1, step=1,
                    label="Steps (SDXL Turbo: 1-4 steps)"
                )
                guidance_slider = gr.Slider(
                    minimum=1.0, maximum=20.0, value=7.5, step=0.5,
                    label="Guidance Scale"
                )
            
            generate_btn = gr.Button("🚀 Generate Image", variant="primary")
            generation_status = gr.Textbox(
                label="Generation Status",
                interactive=False,
                lines=2
            )
            
            # Manual refresh button
            refresh_btn = gr.Button("🔄 Check Status", variant="secondary")
            
            # Submit section
            gr.Markdown("### 3. Submit Image")
            submit_btn = gr.Button("📤 Submit Image", variant="secondary")
            submit_status = gr.Textbox(
                label="Submission Status",
                interactive=False,
                lines=2
            )
        
        with gr.Column(scale=1):
            # Image display
            gr.Markdown("### Generated Image")
            image_display = gr.Image(
                label="Generated Image",
                type="pil",
                height=400
            )
            
            # Auto-refresh for status checking
            refresh_interval = gr.Number(
                value=2,
                visible=False,
                label="Refresh Interval (seconds)"
            )
    
    # Statistics section
    with gr.Row():
        gr.Markdown("### 📊 Submission Statistics")
        stats_btn = gr.Button("🔄 Refresh Statistics")
        stats_display = gr.Textbox(
            label="Statistics",
            interactive=False,
            lines=5
        )
    
    # Event handlers
    def handle_group_selection(group):
        status, session_id = select_group(group)
        return status, session_id
    
    def handle_generation(prompt, group, session_id, negative_prompt, steps, guidance):
        status, generation_id = generate_image(prompt, group, session_id, negative_prompt, steps, guidance)
        return status, generation_id
    
    def handle_status_check(generation_id):
        image, status, progress = check_generation_status(generation_id)
        return image, status, progress
    
    def handle_submit(session_id, generation_id):
        status, _ = submit_image(session_id, generation_id)
        return status
    
    def handle_stats():
        return get_submission_stats()
    
    # Connect events
    group_selector.change(
        fn=handle_group_selection,
        inputs=[group_selector],
        outputs=[group_status, session_state]
    )
    
    generate_btn.click(
        fn=handle_generation,
        inputs=[prompt_input, group_selector, session_state, negative_prompt_input, steps_slider, guidance_slider],
        outputs=[generation_status, current_generation_id]
    )
    
    # Manual refresh button for status checking
    refresh_btn = gr.Button("🔄 Check Status", variant="secondary")
    
    def manual_refresh_status(generation_id):
        if generation_id:
            image, status, progress = handle_status_check(generation_id)
            return image, status
        return None, "No generation in progress"
    
    refresh_btn.click(
        fn=manual_refresh_status,
        inputs=[current_generation_id],
        outputs=[image_display, generation_status]
    )
    
    submit_btn.click(
        fn=handle_submit,
        inputs=[session_state, current_generation_id],
        outputs=[submit_status]
    )
    
    stats_btn.click(
        fn=handle_stats,
        outputs=[stats_display]
    )

if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",
        server_port=7860,
        share=True,  # Enable public link
        show_error=True
    )
