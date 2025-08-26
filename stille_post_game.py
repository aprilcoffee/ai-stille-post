import gradio as gr
import torch
from diffusers import StableDiffusionPipeline
from PIL import Image
import os
import json
import time
import random
import shutil
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
import threading
import queue
import uuid
from pathlib import Path

# Global variables
sd_pipeline = None
user_sessions: Dict[str, Dict] = {}
generation_queue = queue.Queue()
submitted_images: List[Dict] = []
output_dir = "submitted_images"
game_state = {
    'current_stage': 'waiting',  # 'waiting', 'initial', 'generating', 'showing'
    'stage_start_time': None,
    'required_submissions': 0,
    'current_submissions': 0,
    'shuffled_images': [],
    'initial_images': [],
    'current_image_index': 0
}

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
            return self.active_generations[generation_id]
        elif generation_id in self.generation_results:
            return self.generation_results[generation_id]
        else:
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
            
            self.generation_results[generation_id] = generation_info
            del self.active_generations[generation_id]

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
    """Load Stable Diffusion model"""
    global sd_pipeline
    
    print("Loading Stable Diffusion model...")
    
    if torch.cuda.is_available():
        gpu_name = torch.cuda.get_device_name(0)
        gpu_memory = torch.cuda.get_device_properties(0).total_memory / 1024**3
        print(f"✅ GPU: {gpu_name} ({gpu_memory:.1f}GB)")
    
    try:
        model_id = "runwayml/stable-diffusion-v1-5"
        sd_pipeline = StableDiffusionPipeline.from_pretrained(
            model_id, 
            torch_dtype=torch.float16,
            safety_checker=None,
            requires_safety_checker=False
        )
        
        if torch.cuda.is_available():
            sd_pipeline = sd_pipeline.to("cuda")
            print("✓ Model loaded on GPU")
        else:
            print("✓ Model loaded on CPU")
        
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
            image = sd_pipeline(
                prompt=generation_info['prompt'],
                num_inference_steps=20,
                guidance_scale=7.5,
                width=512,
                height=512
            ).images[0]
        
        generation_manager.complete_generation(generation_id, image)
        
    except Exception as e:
        print(f"Generation error: {e}")
        generation_manager.complete_generation(generation_id, None, str(e))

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
    user_sessions[session_id] = {
        'created_at': datetime.now().isoformat(),
        'current_generation': None,
        'group': None,
        'has_submitted': False
    }
    print(f"Created new session: {session_id}")
    return session_id

def select_group(group: int) -> Tuple[str, str]:
    """Handle group selection"""
    if not (0 <= group <= 10):
        return "Invalid group number. Please select 0-10.", ""
    
    session_id = create_session()
    user_sessions[session_id]['group'] = group
    
    return f"Group {group} selected.", session_id

def resize_image_to_canvas(image: Image.Image, target_size: int = 280) -> Image.Image:
    """Resize image to fit canvas while maintaining aspect ratio"""
    if image is None:
        return None
    
    # Create a white canvas of target size
    canvas = Image.new('RGB', (target_size, target_size), 'white')
    
    # Calculate resize ratio to fit within canvas
    img_width, img_height = image.size
    ratio = min(target_size / img_width, target_size / img_height)
    
    # Resize image maintaining aspect ratio
    new_width = int(img_width * ratio)
    new_height = int(img_height * ratio)
    resized_image = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
    
    # Center the image on the canvas
    x_offset = (target_size - new_width) // 2
    y_offset = (target_size - new_height) // 2
    canvas.paste(resized_image, (x_offset, y_offset))
    
    return canvas

def get_initial_images() -> List[str]:
    """Get list of initial images from the initual_image folder"""
    initial_dir = Path("initual_image")
    if not initial_dir.exists():
        return []
    
    image_extensions = {'.jpg', '.jpeg', '.png', '.bmp', '.gif'}
    images = []
    
    for file_path in initial_dir.iterdir():
        if file_path.suffix.lower() in image_extensions:
            images.append(str(file_path))
    
    return images

def shuffle_initial_images(user_count: int) -> List[str]:
    """Shuffle initial images and return enough for all users"""
    initial_images = get_initial_images()
    if not initial_images:
        return []
    
    # Repeat images if we don't have enough
    while len(initial_images) < user_count:
        initial_images.extend(initial_images)
    
    # Shuffle and return the required number
    shuffled = initial_images.copy()
    random.shuffle(shuffled)
    return shuffled[:user_count]

def advance_game_stage() -> str:
    """Advance the game to the next stage"""
    global game_state
    
    if game_state['current_stage'] == 'waiting':
        # Start initial image stage (first round)
        game_state['current_stage'] = 'initial'
        game_state['stage_start_time'] = datetime.now().isoformat()
        game_state['current_submissions'] = 0
        game_state['required_submissions'] = len([s for s in user_sessions.values() if s['group'] is not None])
        
        # Reset submission flags
        for session in user_sessions.values():
            session['has_submitted'] = False
        
        # Load and shuffle initial images
        initial_images = get_initial_images()
        if initial_images:
            game_state['initial_images'] = shuffle_initial_images(game_state['required_submissions'])
            return f"🎮 First round started! {game_state['required_submissions']} users will receive initial images."
        else:
            # Fallback to generation stage if no initial images
            game_state['current_stage'] = 'generating'
            return f"🎮 Game started! {game_state['required_submissions']} users can now generate images."
    
    elif game_state['current_stage'] == 'initial':
        # Check if all users have submitted
        submitted_count = len([s for s in user_sessions.values() if s.get('has_submitted', False)])
        
        if submitted_count >= game_state['required_submissions']:
            # Move to showing stage
            game_state['current_stage'] = 'showing'
            game_state['stage_start_time'] = datetime.now().isoformat()
            game_state['current_image_index'] = 0
            
            # Shuffle submitted images for distribution
            game_state['shuffled_images'] = submitted_images.copy()
            random.shuffle(game_state['shuffled_images'])
            
            return f"🎭 All images submitted! Showing shuffled images to users."
        else:
            return f"⏳ Waiting for more submissions. {submitted_count}/{game_state['required_submissions']} submitted."
    
    elif game_state['current_stage'] == 'generating':
        # Check if all users have submitted
        submitted_count = len([s for s in user_sessions.values() if s.get('has_submitted', False)])
        
        if submitted_count >= game_state['required_submissions']:
            # Move to showing stage
            game_state['current_stage'] = 'showing'
            game_state['stage_start_time'] = datetime.now().isoformat()
            game_state['current_image_index'] = 0
            
            # Shuffle submitted images for distribution
            game_state['shuffled_images'] = submitted_images.copy()
            random.shuffle(game_state['shuffled_images'])
            
            return f"🎭 All images submitted! Showing shuffled images to users."
        else:
            return f"⏳ Waiting for more submissions. {submitted_count}/{game_state['required_submissions']} submitted."
    
    elif game_state['current_stage'] == 'showing':
        # Reset to waiting stage
        game_state['current_stage'] = 'waiting'
        game_state['stage_start_time'] = datetime.now().isoformat()
        game_state['shuffled_images'] = []
        game_state['initial_images'] = []
        game_state['current_image_index'] = 0
        submitted_images.clear()
        
        return "🔄 Game reset! Ready for new round."
    
    return "Unknown stage"

def get_current_stage_info() -> str:
    """Get current stage information for display"""
    stage = game_state['current_stage']
    
    if stage == 'waiting':
        return "⏸️ Waiting for game to start..."
    elif stage == 'initial':
        submitted = len([s for s in user_sessions.values() if s.get('has_submitted', False)])
        required = game_state['required_submissions']
        return f"🎨 Initial image phase: {submitted}/{required} images submitted"
    elif stage == 'generating':
        submitted = len([s for s in user_sessions.values() if s.get('has_submitted', False)])
        required = game_state['required_submissions']
        return f"🎨 Generation phase: {submitted}/{required} images submitted"
    elif stage == 'showing':
        return f"🎭 Showing phase: Displaying shuffled images"
    
    return "Unknown stage"

def get_client_status(session_id: str) -> Tuple[str, Optional[Image.Image], Optional[Image.Image]]:
    """Get current status for a client - returns (status, prompt_image, generated_image)"""
    if session_id not in user_sessions:
        return "Session expired", None, None
    
    stage = game_state['current_stage']
    session = user_sessions[session_id]
    
    if stage == 'waiting':
        return "⏸️ Waiting for the game to start...", None, None
    
    elif stage == 'initial':
        if session.get('has_submitted', False):
            return "✅ Initial image submitted! Waiting for other players...", None, None
        else:
            # Show initial image to this user
            if game_state.get('initial_images'):
                user_index = list(user_sessions.keys()).index(session_id) % len(game_state['initial_images'])
                if user_index < len(game_state['initial_images']):
                    image_path = game_state['initial_images'][user_index]
                    if os.path.exists(image_path):
                        image = Image.open(image_path)
                        return "🎨 Here's your initial image! Submit it to continue.", image, None
            
            return "🎨 Loading your initial image...", None, None
    
    elif stage == 'generating':
        if session.get('has_submitted', False):
            return "✅ Image submitted! Waiting for other players...", None, None
        else:
            return "🎨 Generate and submit your image!", None, None
    
    elif stage == 'showing':
        # Show shuffled image to this user
        if game_state['shuffled_images']:
            # Get image for this user's position
            user_index = list(user_sessions.keys()).index(session_id) % len(game_state['shuffled_images'])
            if user_index < len(game_state['shuffled_images']):
                image_data = game_state['shuffled_images'][user_index]
                if 'filepath' in image_data and os.path.exists(image_data['filepath']):
                    image = Image.open(image_data['filepath'])
                    return f"🎭 Here's your shuffled image! (Group {image_data.get('group', 'Unknown')})", image, None
        
        return "🎭 Showing shuffled images...", None, None
    
    return "Unknown stage", None, None

def generate_image(prompt: str, group: int, session_id: str) -> Tuple[str, str]:
    """Generate an image"""
    
    if game_state['current_stage'] != 'generating':
        return "Game is not in generation phase.", ""
    
    if not prompt.strip():
        return "Please enter a prompt.", ""
    
    if session_id not in user_sessions:
        return "Session expired. Please select a group again.", ""
    
    if user_sessions[session_id].get('has_submitted', False):
        return "You have already submitted an image for this round.", ""
    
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
        image = status.get('image')
        if image:
            resized_image = resize_image_to_canvas(image)
            return resized_image, "✅ Generation completed! Click Submit when ready."
        return None, "✅ Generation completed! Click Submit when ready."
    elif status['status'] == 'failed':
        return None, f"❌ Generation failed: {status.get('error', 'Unknown error')}"
    else:
        return None, "🔄 Generating..."

def submit_image(session_id: str, generation_id: str = None) -> str:
    """Submit the generated image or initial image"""
    
    if game_state['current_stage'] not in ['generating', 'initial']:
        return "Game is not in submission phase."
    
    if not session_id or session_id not in user_sessions:
        return "Session expired. Please select a group again."
    
    if user_sessions[session_id].get('has_submitted', False):
        return "You have already submitted an image for this round."
    
    group = user_sessions[session_id]['group']
    
    if game_state['current_stage'] == 'initial':
        # Submit initial image
        if game_state.get('initial_images'):
            user_index = list(user_sessions.keys()).index(session_id) % len(game_state['initial_images'])
            if user_index < len(game_state['initial_images']):
                image_path = game_state['initial_images'][user_index]
                if os.path.exists(image_path):
                    # Copy initial image to submissions
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    filename = f"group_{group}_{timestamp}_initial.png"
                    filepath = os.path.join(output_dir, filename)
                    
                    # Copy the image
                    shutil.copy2(image_path, filepath)
                    
                    # Record submission
                    submission = {
                        'session_id': session_id,
                        'generation_id': 'initial',
                        'group': group,
                        'prompt': 'Initial image',
                        'filename': filename,
                        'filepath': filepath,
                        'submitted_at': datetime.now().isoformat(),
                        'is_initial': True
                    }
                    
                    submitted_images.append(submission)
                    user_sessions[session_id]['has_submitted'] = True
                    
                    # Save submission log
                    with open(os.path.join(output_dir, 'submissions.json'), 'w') as f:
                        json.dump(submitted_images, f, indent=2)
                    
                    return f"✅ Initial image submitted! Waiting for other players..."
        
        return "No initial image available to submit."
    
    elif game_state['current_stage'] == 'generating':
        # Submit generated image
        if not generation_id:
            return "No image to submit. Please generate an image first."
        
        status = generation_manager.get_generation_status(generation_id)
        
        if status['status'] != 'completed':
            return "Image generation not completed yet."
        
        if 'image' not in status:
            return "No image available to submit."
        
        # Create timestamped filename
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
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
            'submitted_at': datetime.now().isoformat()
        }
        
        submitted_images.append(submission)
        user_sessions[session_id]['has_submitted'] = True
        
        # Save submission log
        with open(os.path.join(output_dir, 'submissions.json'), 'w') as f:
            json.dump(submitted_images, f, indent=2)
        
        return f"✅ Image submitted! Waiting for other players..."
    
    return "Invalid game stage."

# Load models
load_models()

# Create game interface
with gr.Blocks(
    title="Stille Post Game",
    theme=gr.themes.Soft(),
    css="""
    /* Minimal Designer Style */
    .gradio-container {
        max-width: 900px !important;
        margin: 0 auto !important;
        padding: 20px !important;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
        background: #fafafa !important;
        color: #2c3e50 !important;
    }
    
    /* Clean Typography */
    h1, h2, h3, h4, h5, h6 {
        font-weight: 500 !important;
        letter-spacing: -0.02em !important;
        color: #1a202c !important;
    }
    
    /* Minimal Panels */
    .designer-panel {
        background: white !important;
        border-radius: 16px !important;
        padding: 32px !important;
        box-shadow: 0 1px 3px rgba(0,0,0,0.1) !important;
        border: 1px solid #e2e8f0 !important;
        margin-bottom: 24px !important;
    }
    
    .server-panel {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%) !important;
        color: white !important;
        border-radius: 16px !important;
        padding: 24px !important;
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.3) !important;
        margin-bottom: 24px !important;
    }
    
    /* Elegant Image Containers */
    .image-container {
        min-height: 280px !important;
        min-width: 280px !important;
        max-width: 280px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        background: #f8fafc !important;
        border: 2px solid #e2e8f0 !important;
        border-radius: 12px !important;
        margin: 0 auto !important;
        transition: all 0.2s ease !important;
    }
    
    .image-container:hover {
        border-color: #cbd5e0 !important;
        box-shadow: 0 2px 8px rgba(0,0,0,0.05) !important;
    }
    
    .image-container img {
        max-width: 100% !important;
        max-height: 100% !important;
        object-fit: contain !important;
        border-radius: 8px !important;
    }
    
    /* Clean Buttons */
    .designer-button {
        background: #667eea !important;
        color: white !important;
        border: none !important;
        border-radius: 8px !important;
        padding: 12px 24px !important;
        font-weight: 500 !important;
        font-size: 14px !important;
        transition: all 0.2s ease !important;
        box-shadow: 0 1px 3px rgba(0,0,0,0.1) !important;
    }
    
    .designer-button:hover {
        background: #5a67d8 !important;
        transform: translateY(-1px) !important;
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.3) !important;
    }
    
    .secondary-button {
        background: #f7fafc !important;
        color: #4a5568 !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        padding: 12px 24px !important;
        font-weight: 500 !important;
        font-size: 14px !important;
        transition: all 0.2s ease !important;
    }
    
    .secondary-button:hover {
        background: #edf2f7 !important;
        border-color: #cbd5e0 !important;
    }
    
    /* Minimal Form Elements */
    .designer-input {
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        padding: 12px 16px !important;
        font-size: 14px !important;
        transition: all 0.2s ease !important;
        background: white !important;
    }
    
    .designer-input:focus {
        border-color: #667eea !important;
        box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1) !important;
        outline: none !important;
    }
    
    /* Layout */
    .dual-image-row {
        display: flex !important;
        flex-direction: row !important;
        gap: 24px !important;
        justify-content: center !important;
        align-items: flex-start !important;
    }
    
    .content-grid {
        display: grid !important;
        grid-template-columns: 1fr 1fr !important;
        gap: 24px !important;
        align-items: start !important;
    }
    
    /* Server Toggle */
    .server-toggle {
        position: fixed !important;
        bottom: 24px !important;
        right: 24px !important;
        z-index: 1000 !important;
        opacity: 0.6 !important;
        transition: all 0.3s ease !important;
        border-radius: 50% !important;
        width: 48px !important;
        height: 48px !important;
        min-width: 48px !important;
        min-height: 48px !important;
        background: #667eea !important;
        color: white !important;
        border: none !important;
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.3) !important;
    }
    
    .server-toggle:hover {
        opacity: 1 !important;
        transform: scale(1.05) !important;
    }
    
    /* Mobile Responsive */
    @media (max-width: 768px) {
        .gradio-container {
            padding: 16px !important;
        }
        
        .designer-panel {
            padding: 24px !important;
            margin-bottom: 16px !important;
        }
        
        .content-grid {
            grid-template-columns: 1fr !important;
            gap: 24px !important;
        }
        
        .dual-image-row {
            flex-direction: column !important;
            gap: 24px !important;
        }
        
        .image-container {
            min-height: 240px !important;
            min-width: 240px !important;
            max-width: 240px !important;
        }
        
        .server-toggle {
            width: 56px !important;
            height: 56px !important;
            min-width: 56px !important;
            min-height: 56px !important;
            bottom: 20px !important;
            right: 20px !important;
        }
    }
    
    @media (max-width: 480px) {
        .image-container {
            min-height: 200px !important;
            min-width: 200px !important;
            max-width: 200px !important;
        }
        
        .designer-panel {
            padding: 20px !important;
        }
    }
    
    /* Status Display */
    .status-display {
        background: #f8fafc !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        padding: 16px !important;
        font-size: 14px !important;
        color: #4a5568 !important;
    }
    
    /* Section Headers */
    .section-header {
        font-size: 18px !important;
        font-weight: 600 !important;
        color: #1a202c !important;
        margin-bottom: 16px !important;
        letter-spacing: -0.01em !important;
    }
    
    .subsection-header {
        font-size: 14px !important;
        font-weight: 500 !important;
        color: #4a5568 !important;
        margin-bottom: 12px !important;
        text-transform: uppercase !important;
        letter-spacing: 0.05em !important;
    }
    """
) as demo:
    
    gr.HTML("""
    <div style="text-align: center; margin-bottom: 3rem; padding: 2rem 0;">
        <h1 style="font-size: 2.5rem; font-weight: 300; color: #1a202c; margin-bottom: 0.5rem; letter-spacing: -0.02em;">Stille Post</h1>
        <p style="font-size: 1.1rem; color: #718096; font-weight: 400; margin: 0;">Create. Share. Discover.</p>
    </div>
    """)
    
    # Hidden server control panel (initially hidden)
    server_interface = gr.Group(visible=False)
    with server_interface:
        with gr.Row(elem_classes="content-grid"):
            with gr.Column(scale=1):
                gr.HTML('<div class="server-panel">')
                gr.Markdown("### Game Control", elem_classes="section-header")
                
                stage_info = gr.Textbox(
                    label="Current Stage",
                    value="⏸️ Waiting for game to start...",
                    interactive=False,
                    container=False,
                    elem_classes="status-display"
                )
                
                advance_btn = gr.Button("Advance Stage", variant="primary", size="lg", elem_classes="designer-button")
                
                gr.Markdown("### Statistics", elem_classes="section-header")
                stats_display = gr.Textbox(
                    label="Game Statistics",
                    value="No active sessions",
                    interactive=False,
                    lines=3,
                    container=False,
                    elem_classes="status-display"
                )
                gr.HTML('</div>')
            
            with gr.Column(scale=1):
                gr.HTML('<div class="server-panel">')
                gr.Markdown("### Quick Actions", elem_classes="section-header")
                
                reset_btn = gr.Button("Reset Game", variant="secondary", size="lg", elem_classes="secondary-button")
                
                gr.Markdown("### Active Players", elem_classes="section-header")
                players_display = gr.Textbox(
                    label="Connected Players",
                    value="No players connected",
                    interactive=False,
                    lines=5,
                    container=False,
                    elem_classes="status-display"
                )
                gr.HTML('</div>')
    
    # Player interface - Clean designer layout
    with gr.Row(elem_classes="content-grid"):
        with gr.Column(scale=1):
            gr.HTML('<div class="designer-panel">')
            gr.Markdown("### Create", elem_classes="section-header")
            
            # Session state
            session_state = gr.State("")
            current_generation_id = gr.State("")
            server_visible = gr.State(False)
            
            # Group selection
            gr.Markdown("Group", elem_classes="subsection-header")
            group_selector = gr.Slider(
                minimum=0, maximum=10, value=0, step=1,
                label="Select your group number",
                elem_classes="designer-input"
            )
            
            # Image generation
            gr.Markdown("Prompt", elem_classes="subsection-header")
            prompt_input = gr.Textbox(
                label="Describe your image",
                placeholder="A serene landscape with mountains and a lake...",
                lines=3,
                elem_classes="designer-input"
            )
            
            generate_btn = gr.Button("Generate Image", variant="primary", elem_classes="designer-button")
            gr.HTML('</div>')
        
        with gr.Column(scale=1):
            gr.HTML('<div class="designer-panel">')
            gr.Markdown("### Status", elem_classes="section-header")
            
            # Status display
            client_status = gr.Textbox(
                label="Current Status",
                interactive=False,
                value="Select a group to begin",
                container=False,
                elem_classes="status-display"
            )
            
            # Image display section
            gr.Markdown("### Images", elem_classes="section-header")
            with gr.Row(equal_height=True, elem_classes="dual-image-row"):
                with gr.Column(scale=1):
                    gr.Markdown("Prompt", elem_classes="subsection-header")
                    prompt_image_display = gr.Image(
                        label="Prompt/Initial Image",
                        type="pil",
                        height=280,
                        width=280,
                        container=False,
                        show_label=False,
                        elem_classes="image-container"
                    )
                
                with gr.Column(scale=1):
                    gr.Markdown("Generated", elem_classes="subsection-header")
                    generated_image_display = gr.Image(
                        label="Generated Image",
                        type="pil",
                        height=280,
                        width=280,
                        container=False,
                        show_label=False,
                        elem_classes="image-container"
                    )
            
            # Submit button
            submit_btn = gr.Button("Submit Image", variant="secondary", elem_classes="secondary-button")
            gr.HTML('</div>')
    
    # Server toggle button (minimal, at bottom)
    server_toggle_btn = gr.Button("⚙", variant="secondary", size="sm", elem_classes="server-toggle")
    
    # Add CSS for the server toggle button and keyboard shortcut
    gr.HTML("""
    <style>
    /* Fallback styles in case external CSS fails to load */
    * {
        box-sizing: border-box;
    }
    
    body {
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        margin: 0;
        padding: 0;
        background: #fafafa;
        color: #2c3e50;
    }
    
    .server-toggle {
        position: fixed !important;
        bottom: 24px !important;
        right: 24px !important;
        z-index: 1000 !important;
        opacity: 0.6 !important;
        transition: all 0.3s ease !important;
        border-radius: 50% !important;
        width: 48px !important;
        height: 48px !important;
        min-width: 48px !important;
        min-height: 48px !important;
        background: #667eea !important;
        color: white !important;
        border: none !important;
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.3) !important;
        cursor: pointer !important;
    }
    
    .server-toggle:hover {
        opacity: 1 !important;
        transform: scale(1.05) !important;
    }
    
    /* Mobile-friendly server toggle */
    @media (max-width: 768px) {
        .server-toggle {
            width: 56px !important;
            height: 56px !important;
            min-width: 56px !important;
            min-height: 56px !important;
            bottom: 20px !important;
            right: 20px !important;
        }
    }
    
    /* Ensure basic styling works even without external CSS */
    .gradio-container {
        max-width: 900px !important;
        margin: 0 auto !important;
        padding: 20px !important;
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
    }
    
    .designer-panel {
        background: white !important;
        border-radius: 16px !important;
        padding: 32px !important;
        box-shadow: 0 1px 3px rgba(0,0,0,0.1) !important;
        border: 1px solid #e2e8f0 !important;
        margin-bottom: 24px !important;
    }
    
    .image-container {
        min-height: 280px !important;
        min-width: 280px !important;
        max-width: 280px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        background: #f8fafc !important;
        border: 2px solid #e2e8f0 !important;
        border-radius: 12px !important;
        margin: 0 auto !important;
    }
    
    .designer-button {
        background: #667eea !important;
        color: white !important;
        border: none !important;
        border-radius: 8px !important;
        padding: 12px 24px !important;
        font-weight: 500 !important;
        font-size: 14px !important;
        cursor: pointer !important;
    }
    
    .secondary-button {
        background: #f7fafc !important;
        color: #4a5568 !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        padding: 12px 24px !important;
        font-weight: 500 !important;
        font-size: 14px !important;
        cursor: pointer !important;
    }
    
    .status-display {
        background: #f8fafc !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        padding: 16px !important;
        font-size: 14px !important;
        color: #4a5568 !important;
    }
    
    .section-header {
        font-size: 18px !important;
        font-weight: 600 !important;
        color: #1a202c !important;
        margin-bottom: 16px !important;
    }
    
    .subsection-header {
        font-size: 14px !important;
        font-weight: 500 !important;
        color: #4a5568 !important;
        margin-bottom: 12px !important;
        text-transform: uppercase !important;
    }
    
    .content-grid {
        display: grid !important;
        grid-template-columns: 1fr 1fr !important;
        gap: 24px !important;
    }
    
    .dual-image-row {
        display: flex !important;
        flex-direction: row !important;
        gap: 24px !important;
        justify-content: center !important;
    }
    
    @media (max-width: 768px) {
        .content-grid {
            grid-template-columns: 1fr !important;
            gap: 24px !important;
        }
        
        .dual-image-row {
            flex-direction: column !important;
            gap: 24px !important;
        }
        
        .image-container {
            min-height: 240px !important;
            min-width: 240px !important;
            max-width: 240px !important;
        }
    }
    </style>
    <script>
    document.addEventListener('keydown', function(event) {
        if (event.ctrlKey && event.key === 's') {
            event.preventDefault();
            // Find and click the server toggle button
            const toggleBtn = document.querySelector('.server-toggle');
            if (toggleBtn) {
                toggleBtn.click();
            }
        }
    });
    
    // Add touch-friendly behavior for mobile
    document.addEventListener('DOMContentLoaded', function() {
        const toggleBtn = document.querySelector('.server-toggle');
        if (toggleBtn) {
            toggleBtn.addEventListener('touchstart', function() {
                this.style.opacity = '1';
            });
            toggleBtn.addEventListener('touchend', function() {
                setTimeout(() => {
                    this.style.opacity = '0.3';
                }, 200);
            });
        }
    });
    
    // Fallback for CSS loading issues
    window.addEventListener('load', function() {
        // Check if external CSS loaded properly
        setTimeout(function() {
            const testElement = document.createElement('div');
            testElement.style.position = 'absolute';
            testElement.style.left = '-9999px';
            document.body.appendChild(testElement);
            
            const computedStyle = window.getComputedStyle(testElement);
            if (computedStyle.position === 'static') {
                console.log('External CSS may not have loaded properly, using fallback styles');
            }
            document.body.removeChild(testElement);
        }, 1000);
    });
    </script>
    """)
    
    # Event handlers
    def handle_group(group):
        session_id = create_session()
        user_sessions[session_id]['group'] = group
        return session_id
    
    def handle_generate(prompt, group, session_id):
        if game_state['current_stage'] != 'generating':
            return session_id, None, "Game is not in generation phase."
        if not prompt.strip():
            return session_id, None, "Please enter a prompt."
        if session_id not in user_sessions:
            return session_id, None, "Session expired. Please select a group again."
        if user_sessions[session_id].get('has_submitted', False):
            return session_id, None, "You have already submitted an image for this round."
        if sd_pipeline is None:
            return session_id, None, "Model not loaded. Please restart the server."
        
        # Store the prompt for later reference
        user_sessions[session_id]['current_prompt'] = prompt
        
        generation_id = generation_manager.start_generation(session_id, prompt, group)
        user_sessions[session_id]['current_generation'] = generation_id
        return session_id, generation_id, f"🚀 Started generating image for Group {group}..."
    
    def handle_submit(session_id, generation_id):
        if game_state['current_stage'] != 'generating':
            return session_id, "Game is not in generation phase."
        if not session_id or session_id not in user_sessions:
            return session_id, "Session expired. Please select a group again."
        if user_sessions[session_id].get('has_submitted', False):
            return session_id, "You have already submitted an image for this round."
        if not generation_id:
            return session_id, "No image to submit. Please generate an image first."
            
        status = generation_manager.get_generation_status(generation_id)
        if status['status'] != 'completed' or 'image' not in status:
            return session_id, "Image generation not completed yet."
            
        # Save the image
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        group = user_sessions[session_id]['group']
        filename = f"group_{group}_{timestamp}.png"
        filepath = os.path.join(output_dir, filename)
        status['image'].save(filepath)
        
        # Record submission
        submission = {
            'session_id': session_id,
            'generation_id': generation_id,
            'group': group,
            'prompt': status['prompt'],
            'filename': filename,
            'filepath': filepath,
            'submitted_at': datetime.now().isoformat()
        }
        submitted_images.append(submission)
        
        # Mark user as submitted
        user_sessions[session_id]['has_submitted'] = True
        
        # Save submission log
        with open(os.path.join(output_dir, 'submissions.json'), 'w') as f:
            json.dump(submitted_images, f, indent=2)
            
        return session_id, f"✅ Image submitted! Waiting for other players..."
    
    def poll_generation_status(generation_id):
        """Poll generation status until complete"""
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
    
    def update_client_status(session_id):
        """Update client status based on current game stage"""
        if not session_id or session_id not in user_sessions:
            return "Session expired", None, None
        
        stage = game_state['current_stage']
        session = user_sessions[session_id]
        
        if stage == 'waiting':
            return "⏸️ Waiting for the game to start...", None, None
        
        elif stage == 'initial':
            if session.get('has_submitted', False):
                return "✅ Initial image submitted! Waiting for other players...", None, None
            else:
                # Show initial image to this user
                if game_state.get('initial_images'):
                    user_index = list(user_sessions.keys()).index(session_id) % len(game_state['initial_images'])
                    if user_index < len(game_state['initial_images']):
                        image_path = game_state['initial_images'][user_index]
                        if os.path.exists(image_path):
                            try:
                                image = Image.open(image_path)
                                resized_image = resize_image_to_canvas(image)
                                return "🎨 Here's your initial image! Submit it to continue.", resized_image, None
                            except Exception as e:
                                print(f"Error loading initial image {image_path}: {e}")
                                return "🎨 Error loading initial image. Please contact admin.", None, None
                
                return "🎨 Waiting for initial image...", None, None
        
        elif stage == 'generating':
            if session.get('has_submitted', False):
                return "✅ Image submitted! Waiting for other players...", None, None
            else:
                # Show prompt image if available
                prompt_image = None
                if session.get('current_prompt'):
                    # Create a properly sized prompt image
                    from PIL import ImageDraw, ImageFont
                    img = Image.new('RGB', (300, 300), color='white')
                    draw = ImageDraw.Draw(img)
                    try:
                        font = ImageFont.truetype("arial.ttf", 16)
                    except:
                        font = ImageFont.load_default()
                    
                    # Wrap text
                    text = session['current_prompt']
                    lines = []
                    words = text.split()
                    current_line = ""
                    for word in words:
                        test_line = current_line + " " + word if current_line else word
                        if draw.textlength(test_line, font=font) < 280:
                            current_line = test_line
                        else:
                            if current_line:
                                lines.append(current_line)
                            current_line = word
                    if current_line:
                        lines.append(current_line)
                    
                    # Draw text centered
                    y = 40
                    for line in lines[:10]:  # Limit to 10 lines
                        # Center the text
                        text_width = draw.textlength(line, font=font)
                        x = (300 - text_width) // 2
                        draw.text((x, y), line, fill='black', font=font)
                        y += 25
                    
                    prompt_image = img
                
                return "🎨 Generate and submit your image!", prompt_image, None
        
        elif stage == 'showing':
            # Show shuffled image to this user
            if game_state['shuffled_images']:
                # Get image for this user's position
                user_index = list(user_sessions.keys()).index(session_id) % len(game_state['shuffled_images'])
                if user_index < len(game_state['shuffled_images']):
                    image_data = game_state['shuffled_images'][user_index]
                    if 'filepath' in image_data and os.path.exists(image_data['filepath']):
                        image = Image.open(image_data['filepath'])
                        resized_image = resize_image_to_canvas(image)
                        return f"🎭 Here's your shuffled image! (Group {image_data.get('group', 'Unknown')})", resized_image, None
            
            return "🎭 Showing shuffled images...", None, None
        
        return "Unknown stage", None, None
    
    def update_server_stats():
        """Update server statistics"""
        active_sessions = len([s for s in user_sessions.values() if s['group'] is not None])
        submitted_count = len([s for s in user_sessions.values() if s.get('has_submitted', False)])
        stage = game_state['current_stage']
        
        stats = f"Active Sessions: {active_sessions}\n"
        stats += f"Current Stage: {stage}\n"
        
        if stage == 'generating':
            stats += f"Submissions: {submitted_count}/{game_state.get('required_submissions', 0)}"
        elif stage == 'showing':
            stats += f"Total Images: {len(game_state.get('shuffled_images', []))}"
        
        return stats
    
    def update_players_display():
        """Update active players display"""
        active_players = []
        for session_id, session in user_sessions.items():
            if session['group'] is not None:
                group = session['group']
                submitted = "✅" if session.get('has_submitted', False) else "⏳"
                active_players.append(f"Group {group}: {submitted}")
        
        if not active_players:
            return "No players connected"
        
        return "\n".join(active_players)
    
    def reset_game():
        """Reset the game to initial state"""
        global game_state, submitted_images
        game_state = {
            'current_stage': 'waiting',
            'stage_start_time': datetime.now().isoformat(),
            'required_submissions': 0,
            'current_submissions': 0,
            'shuffled_images': [],
            'initial_images': [],
            'current_image_index': 0
        }
        submitted_images.clear()
        
        # Reset all session submission flags
        for session in user_sessions.values():
            session['has_submitted'] = False
        
        return "🔄 Game reset! Ready for new round."
    
    def handle_advance_stage():
        """Handle stage advancement"""
        result = advance_game_stage()
        stage_info = get_current_stage_info()
        stats = update_server_stats()
        players = update_players_display()
        return stage_info, stats, players
    
    def handle_reset_game():
        """Handle game reset"""
        result = reset_game()
        stage_info = get_current_stage_info()
        stats = update_server_stats()
        players = update_players_display()
        return stage_info, stats, players
    
    def toggle_server_interface(current_visible):
        """Toggle server interface visibility"""
        new_visible = not current_visible
        return gr.Group(visible=new_visible), new_visible
    
    # Connect events
    group_selector.change(
        fn=handle_group,
        inputs=[group_selector],
        outputs=[session_state]
    )
    
    generate_btn.click(
        fn=handle_generate,
        inputs=[prompt_input, group_selector, session_state],
        outputs=[session_state, current_generation_id, client_status]
    )
    
    # Auto-poll for generation status using Timer - Only when generating
    timer = gr.Timer(3.0)  # Check every 3 seconds
    timer.tick(
        fn=poll_generation_status,
        inputs=[current_generation_id],
        outputs=[generated_image_display, client_status]
    )
    
    # Auto-update client status based on game stage - Much less frequent
    stage_timer = gr.Timer(10.0)  # Check every 10 seconds
    stage_timer.tick(
        fn=update_client_status,
        inputs=[session_state],
        outputs=[client_status, prompt_image_display, generated_image_display]
    )
    
    submit_btn.click(
        fn=handle_submit,
        inputs=[session_state, current_generation_id],
        outputs=[session_state, client_status]
    )
    
    # Server control events
    advance_btn.click(
        fn=handle_advance_stage,
        inputs=[],
        outputs=[stage_info, stats_display, players_display]
    )
    
    reset_btn.click(
        fn=handle_reset_game,
        inputs=[],
        outputs=[stage_info, stats_display, players_display]
    )
    
    # Server interface toggle
    server_toggle_btn.click(
        fn=toggle_server_interface,
        inputs=[server_visible],
        outputs=[server_interface, server_visible]
    )
    
    # Auto-update server stats and players - Less frequent
    stats_timer = gr.Timer(8.0)  # Check every 8 seconds
    stats_timer.tick(
        fn=lambda: (update_server_stats(), update_players_display()),
        inputs=[],
        outputs=[stats_display, players_display]
    )

if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",
        server_port=7861,  # Different port from clean_server
        share=True,
        show_error=True
    )
