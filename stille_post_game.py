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
    'current_stage': 'waiting',  # waiting, initial, generation, showing
    'stage_round': 1,  # Which round we're in
    'initial_images': [],
    'shuffled_images': [],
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
                    filepath = f"stage_2_generation/{filename}"
                    
                    # Ensure directory exists
                    os.makedirs("stage_2_generation", exist_ok=True)
                    
                    image.save(filepath)
                    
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
        "stage_1_initial",
        "stage_2_generation", 
        "stage_3_showing",
        "submitted_images"
    ]
    for directory in directories:
        os.makedirs(directory, exist_ok=True)
    print("✅ Game directories created")

# Load initial images
def get_initial_images():
    """Load and shuffle initial images from initual_image folder"""
    initial_folder = "initual_image"
    if not os.path.exists(initial_folder):
        print(f"❌ Initial image folder '{initial_folder}' not found")
        return []
    
    image_files = []
    for file in os.listdir(initial_folder):
        if file.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
            image_files.append(os.path.join(initial_folder, file))
    
    if not image_files:
        print(f"❌ No images found in '{initial_folder}' folder")
        return []
    
    # Shuffle the images
    random.shuffle(image_files)
    print(f"✅ Loaded {len(image_files)} initial images")
    return image_files

# Shuffle initial images for distribution
def shuffle_initial_images():
    """Shuffle initial images for distribution to players"""
    initial_images = get_initial_images()
    if not initial_images:
        return []
    
    # Create copies for each player
    player_count = len(user_sessions)
    if player_count == 0:
        return []
    
    # Distribute images cyclically
    distributed_images = []
    for i in range(player_count):
        image_index = i % len(initial_images)
        distributed_images.append(initial_images[image_index])
    
    random.shuffle(distributed_images)  # Shuffle the distribution order
    return distributed_images

# Shuffle generated images for showing stage
def shuffle_generated_images():
    """Shuffle generated images for the showing stage"""
    generation_folder = "stage_2_generation"
    if not os.path.exists(generation_folder):
        return []
    
    # Get all generated images
    generated_images = []
    for file in os.listdir(generation_folder):
        if file.lower().endswith(('.png', '.jpg', '.jpeg')):
            filepath = os.path.join(generation_folder, file)
            # Parse filename to get metadata
            parts = file.replace('.png', '').split('_')
            if len(parts) >= 3:
                group = parts[1]
                session_id = parts[2]
                generated_images.append({
                    'filepath': filepath,
                    'group': group,
                    'session_id': session_id,
                    'filename': file
                })
    
    if not generated_images:
        return []
    
    # Shuffle and distribute to players
    random.shuffle(generated_images)
    player_count = len(user_sessions)
    
    # Distribute images cyclically
    distributed_images = []
    for i in range(player_count):
        image_index = i % len(generated_images)
        distributed_images.append(generated_images[image_index])
    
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
def advance_stage():
    """Advance to the next game stage"""
    current_stage = game_state['current_stage']
    
    if current_stage == 'waiting':
        # Start initial stage
        game_state['current_stage'] = 'initial'
        game_state['initial_images'] = shuffle_initial_images()
        game_state['stage_round'] = 1
        game_state['submitted_count'] = 0
        game_state['total_players'] = len(user_sessions)
        
        # Reset all user sessions
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
            user_sessions[session_id]['current_prompt'] = None
            user_sessions[session_id]['current_generation'] = None
        
        return f"🎮 Stage 1: Initial Stage started! {len(game_state['initial_images'])} images distributed to {len(user_sessions)} players"
    
    elif current_stage == 'initial':
        # Move to generation stage
        game_state['current_stage'] = 'generating'
        game_state['submitted_count'] = 0
        
        # Reset submission status for generation stage
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
            user_sessions[session_id]['current_prompt'] = None
            user_sessions[session_id]['current_generation'] = None
        
        return f"🎨 Stage 2: Generation Stage started! Players can now generate AI images"
    
    elif current_stage == 'generating':
        # Move to showing stage
        game_state['current_stage'] = 'showing'
        game_state['shuffled_images'] = shuffle_generated_images()
        game_state['submitted_count'] = 0
        
        # Reset submission status for showing stage
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
        
        return f"🎭 Stage 3: Showing Stage started! {len(game_state['shuffled_images'])} images shuffled and distributed"
    
    elif current_stage == 'showing':
        # Start new round - back to generation stage
        game_state['current_stage'] = 'generating'
        game_state['stage_round'] += 1
        game_state['submitted_count'] = 0
        
        # Reset submission status for new round
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
            user_sessions[session_id]['current_prompt'] = None
            user_sessions[session_id]['current_generation'] = None
        
        return f"🔄 Round {game_state['stage_round']}: Generation Stage started! New round begins"

def reset_game():
    """Reset the game to waiting state"""
    game_state['current_stage'] = 'waiting'
    game_state['stage_round'] = 1
    game_state['initial_images'] = []
    game_state['shuffled_images'] = []
    game_state['submitted_count'] = 0
    game_state['total_players'] = 0
    
    # Clear all user sessions
    user_sessions.clear()
    
    return "🔄 Game reset to waiting state"

def get_game_stats():
    """Get current game statistics"""
    stage = game_state['current_stage']
    round_num = game_state['stage_round']
    submitted = game_state['submitted_count']
    total = game_state['total_players']
    
    stats = f"Stage: {stage.title()}\n"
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
    if game_state['current_stage'] != 'generating':
        return session_id, None, "Game is not in generation phase. Please wait for the server to start the game."
    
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
    return session_id, generation_id, f"🚀 Started generating image for Group {group}..."

def handle_submit(session_id, generation_id):
    """Handle image submission"""
    if game_state['current_stage'] not in ['initial', 'generating']:
        return session_id, "Game is not in submission phase. Please wait for the server to start the game."
    
    if not session_id or session_id not in user_sessions:
        return session_id, "Session expired. Please select a group again."
    
    if user_sessions[session_id].get('has_submitted', False):
        return session_id, "You have already submitted an image for this round."
    
    session = user_sessions[session_id]
    stage = game_state['current_stage']
    
    if stage == 'initial':
        # Submit initial image
        if game_state['initial_images']:
            user_index = list(user_sessions.keys()).index(session_id) % len(game_state['initial_images'])
            if user_index < len(game_state['initial_images']):
                source_path = game_state['initial_images'][user_index]
                if os.path.exists(source_path):
                    # Copy to stage_1_initial folder
                    timestamp = int(time.time())
                    filename = f"initial_{session['group']}_{session_id}_{timestamp}.png"
                    dest_path = f"stage_1_initial/{filename}"
                    
                    shutil.copy2(source_path, dest_path)
                    
                    # Also copy to submitted_images for backup
                    backup_path = f"submitted_images/{filename}"
                    shutil.copy2(source_path, backup_path)
                    
                    session['has_submitted'] = True
                    session['submitted_image'] = dest_path
                    game_state['submitted_count'] += 1
                    
                    return session_id, f"✅ Initial image submitted! ({game_state['submitted_count']}/{game_state['total_players']} players)"
        
        return session_id, "❌ Error: No initial image available"
    
    elif stage == 'generating':
        # Submit generated image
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
                img = Image.new('RGB', (280, 280), color='white')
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
                    if draw.textlength(test_line, font=font) < 260:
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
                    x = (280 - text_width) // 2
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
                    stage_info = gr.Textbox(label="Current Stage", value="⏸️ Waiting for game to start...", interactive=False)
                    advance_btn = gr.Button("🚀 Next Stage", variant="primary", size="lg")
                    gr.Markdown("### Game Statistics")
                    stats_display = gr.Textbox(label="Statistics", value="No active sessions", interactive=False, lines=3)
                with gr.Column(scale=1):
                    gr.Markdown("### Quick Actions")
                    reset_btn = gr.Button("🔄 Reset Game", variant="secondary", size="lg")
                    gr.Markdown("### Active Players")
                    players_display = gr.Textbox(label="Connected Players", value="No players connected", interactive=False, lines=5)
        
        # Player interface
        gr.Markdown("## 🎨 Player Interface")
        
        # Session management
        with gr.Row():
            with gr.Column(scale=1):
                gr.Markdown("### 1. Join Game")
                group_selector = gr.Slider(minimum=0, maximum=10, value=0, step=1, label="Select your group number")
                join_btn = gr.Button("🎯 Join Game", variant="primary")
                session_state = gr.State("")
            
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
                    lines=1,
                    scale=0.5
                )
        
        # Image generation and display
        with gr.Row():
            with gr.Column(scale=1):
                gr.Markdown("### 2. Generate Image")
                prompt_input = gr.Textbox(label="Describe your image", placeholder="A serene landscape with mountains and a lake...", lines=3)
                generate_btn = gr.Button("🚀 Generate Image", variant="primary")
                current_generation_id = gr.State("")
            
            with gr.Column(scale=1):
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
        
        # Auto-update game status based on game stage - Much less frequent
        stage_timer = gr.Timer(10.0)  # Check every 10 seconds
        stage_timer.tick(
            fn=update_game_status,
            inputs=[session_state],
            outputs=[game_status, prompt_image_display, generated_image_display]
        )
        
        submit_btn.click(
            fn=handle_submit,
            inputs=[session_state, current_generation_id],
            outputs=[session_state, game_status]
        )
        
        # Server control events
        advance_btn.click(
            fn=advance_stage,
            outputs=[stage_info]
        ).then(
            fn=get_game_stats,
            outputs=[stats_display]
        ).then(
            fn=get_active_players,
            outputs=[players_display]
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
        demo.load(None, None, _js="""
        function() {
            document.addEventListener('keydown', function(e) {
                if (e.ctrlKey && e.key === 's') {
                    e.preventDefault();
                    const toggleBtn = document.querySelector('.server-toggle button');
                    if (toggleBtn) {
                        toggleBtn.click();
                    }
                }
            });
        }
        """)
    
    return demo

# Create and launch the interface
if __name__ == "__main__":
    demo = create_interface()
    demo.launch(server_name="0.0.0.0", server_port=7860, share=False)
