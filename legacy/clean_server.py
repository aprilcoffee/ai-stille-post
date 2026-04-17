import gradio as gr
import torch
from diffusers import StableDiffusionPipeline, DPMSolverMultistepScheduler
from PIL import Image
import os
import json
import time
from datetime import datetime, timedelta
from typing import Dict, List, Tuple
import threading
import queue
import uuid

# Global variables
sd_pipeline = None
user_sessions: Dict[str, Dict] = {}
generation_queue = queue.Queue()
submitted_images: List[Dict] = []
output_dir = "submitted_images"

# Ensure output directory exists
os.makedirs(output_dir, exist_ok=True)

class SimpleGenerationManager:
    """Simple generation manager"""
    
    def __init__(self):
        self.active_generations: Dict[str, Dict] = {}
        self.generation_results: Dict[str, Dict] = {}
    
    def start_generation(self, session_id: str, prompt: str, group: int) -> str:
        """Start an image generation task"""
        generation_id = str(uuid.uuid4())
        
        self.active_generations[generation_id] = {
            'session_id': session_id,
            'prompt': prompt,
            'group': group,
            'status': 'queued',
            'start_time': time.time()
        }
        
        generation_queue.put(generation_id)
        return generation_id
    
    def get_generation_status(self, generation_id: str) -> Dict:
        """Get the current status of a generation"""
        if generation_id in self.active_generations:
            status = self.active_generations[generation_id]
            print(f"📊 Generation {generation_id} status: {status['status']} (active)")
            return status
        elif generation_id in self.generation_results:
            status = self.generation_results[generation_id]
            print(f"📊 Generation {generation_id} status: {status['status']} (completed)")
            if status['status'] == 'completed' and 'image' in status:
                print(f"   Image present: {type(status['image'])}")
            return status
        else:
            print(f"📊 Generation {generation_id} not found")
            return {'status': 'not_found'}
    
    def get_session_generations(self, session_id: str) -> List[str]:
        """Get all generation IDs for a specific session"""
        session_generations = []
        
        # Check active generations
        for gen_id, gen_info in self.active_generations.items():
            if gen_info['session_id'] == session_id:
                session_generations.append(gen_id)
        
        # Check completed generations
        for gen_id, gen_info in self.generation_results.items():
            if gen_info['session_id'] == session_id:
                session_generations.append(gen_id)
        
        return session_generations
    
    def complete_generation(self, generation_id: str, image: Image.Image, error: str = None):
        """Mark generation as complete"""
        if generation_id in self.active_generations:
            generation_info = self.active_generations[generation_id]
            generation_info['status'] = 'completed' if error is None else 'failed'
            generation_info['end_time'] = time.time()
            
            if error is None:
                generation_info['image'] = image
                print(f"✅ Generation {generation_id} completed with image type: {type(image)}")
            else:
                generation_info['error'] = error
                print(f"❌ Generation {generation_id} failed: {error}")
            
            self.generation_results[generation_id] = generation_info
            del self.active_generations[generation_id]
        else:
            print(f"⚠️ Generation {generation_id} not found in active generations")

# Initialize manager
generation_manager = SimpleGenerationManager()

def cleanup_old_sessions():
    """Clean up sessions older than 1 hour"""
    current_time = datetime.now()
    expired_sessions = []
    
    for session_id, session_data in user_sessions.items():
        created_at = datetime.fromisoformat(session_data['created_at'])
        if current_time - created_at > timedelta(hours=1):
            expired_sessions.append(session_id)
    
    for session_id in expired_sessions:
        del user_sessions[session_id]
        print(f"Cleaned up expired session: {session_id}")

def load_models():
    """Load Stable Diffusion 2.1 model with DPM-Solver++ scheduler"""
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
        
        # Use the DPMSolverMultistepScheduler (DPM-Solver++) scheduler
        sd_pipeline.scheduler = DPMSolverMultistepScheduler.from_config(sd_pipeline.scheduler.config)
        
        if torch.cuda.is_available():
            sd_pipeline = sd_pipeline.to("cuda")
            # Enable xformers if available for memory efficiency
            try:
                sd_pipeline.enable_xformers_memory_efficient_attention()
                print("✓ Enabled xformers memory efficient attention")
            except:
                print("ℹ️ xformers not available, using standard attention")
            print("✓ Stable Diffusion 2.1 with DPM-Solver++ loaded on GPU")
        else:
            print("✓ Stable Diffusion 2.1 with DPM-Solver++ loaded on CPU")
        
    except Exception as e:
        print(f"✗ Failed to load Stable Diffusion 2.1 model: {e}")
        sd_pipeline = None

def generate_image_worker(generation_id: str):
    """Generate image in background"""
    try:
        generation_info = generation_manager.active_generations[generation_id]
        
        if sd_pipeline is None:
            raise Exception("Model not loaded")
        
        with torch.no_grad():
            print(f"🔄 Generating with SD 2.1 + DPM-Solver++: {generation_info['prompt'][:50]}...")
            image = sd_pipeline(
                prompt=generation_info['prompt'],
                num_inference_steps=20,  # DPM-Solver++ works well with 20 steps
                guidance_scale=7.5,      # Standard guidance for good quality
                width=768,               # SD 2.1 default resolution
                height=768
            ).images[0]
        
        generation_manager.complete_generation(generation_id, image)
        
    except Exception as e:
        error_msg = str(e)
        print(f"❌ Generation error: {error_msg}")
        
        # Clear GPU cache if there's a memory error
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

def create_session() -> str:
    """Create a new user session"""
    # Clean up old sessions first
    cleanup_old_sessions()
    
    session_id = str(uuid.uuid4())
    session_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]  # Include milliseconds
    
    user_sessions[session_id] = {
        'created_at': datetime.now().isoformat(),
        'session_timestamp': session_timestamp,
        'current_generation': None,
        'group': None,
        'round': None
    }
    print(f"Created new session: {session_id} with timestamp: {session_timestamp}")
    return session_id

def select_group_and_round(group: int, round_num: int) -> Tuple[str, str]:
    """Handle group and round selection"""
    if not (0 <= group <= 10):
        return "Invalid group number. Please select 0-10.", ""
    
    if not (0 <= round_num <= 10):
        return "Invalid round number. Please select 0-10.", ""
    
    session_id = create_session()
    user_sessions[session_id]['group'] = group
    user_sessions[session_id]['round'] = round_num
    
    return f"Group {group}, Round {round_num} selected.", session_id

def generate_image(prompt: str, group: int, session_id: str) -> Tuple[str, str]:
    """Generate an image"""
    
    if not prompt.strip():
        return "Please enter a prompt.", ""
    
    if session_id not in user_sessions:
        return "Session expired. Please select a group again.", ""
    
    if sd_pipeline is None:
        return "Model not loaded. Please restart the server.", ""
    
    # Start generation
    generation_id = generation_manager.start_generation(session_id, prompt, group)
    user_sessions[session_id]['current_generation'] = generation_id
    
    return f"Generating image for Group {group}...", generation_id

def check_status(generation_id: str) -> Tuple[Image.Image, str]:
    """Check generation status"""
    
    if not generation_id:
        return None, "No generation in progress"
    
    status = generation_manager.get_generation_status(generation_id)
    
    if status['status'] == 'not_found':
        return None, "Generation not found"
    elif status['status'] == 'queued':
        return None, "Queued..."
    elif status['status'] == 'completed':
        return status.get('image'), "✅ Generation completed! Click Submit when ready."
    elif status['status'] == 'failed':
        return None, f"❌ Generation failed: {status.get('error', 'Unknown error')}"
    else:
        return None, "🔄 Generating..."

def get_session_history(session_id: str) -> List[Dict]:
    """Get generation history for a specific session"""
    if session_id not in user_sessions:
        return []
    
    session_generations = generation_manager.get_session_generations(session_id)
    history = []
    
    for gen_id in session_generations:
        status = generation_manager.get_generation_status(gen_id)
        if status['status'] == 'completed' and 'image' in status:
            history.append({
                'generation_id': gen_id,
                'prompt': status['prompt'],
                'image': status['image'],
                'group': status['group'],
                'completed_at': status.get('end_time', 0)
            })
    
    # Sort by completion time (newest first)
    history.sort(key=lambda x: x['completed_at'], reverse=True)
    return history

def submit_image(session_id: str, generation_id: str) -> str:
    """Submit the generated image"""
    
    if not session_id or session_id not in user_sessions:
        return "Session expired. Please select a group again."
    
    if not generation_id:
        return "No image to submit. Please generate an image first."
    
    status = generation_manager.get_generation_status(generation_id)
    
    if status['status'] != 'completed':
        return "Image generation not completed yet."
    
    if 'image' not in status:
        return "No image available to submit."
    
    # Check if session has required data
    session_data = user_sessions[session_id]
    if session_data.get('group') is None:
        return "Please select a group first."
    if session_data.get('round') is None:
        return "Please select a round first."
    if session_data.get('session_timestamp') is None:
        return "Session data incomplete. Please select group and round again."
    
    # Create folder structure: root/submitted_images/(sessiontimecode)/(Round)/
    session_timestamp = session_data['session_timestamp']
    round_num = session_data['round']
    group = session_data['group']
    
    try:
        # Create session folder
        session_folder = os.path.join(output_dir, session_timestamp)
        os.makedirs(session_folder, exist_ok=True)
        print(f"Created session folder: {session_folder}")
        
        # Create round folder
        round_folder = os.path.join(session_folder, str(round_num))
        os.makedirs(round_folder, exist_ok=True)
        print(f"Created round folder: {round_folder}")
        
        # Create timestamped filename
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]  # Include milliseconds (3 digits)
        filename = f"group_{group}_{timestamp}.png"
        filepath = os.path.join(round_folder, filename)
        print(f"Saving image to: {filepath}")
        
        # Save image
        status['image'].save(filepath)
        print(f"Image saved successfully: {filepath}")
        
    except Exception as e:
        print(f"Error saving image: {e}")
        return f"❌ Error saving image: {str(e)}"
    
    # Record submission
    submission = {
        'session_id': session_id,
        'generation_id': generation_id,
        'group': group,
        'round': round_num,
        'session_timestamp': session_timestamp,
        'prompt': status['prompt'],
        'filename': filename,
        'filepath': filepath,
        'submitted_at': datetime.now().isoformat()
    }
    
    submitted_images.append(submission)
    
    # Save submission log
    with open(os.path.join(output_dir, 'submissions.json'), 'w') as f:
        json.dump(submitted_images, f, indent=2)
    
    return f"Image submitted! Saved as: {filename}"

# Load models
load_models()

# Create clean interface
with gr.Blocks(
    title="AI Image Generator",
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
        <h1>🎨 AI Image Generator</h1>
        <p>Generate and submit images for your group</p>
        <p style="margin-top: 1rem;">
            <a href="https://pad.riseup.net/p/stille-post" target="_blank" style="
                color: #667eea; 
                text-decoration: none; 
                padding: 8px 16px; 
                border: 2px solid #667eea; 
                border-radius: 20px; 
                background: rgba(102, 126, 234, 0.1);
                font-weight: bold;
                transition: all 0.3s ease;
            " onmouseover="this.style.background='rgba(102, 126, 234, 0.2)'" 
               onmouseout="this.style.background='rgba(102, 126, 234, 0.1)'">
                📝 Collaborative Pad - Stille Post
            </a>
        </p>
    </div>
    """)
    
    # Session state
    session_state = gr.State("")
    current_generation_id = gr.State("")
    submission_flag = gr.State(False) # New state for submission flag
    
    with gr.Row():
        with gr.Column(scale=1):
            # Group and Round selection
            gr.Markdown("### 1. Select Group & Round")
            group_selector = gr.Slider(
                minimum=0, maximum=10, value=0, step=1,
                label="Group (0-10)"
            )
            
            round_selector = gr.Slider(
                minimum=0, maximum=10, value=0, step=1,
                label="Round (0-10)"
            )
            
            # Image generation
            gr.Markdown("### 2. Generate Image")
            prompt_input = gr.Textbox(
                label="Describe your image",
                placeholder="A beautiful sunset over mountains...",
                lines=2
            )
            
            generate_btn = gr.Button("🚀 Generate", variant="primary", size="lg")
            
            # Submit button will be moved below the image
        
        with gr.Column(scale=1):
            # Image display (larger)
            gr.Markdown("### Generated Image")
            image_display = gr.Image(
                label="Image",
                type="pil",
                height=500
            )
            
            # Status display (below image)
            status_display = gr.Textbox(
                label="Status",
                interactive=False,
                value="Ready to generate"
            )
            
            # Submit button below status
            gr.Markdown("### Submit Image")
            submit_btn = gr.Button("📤 Submit", variant="secondary", size="lg")
    
    # Event handlers
    def handle_group_and_round(group, round_num):
        message, session_id = select_group_and_round(group, round_num)
        return session_id, False  # Reset submission flag
    
    def handle_generate(prompt, group, session_id):
        if not prompt.strip():
            return session_id, None, "Please enter a prompt.", False
        if session_id not in user_sessions:
            return session_id, None, "Session expired. Please select a group again.", False
        if sd_pipeline is None:
            return session_id, None, "Model not loaded. Please restart the server.", False
        
        generation_id = generation_manager.start_generation(session_id, prompt, group)
        user_sessions[session_id]['current_generation'] = generation_id
        return session_id, generation_id, f"🚀 Started generating image for Group {group}...", False
    
    def handle_submit(session_id, generation_id):
        if not session_id or session_id not in user_sessions:
            return session_id, "Session expired. Please select a group again.", True
        if not generation_id:
            return session_id, "No image to submit. Please generate an image first.", True
            
        # Check if session has required data
        session_data = user_sessions[session_id]
        if session_data.get('group') is None:
            return session_id, "Please select a group first.", True
        if session_data.get('round') is None:
            return session_id, "Please select a round first.", True
        if session_data.get('session_timestamp') is None:
            return session_id, "Session data incomplete. Please select group and round again.", True
            
        status = generation_manager.get_generation_status(generation_id)
        if status['status'] != 'completed' or 'image' not in status:
            return session_id, "Image generation not completed yet.", True
            
        # Create folder structure: root/submitted_images/(sessiontimecode)/(Round)/
        session_timestamp = session_data['session_timestamp']
        round_num = session_data['round']
        group = session_data['group']
        
        try:
            # Create session folder
            session_folder = os.path.join(output_dir, session_timestamp)
            os.makedirs(session_folder, exist_ok=True)
            print(f"Created session folder: {session_folder}")
            
            # Create round folder
            round_folder = os.path.join(session_folder, str(round_num))
            os.makedirs(round_folder, exist_ok=True)
            print(f"Created round folder: {round_folder}")
            
            # Create timestamped filename
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]  # Include milliseconds (3 digits)
            filename = f"group_{group}_{timestamp}.png"
            filepath = os.path.join(round_folder, filename)
            print(f"Saving image to: {filepath}")
            
            status['image'].save(filepath)
            print(f"Image saved successfully: {filepath}")
            
        except Exception as e:
            print(f"Error saving image: {e}")
            return session_id, f"❌ Error saving image: {str(e)}", True
        
        # Record submission
        submission = {
            'session_id': session_id,
            'generation_id': generation_id,
            'group': group,
            'round': round_num,
            'session_timestamp': session_timestamp,
            'prompt': status['prompt'],
            'filename': filename,
            'filepath': filepath,
            'submitted_at': datetime.now().isoformat()
        }
        submitted_images.append(submission)
        
        # Save submission log
        with open(os.path.join(output_dir, 'submissions.json'), 'w') as f:
            json.dump(submitted_images, f, indent=2)
            
        return session_id, f"✅ Image submitted! Saved as: {filename}", True
    
    def poll_generation_status(generation_id, submission_flag):
        """Poll generation status until complete"""
        if not generation_id:
            return None, "No generation in progress"
        
        status = generation_manager.get_generation_status(generation_id)
        print(f"Polling generation {generation_id}: status = {status['status']}")
        
        if status['status'] == 'not_found':
            return None, "Generation not found"
        elif status['status'] == 'queued':
            return None, "Queued..."
        elif status['status'] == 'completed':
            # Keep showing the image even after submission
            image = status.get('image')
            print(f"Generation completed, image type: {type(image)}")
            
            # Ensure image is in the right format for Gradio
            if image is not None:
                if hasattr(image, 'mode') and image.mode != 'RGB':
                    image = image.convert('RGB')
                print(f"Image converted, size: {image.size if hasattr(image, 'size') else 'unknown'}")
                
                # Force image to be displayed by ensuring it's a PIL Image
                if not hasattr(image, 'save'):
                    print("❌ Image is not a PIL Image object!")
                    return None, "❌ Image format error"
            else:
                print("❌ No image found in completed generation!")
                return None, "❌ No image available"
            
            if submission_flag:
                return image, "✅ Image submitted! You can generate a new image."
            else:
                return image, "✅ Generation completed! Click Submit when ready."
        elif status['status'] == 'failed':
            return None, f"❌ Generation failed: {status.get('error', 'Unknown error')}"
        else:
            return None, "🔄 Generating..."
    
    # Connect events
    group_selector.change(
        fn=handle_group_and_round,
        inputs=[group_selector, round_selector],
        outputs=[session_state, submission_flag]
    )
    
    round_selector.change(
        fn=handle_group_and_round,
        inputs=[group_selector, round_selector],
        outputs=[session_state, submission_flag]
    )
    
    generate_btn.click(
        fn=handle_generate,
        inputs=[prompt_input, group_selector, session_state],
        outputs=[session_state, current_generation_id, status_display, submission_flag]
    )
    
    # Auto-poll for generation status using Timer
    timer = gr.Timer(2.0)  # Check every 2 seconds
    timer.tick(
        fn=poll_generation_status,
        inputs=[current_generation_id, submission_flag],
        outputs=[image_display, status_display]
    )
    
    submit_btn.click(
        fn=handle_submit,
        inputs=[session_state, current_generation_id],
        outputs=[session_state, status_display, submission_flag]
    )

if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",
        server_port=7860,
        share=True,
        show_error=True
    )
