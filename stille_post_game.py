import os
import time
import json
import random
import shutil
import threading
import queue
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image
import gradio as gr
from diffusers import StableDiffusionPipeline
import torch

# Initialize game state
game_state = {
    'current_round': 1,  # Which round we're in
    'game_status': 'waiting',  # waiting, active
    'current_prompt_images': [],  # Images from previous round to use as prompts
    'submitted_count': 0,
    'total_players': 0
}

# User sessions
user_sessions = {}

# Generation manager
class GenerationManager:
    def __init__(self):
        self.generations = {}
        self.queue = queue.Queue()
        self.worker_thread = threading.Thread(target=self._worker, daemon=True)
        self.worker_thread.start()
        self.sd_pipeline = None
    
    def load_model(self):
        """Load Stable Diffusion model"""
        try:
            self.sd_pipeline = StableDiffusionPipeline.from_pretrained(
                "runwayml/stable-diffusion-v1-5",
                torch_dtype=torch.float16,
                use_safetensors=True
            )
            if torch.cuda.is_available():
                self.sd_pipeline = self.sd_pipeline.to("cuda")
            print("✅ Model loaded successfully")
            return True
        except Exception as e:
            print(f"❌ Error loading model: {e}")
            return False
    
    def _worker(self):
        """Background worker for image generation"""
        while True:
            try:
                generation_id, session_id, prompt, group = self.queue.get()
                if generation_id is None:
                    break
                
                self.generations[generation_id] = {'status': 'queued'}
                
                if self.sd_pipeline is None:
                    self.generations[generation_id] = {
                        'status': 'failed',
                        'error': 'Model not loaded'
                    }
                    continue
                
                try:
                    self.generations[generation_id] = {'status': 'generating'}
                    
                    # Generate image
                    image = self.sd_pipeline(
                        prompt,
                        num_inference_steps=20,
                        guidance_scale=7.5
                    ).images[0]
                    
                    # Save generated image
                    timestamp = int(time.time())
                    filename = f"generated_{group}_{session_id}_{timestamp}.png"
                    current_round = game_state['current_round']
                    filepath = f"round_{current_round}_generated/{filename}"
                    
                    # Ensure directory exists
                    os.makedirs(f"round_{current_round}_generated", exist_ok=True)
                    
                    # Save image with proper format
                    image.save(filepath, format='PNG')
                    
                    self.generations[generation_id] = {
                        'status': 'completed',
                        'image': image,
                        'filepath': filepath,
                        'prompt': prompt,
                        'group': group,
                        'session_id': session_id
                    }
                    
                except Exception as e:
                    self.generations[generation_id] = {
                        'status': 'failed',
                        'error': str(e)
                    }
                    
            except Exception as e:
                print(f"Worker error: {e}")
            finally:
                self.queue.task_done()
    
    def start_generation(self, session_id: str, prompt: str, group: int) -> str:
        """Start a new generation"""
        generation_id = f"gen_{session_id}_{int(time.time())}"
        self.queue.put((generation_id, session_id, prompt, group))
        return generation_id
    
    def get_generation_status(self, generation_id: str) -> Dict:
        """Get generation status"""
        return self.generations.get(generation_id, {'status': 'not_found'})

# Initialize generation manager
generation_manager = GenerationManager()

# Create necessary directories
def create_game_directories():
    """Create all necessary directories for the game"""
    directories = [
        "round_1_generated",
        "round_2_generated", 
        "round_3_generated",
        "round_4_generated",
        "round_5_generated",
        "submitted_images"
    ]
    for directory in directories:
        os.makedirs(directory, exist_ok=True)
    print("✅ Game directories created")

# Load initial images for Round 1
def get_initial_images():
    """Load and shuffle initial images from initual_image folder"""
    initial_folder = "initual_image"
    if not os.path.exists(initial_folder):
        print(f"❌ Initial image folder '{initial_folder}' not found")
        return []
    
    image_files = []
    for file in os.listdir(initial_folder):
        if file.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
            filepath = os.path.join(initial_folder, file)
            # Verify file is readable
            try:
                with Image.open(filepath) as img:
                    # Test if image can be loaded
                    img.verify()
                image_files.append(filepath)
            except Exception as e:
                print(f"Warning: Skipping corrupted image {file}: {e}")
    
    if not image_files:
        print(f"❌ No valid images found in '{initial_folder}' folder")
        return []
    
    # Shuffle the images
    random.shuffle(image_files)
    print(f"✅ Loaded {len(image_files)} initial images")
    return image_files

# Get prompt images for current round
def get_prompt_images_for_round(round_number):
    """Get images from previous round to use as prompts for current round"""
    if round_number == 1:
        # Round 1: Use initial images
        return get_initial_images()
    else:
        # Round N: Use generated images from previous round
        previous_round_folder = f"round_{round_number-1}_generated"
        if not os.path.exists(previous_round_folder):
            print(f"❌ Previous round folder '{previous_round_folder}' not found")
            return []
        
        image_files = []
        for file in os.listdir(previous_round_folder):
            if file.lower().endswith(('.png', '.jpg', '.jpeg')):
                image_files.append(os.path.join(previous_round_folder, file))
        
        if not image_files:
            print(f"❌ No images found in '{previous_round_folder}' folder")
            return []
        
        # Shuffle the images
        random.shuffle(image_files)
        print(f"✅ Loaded {len(image_files)} images from Round {round_number-1}")
        return image_files

# Distribute prompt images to players
def distribute_prompt_images(round_number):
    """Distribute prompt images to players for current round"""
    prompt_images = get_prompt_images_for_round(round_number)
    if not prompt_images:
        return []
    
    # Create copies for each player
    player_count = len(user_sessions)
    if player_count == 0:
        return []
    
    # Distribute images cyclically
    distributed_images = []
    for i in range(player_count):
        image_index = i % len(prompt_images)
        distributed_images.append(prompt_images[image_index])
    
    random.shuffle(distributed_images)  # Shuffle the distribution order
    return distributed_images

# Image resizing utility
def resize_image_to_canvas(image: Image.Image, target_size: int = 280) -> Image.Image:
    """Resize image to fit canvas while maintaining aspect ratio"""
    if image is None:
        return None
    
    # Calculate new size maintaining aspect ratio
    width, height = image.size
    if width > height:
        new_width = target_size
        new_height = int(height * target_size / width)
    else:
        new_height = target_size
        new_width = int(width * target_size / height)
    
    # Resize image
    resized = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
    
    # Create canvas with target size
    canvas = Image.new('RGB', (target_size, target_size), color='white')
    
    # Paste resized image centered
    paste_x = (target_size - new_width) // 2
    paste_y = (target_size - new_height) // 2
    canvas.paste(resized, (paste_x, paste_y))
    
    return canvas

# Game control functions
def advance_round():
    """Advance to the next round"""
    current_round = game_state['current_round']
    
    if game_state['game_status'] == 'waiting':
        # Start Round 1
        game_state['game_status'] = 'active'
        game_state['current_round'] = 1
        game_state['current_prompt_images'] = distribute_prompt_images(1)
        game_state['submitted_count'] = 0
        game_state['total_players'] = len(user_sessions)
        
        # Reset all user sessions
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
            user_sessions[session_id]['current_prompt'] = None
            user_sessions[session_id]['current_generation'] = None
        
        return f"🎮 Round 1 started! {len(game_state['current_prompt_images'])} initial images distributed to {len(user_sessions)} players"
    
    else:
        # Advance to next round
        game_state['current_round'] += 1
        game_state['current_prompt_images'] = distribute_prompt_images(game_state['current_round'])
        game_state['submitted_count'] = 0
        
        # Reset submission status for new round
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
            user_sessions[session_id]['current_prompt'] = None
            user_sessions[session_id]['current_generation'] = None
        
        return f"🔄 Round {game_state['current_round']} started! Using images from Round {game_state['current_round']-1} as prompts"

def reset_game():
    """Reset the game to waiting state"""
    game_state['game_status'] = 'waiting'
    game_state['current_round'] = 1
    game_state['current_prompt_images'] = []
    game_state['submitted_count'] = 0
    game_state['total_players'] = 0
    
    # Clear all user sessions
    user_sessions.clear()
    
    return "🔄 Game reset to waiting state"

def get_game_stats():
    """Get current game statistics"""
    game_status = game_state['game_status']
    round_num = game_state['current_round']
    submitted = game_state['submitted_count']
    total = game_state['total_players']
    
    stats = f"Status: {game_status.title()}\n"
    stats += f"Round: {round_num}\n"
    stats += f"Submitted: {submitted}/{total}"
    
    return stats

def get_active_players():
    """Get list of active players"""
    if not user_sessions:
        return "No players connected"
    
    players = []
    for session_id, session in user_sessions.items():
        group = session.get('group', 'Unknown')
        submitted = "✅" if session.get('has_submitted', False) else "⏳"
        players.append(f"Group {group}: {submitted}")
    
    return "\n".join(players)

# Client functions
def create_session(group: int) -> str:
    """Create a new user session"""
    session_id = f"session_{group}_{int(time.time())}"
    user_sessions[session_id] = {
        'group': group,
        'has_submitted': False,
        'current_prompt': None,
        'current_generation': None
    }
    return session_id

def handle_generate(prompt, group, session_id):
    """Handle image generation request"""
    if game_state['game_status'] != 'active':
        return session_id, None, "Game is not active. Please wait for the server to start the game."
    
    if not prompt.strip():
        return session_id, None, "Please enter a prompt."
    
    if session_id not in user_sessions:
        return session_id, None, "Session expired. Please select a group again."
    
    if user_sessions[session_id].get('has_submitted', False):
        return session_id, None, "You have already submitted an image for this round."
    
    if generation_manager.sd_pipeline is None:
        return session_id, None, "Model not loaded. Please restart the server."
    
    # Store the prompt for later reference
    user_sessions[session_id]['current_prompt'] = prompt
    
    generation_id = generation_manager.start_generation(session_id, prompt, group)
    user_sessions[session_id]['current_generation'] = generation_id
    return session_id, generation_id, f"🚀 Started generating new image for Group {group}..."

def handle_submit(session_id, generation_id):
    """Handle image submission"""
    if game_state['game_status'] != 'active':
        return session_id, "Game is not active. Please wait for the server to start the game."
    
    if not session_id or session_id not in user_sessions:
        return session_id, "Session expired. Please select a group again."
    
    if user_sessions[session_id].get('has_submitted', False):
        return session_id, "You have already submitted an image for this round. Wait for next round."
    
    session = user_sessions[session_id]
    current_round = game_state['current_round']
    
    if current_round == 1:
        # Submit initial image (Round 1)
        if game_state['current_prompt_images']:
            user_index = list(user_sessions.keys()).index(session_id) % len(game_state['current_prompt_images'])
            if user_index < len(game_state['current_prompt_images']):
                source_path = game_state['current_prompt_images'][user_index]
                if os.path.exists(source_path):
                    # Copy to round_1_generated folder
                    timestamp = int(time.time())
                    filename = f"initial_{session['group']}_{session_id}_{timestamp}.png"
                    dest_path = f"round_1_generated/{filename}"
                    
                    # Ensure directory exists
                    os.makedirs("round_1_generated", exist_ok=True)
                    
                    # Copy with proper handling
                    shutil.copy2(source_path, dest_path)
                    
                    # Also copy to submitted_images for backup
                    backup_path = f"submitted_images/{filename}"
                    shutil.copy2(source_path, backup_path)
                    
                    session['has_submitted'] = True
                    session['submitted_image'] = dest_path
                    game_state['submitted_count'] += 1
                    
                    return session_id, f"✅ Initial image submitted! ({game_state['submitted_count']}/{game_state['total_players']} players)"
        
        return session_id, "❌ Error: No initial image available"
    
    else:
        # Submit generated image (Round N)
        if not generation_id:
            return session_id, "❌ No generation in progress"
        
        status = generation_manager.get_generation_status(generation_id)
        if status['status'] != 'completed':
            return session_id, f"❌ Generation not complete: {status['status']}"
        
        # Move generated image to submitted_images folder
        source_path = status['filepath']
        timestamp = int(time.time())
        filename = f"generated_{session['group']}_{session_id}_{timestamp}.png"
        dest_path = f"submitted_images/{filename}"
        
        # Ensure directory exists
        os.makedirs("submitted_images", exist_ok=True)
        
        # Copy with proper handling
        shutil.copy2(source_path, dest_path)
        
        session['has_submitted'] = True
        session['submitted_image'] = dest_path
        game_state['submitted_count'] += 1
        
        return session_id, f"✅ Generated image submitted! ({game_state['submitted_count']}/{game_state['total_players']} players)"

def poll_generation_status(generation_id):
    """Poll generation status until complete"""
    if not generation_id:
        return None, ""
    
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

def update_game_status(session_id):
    """Update game status based on current game stage"""
    if not session_id or session_id not in user_sessions:
        return "Session expired"
    
    game_status = game_state['game_status']
    current_round = game_state['current_round']
    session = user_sessions[session_id]
    
    if game_status == 'waiting':
        return "⏸️ Waiting for server to start the game... (Server needs to click 'Next Round')"
    
    elif game_status == 'active':
        if session.get('has_submitted', False):
            return f"✅ Round {current_round} image submitted! Waiting for other players..."
        else:
            if current_round == 1:
                return "🎨 Here's your initial image! Submit it when ready."
            else:
                return f"🎨 Round {current_round}: Generate images based on the prompt image! Submit your best one."
    
    return "Unknown status"

def load_prompt_image(session_id):
    """Load prompt image for current round (only called when needed)"""
    if not session_id or session_id not in user_sessions:
        return None
    
    if game_state['game_status'] != 'active':
        return None
    
    current_round = game_state['current_round']
    
    # Get fresh list of images for current round
    if current_round == 1:
        # Round 1: Use initial images
        prompt_images = get_initial_images()
    else:
        # Round N: Use generated images from previous round
        previous_round_folder = f"round_{current_round-1}_generated"
        if not os.path.exists(previous_round_folder):
            return None
        
        prompt_images = []
        for file in os.listdir(previous_round_folder):
            if file.lower().endswith(('.png', '.jpg', '.jpeg')):
                filepath = os.path.join(previous_round_folder, file)
                prompt_images.append(filepath)
        
        if not prompt_images:
            return None
        
        # Shuffle the images
        random.shuffle(prompt_images)
    
    # Distribute images to players
    player_count = len(user_sessions)
    if player_count == 0:
        return None
    
    # Get image for this user
    user_index = list(user_sessions.keys()).index(session_id) % len(prompt_images)
    if user_index < len(prompt_images):
        image_path = prompt_images[user_index]
        if os.path.exists(image_path):
            try:
                # Load image with proper error handling
                with Image.open(image_path) as img:
                    # Convert to RGB if necessary
                    if img.mode != 'RGB':
                        img = img.convert('RGB')
                    return resize_image_to_canvas(img)
            except Exception as e:
                print(f"Error loading prompt image {image_path}: {e}")
                return None
    
    return None

# Create Gradio interface
def create_interface():
    # Create directories
    create_game_directories()
    
    # Load model
    generation_manager.load_model()
    
    # Custom CSS
    css = """
    .gradio-container {
        max-width: 900px !important;
    }
    .server-toggle {
        position: fixed;
        bottom: 20px;
        right: 20px;
        z-index: 1000;
        background: rgba(0,0,0,0.7);
        color: white;
        border: none;
        border-radius: 50%;
        width: 50px;
        height: 50px;
        font-size: 20px;
        cursor: pointer;
        transition: all 0.3s ease;
    }
    .server-toggle:hover {
        background: rgba(0,0,0,0.9);
        transform: scale(1.1);
    }
    """
    
    with gr.Blocks(theme=gr.themes.Soft(), css=css) as demo:
        gr.Markdown("# 🎭 Stille Post Game")
        
        # Server control panel (hidden by default)
        server_interface = gr.Group(visible=False)
        with server_interface:
            gr.Markdown("## 🎮 Server Control Panel")
            with gr.Row():
                with gr.Column(scale=1):
                    gr.Markdown("### Game Control")
                    stage_info = gr.Textbox(label="Current Round", value="⏸️ Waiting for game to start...", interactive=False)
                    advance_btn = gr.Button("🚀 Next Round", variant="primary", size="lg")
                    gr.Markdown("### Game Statistics")
                    stats_display = gr.Textbox(label="Statistics", value="No active sessions", interactive=False, lines=3)
                with gr.Column(scale=1):
                    gr.Markdown("### Quick Actions")
                    reset_btn = gr.Button("🔄 Reset Game", variant="secondary", size="lg")
                    gr.Markdown("### Active Players")
                    players_display = gr.Textbox(label="Connected Players", value="No players connected", interactive=False, lines=5)
        
        # Player interface
        gr.Markdown("## 🎨 Player Interface")
        
        # Join Game section
        gr.Markdown("### 1. Join Game")
        with gr.Row():
            group_selector = gr.Slider(minimum=0, maximum=10, value=0, step=1, label="Select your group number")
            join_btn = gr.Button("🎯 Join Game", variant="primary")
            session_state = gr.State("")
        
        # Generate Image and Status section
        with gr.Row():
            with gr.Column(scale=1):
                gr.Markdown("### 2. Generate Image")
                prompt_input = gr.Textbox(label="Describe your image", placeholder="A serene landscape with mountains and a lake...", lines=3)
                generate_btn = gr.Button("🚀 Generate Image", variant="primary")
                current_generation_id = gr.State("")
            
            with gr.Column(scale=1):
                gr.Markdown("### 📊 Status")
                # Game status display (main status)
                game_status = gr.Textbox(
                    label="Game Status",
                    interactive=False,
                    value="Select a group to begin",
                    lines=2
                )
                
                # Generation status display (smaller, less obvious)
                generation_status = gr.Textbox(
                    label="Generation Status",
                    interactive=False,
                    value="",
                    lines=1
                )
        
        # Images section
        gr.Markdown("### 🖼️ Images")
        with gr.Row():
            with gr.Column(scale=1):
                gr.Markdown("**Prompt Image**")
                prompt_image_display = gr.Image(label="Prompt/Initial Image", type="pil", height=280, width=280)
            with gr.Column(scale=1):
                gr.Markdown("**Generated Image**")
                generated_image_display = gr.Image(label="Generated Image", type="pil", height=280, width=280)
        submit_btn = gr.Button("📤 Submit Image", variant="secondary")
        
        # Server toggle button
        server_toggle = gr.Button("⚙", elem_classes="server-toggle")
        
        # Event handlers
        join_btn.click(
            fn=create_session,
            inputs=[group_selector],
            outputs=[session_state]
        ).then(
            fn=lambda x: f"✅ Joined Group {x}",
            inputs=[group_selector],
            outputs=[game_status]
        ).then(
            fn=load_prompt_image,
            inputs=[session_state],
            outputs=[prompt_image_display]
        )
        
        generate_btn.click(
            fn=handle_generate,
            inputs=[prompt_input, group_selector, session_state],
            outputs=[session_state, current_generation_id, generation_status]
        )
        
        # Auto-poll for generation status using Timer - Only when generating
        timer = gr.Timer(3.0)  # Check every 3 seconds
        timer.tick(
            fn=poll_generation_status,
            inputs=[current_generation_id],
            outputs=[generated_image_display, generation_status]
        )
        
        # Auto-update game status and prompt images - Much less frequent
        stage_timer = gr.Timer(10.0)  # Check every 10 seconds
        stage_timer.tick(
            fn=update_game_status,
            inputs=[session_state],
            outputs=[game_status]
        ).then(
            fn=load_prompt_image,
            inputs=[session_state],
            outputs=[prompt_image_display]
        )
        
        submit_btn.click(
            fn=handle_submit,
            inputs=[session_state, current_generation_id],
            outputs=[session_state, game_status]
        ).then(
            fn=load_prompt_image,
            inputs=[session_state],
            outputs=[prompt_image_display]
        )
        
        # Server control events
        advance_btn.click(
            fn=advance_round,
            outputs=[stage_info]
        ).then(
            fn=get_game_stats,
            outputs=[stats_display]
        ).then(
            fn=get_active_players,
            outputs=[players_display]
        ).then(
            fn=load_prompt_image,
            inputs=[session_state],
            outputs=[prompt_image_display]
        )
        
        reset_btn.click(
            fn=reset_game,
            outputs=[stage_info]
        ).then(
            fn=get_game_stats,
            outputs=[stats_display]
        ).then(
            fn=get_active_players,
            outputs=[players_display]
        )
        
        # Update displays periodically
        update_timer = gr.Timer(5.0)
        update_timer.tick(
            fn=get_game_stats,
            outputs=[stats_display]
        ).then(
            fn=get_active_players,
            outputs=[players_display]
        )
        
        # Server toggle functionality
        def toggle_server():
            return gr.Group(visible=True)
        
        server_toggle.click(
            fn=toggle_server,
            outputs=[server_interface]
        )
        
        # Add JavaScript for keyboard shortcut
        gr.HTML("""
        <script>
        document.addEventListener('keydown', function(e) {
            if (e.ctrlKey && e.key === 's') {
                e.preventDefault();
                const toggleBtn = document.querySelector('.server-toggle button');
                if (toggleBtn) {
                    toggleBtn.click();
                }
            }
        });
        </script>
        """)
    
    return demo

# Create and launch the interface
if __name__ == "__main__":
    demo = create_interface()
    demo.launch(server_name="0.0.0.0", server_port=7860, share=True)
