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

def resize_image_to_canvas(image: Image.Image, target_size: int = 300) -> Image.Image:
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
    .gradio-container {
        max-width: 1400px !important;
        margin: 0 auto !important;
    }
    .server-panel {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
        padding: 1rem;
        border-radius: 10px;
        margin-bottom: 1rem;
    }
    .player-panel {
        background: #f8f9fa;
        padding: 1rem;
        border-radius: 10px;
        border: 2px solid #e9ecef;
    }
    .image-container {
        min-height: 300px !important;
        min-width: 300px !important;
        max-width: 300px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        background: #f8f9fa !important;
        border: 2px dashed #dee2e6 !important;
        border-radius: 8px !important;
        margin: 0 auto !important;
    }
    .image-container img {
        max-width: 100% !important;
        max-height: 100% !important;
        object-fit: contain !important;
    }
    .dual-image-row {
        display: flex !important;
        flex-direction: row !important;
        gap: 20px !important;
        justify-content: space-between !important;
    }
    """
) as demo:
    
    gr.HTML("""
    <div style="text-align: center; margin-bottom: 2rem;">
        <h1>🎭 Stille Post Game</h1>
        <p>Generate images, submit them, and see what others created!</p>
    </div>
    """)
    
    # Hidden server control panel (initially hidden)
    server_interface = gr.Group(visible=False)
    with server_interface:
        with gr.Row():
            with gr.Column(scale=1):
                gr.HTML('<div class="server-panel">')
                gr.Markdown("### 🎮 SERVER CONTROL PANEL")
                
                stage_info = gr.Textbox(
                    label="Current Stage",
                    value="⏸️ Waiting for game to start...",
                    interactive=False,
                    container=False
                )
                
                advance_btn = gr.Button("🚀 ADVANCE STAGE", variant="primary", size="lg")
                
                gr.Markdown("### 📊 Game Statistics")
                stats_display = gr.Textbox(
                    label="Statistics",
                    value="No active sessions",
                    interactive=False,
                    lines=3,
                    container=False
                )
                gr.HTML('</div>')
            
            with gr.Column(scale=1):
                gr.HTML('<div class="server-panel">')
                gr.Markdown("### 🎯 QUICK ACTIONS")
                
                reset_btn = gr.Button("🔄 Reset Game", variant="secondary", size="lg")
                
                gr.Markdown("### 📋 Active Players")
                players_display = gr.Textbox(
                    label="Connected Players",
                    value="No players connected",
                    interactive=False,
                    lines=5,
                    container=False
                )
                gr.HTML('</div>')
    
    # Player interface - Fixed layout
    with gr.Row():
        with gr.Column(scale=1):
            gr.HTML('<div class="player-panel">')
            gr.Markdown("### 🎨 PLAYER INTERFACE")
            
            # Session state
            session_state = gr.State("")
            current_generation_id = gr.State("")
            server_visible = gr.State(False)
            
            # Group selection
            gr.Markdown("#### 1. Select Group")
            group_selector = gr.Slider(
                minimum=0, maximum=10, value=0, step=1,
                label="Group (0-10)"
            )
            
            # Image generation
            gr.Markdown("#### 2. Generate Image")
            prompt_input = gr.Textbox(
                label="Describe your image",
                placeholder="A beautiful sunset over mountains...",
                lines=2
            )
            
            generate_btn = gr.Button("🚀 Generate", variant="primary")
            gr.HTML('</div>')
        
        with gr.Column(scale=1):
            gr.HTML('<div class="player-panel">')
            gr.Markdown("### 📊 Status & Results")
            
            # Status display
            client_status = gr.Textbox(
                label="Status",
                interactive=False,
                value="Select a group to start",
                container=False
            )
            
            # Dual image display with fixed canvas sizes - Side by side
            with gr.Row(equal_height=True):
                with gr.Column(scale=1, min_width=320):
                    gr.Markdown("#### 🎯 Prompt Image")
                    gr.HTML('<div class="image-container">')
                    prompt_image_display = gr.Image(
                        label="Prompt/Initial Image",
                        type="pil",
                        height=300,
                        width=300,
                        container=False,
                        show_label=False
                    )
                    gr.HTML('</div>')
                
                with gr.Column(scale=1, min_width=320):
                    gr.Markdown("#### 🎨 Generated Image")
                    gr.HTML('<div class="image-container">')
                    generated_image_display = gr.Image(
                        label="Generated Image",
                        type="pil",
                        height=300,
                        width=300,
                        container=False,
                        show_label=False
                    )
                    gr.HTML('</div>')
            
            # Submit button
            submit_btn = gr.Button("📤 Submit", variant="secondary")
            gr.HTML('</div>')
    
    # Server toggle button (subtle, at bottom)
    server_toggle_btn = gr.Button("🔧", variant="secondary", size="sm", elem_classes="server-toggle")
    
    # Add CSS for the server toggle button and keyboard shortcut
    gr.HTML("""
    <style>
    .server-toggle {
        position: fixed !important;
        bottom: 10px !important;
        right: 10px !important;
        z-index: 1000 !important;
        opacity: 0.3 !important;
        transition: opacity 0.3s !important;
        border-radius: 50% !important;
        width: 40px !important;
        height: 40px !important;
        min-width: 40px !important;
        min-height: 40px !important;
    }
    .server-toggle:hover {
        opacity: 1 !important;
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
                            image = Image.open(image_path)
                            resized_image = resize_image_to_canvas(image)
                            return "🎨 Here's your initial image! Submit it to continue.", resized_image, None
                
                return "🎨 Loading your initial image...", None, None
        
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
    timer = gr.Timer(2.0)  # Check every 2 seconds
    timer.tick(
        fn=poll_generation_status,
        inputs=[current_generation_id],
        outputs=[generated_image_display, client_status]
    )
    
    # Auto-update client status based on game stage - Less frequent to prevent layout shifts
    stage_timer = gr.Timer(5.0)  # Check every 5 seconds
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
