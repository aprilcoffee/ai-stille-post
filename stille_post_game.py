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
    'total_players': 0,
    'concept_tracking': {},  # Track which concept each image belongs to
    'game_session_id': None,  # Unique timestamp for this game session
    'game_session_folder': None  # Folder for this game session
}

# User sessions
user_sessions = {}

# Concept tracking system
class ConceptTracker:
    def __init__(self):
        self.concepts = {}  # concept_id -> concept_info
        self.image_to_concept = {}  # image_path -> concept_id
        self.concept_counter = 0
        self.concepts_folder = "concepts"
        self.current_session_folder = None
        os.makedirs(self.concepts_folder, exist_ok=True)
        self.load_concept_data()
    
    def set_session_folder(self, session_folder):
        """Set the current game session folder"""
        self.current_session_folder = session_folder
        os.makedirs(session_folder, exist_ok=True)
        print(f"✅ Set session folder: {session_folder}")
    
    def load_concept_data(self):
        """Load existing concept tracking data from file"""
        concept_file = os.path.join(self.concepts_folder, "concept_data.json")
        if os.path.exists(concept_file):
            try:
                with open(concept_file, 'r') as f:
                    data = json.load(f)
                    self.concepts = data.get('concepts', {})
                    self.image_to_concept = data.get('image_to_concept', {})
                    self.concept_counter = data.get('concept_counter', 0)
                print(f"✅ Loaded {len(self.concepts)} existing concepts")
            except Exception as e:
                print(f"❌ Error loading concept data: {e}")
    
    def save_concept_data(self):
        """Save concept tracking data to file"""
        concept_file = os.path.join(self.concepts_folder, "concept_data.json")
        try:
            data = {
                'concepts': self.concepts,
                'image_to_concept': self.image_to_concept,
                'concept_counter': self.concept_counter
            }
            with open(concept_file, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"❌ Error saving concept data: {e}")
    
    def create_new_concept(self, initial_image_path: str, round_number: int = 1, group: int = 0) -> str:
        """Create a new concept and organize the initial image"""
        self.concept_counter += 1
        concept_id = f"concept_{self.concept_counter:03d}"
        
        # Create concept folder within session folder
        if self.current_session_folder:
            concept_folder = os.path.join(self.current_session_folder, concept_id)
        else:
            concept_folder = os.path.join(self.concepts_folder, concept_id)
        
        os.makedirs(concept_folder, exist_ok=True)
        
        # Copy initial image to concept folder with new naming convention
        if os.path.exists(initial_image_path):
            timestamp = int(time.time())
            filename = f"stage_{round_number}_group_{group}_{timestamp}.png"
            dest_path = os.path.join(concept_folder, filename)
            shutil.copy2(initial_image_path, dest_path)
            
            # Also copy to main generated_images folder
            main_dest_path = os.path.join("generated_images", filename)
            shutil.copy2(initial_image_path, main_dest_path)
            
            # Track this image
            self.image_to_concept[initial_image_path] = concept_id
            self.image_to_concept[dest_path] = concept_id
            self.image_to_concept[main_dest_path] = concept_id
        
        # Store concept info
        self.concepts[concept_id] = {
            'created_round': round_number,
            'initial_image': initial_image_path,
            'folder': concept_folder,
            'images': [dest_path] if os.path.exists(initial_image_path) else [],
            'last_updated': time.time(),
            'group': group
        }
        
        self.save_concept_data()
        print(f"✅ Created new concept {concept_id} for {initial_image_path}")
        return concept_id
    
    def add_image_to_concept(self, image_path: str, concept_id: str, round_number: int, group: int, image_type: str = "generated"):
        """Add a new image to an existing concept"""
        if concept_id not in self.concepts:
            print(f"❌ Concept {concept_id} not found")
            return False
        
        concept_folder = self.concepts[concept_id]['folder']
        timestamp = int(time.time())
        filename = f"stage_{round_number}_group_{group}_{timestamp}.png"
        dest_path = os.path.join(concept_folder, filename)
        
        # Ensure concept folder exists
        os.makedirs(concept_folder, exist_ok=True)
        
        # Copy image to concept folder
        if os.path.exists(image_path):
            try:
                shutil.copy2(image_path, dest_path)
                
                # Also copy to main generated_images folder
                main_dest_path = os.path.join("generated_images", filename)
                shutil.copy2(image_path, main_dest_path)
                
                # Track this image
                self.image_to_concept[image_path] = concept_id
                self.image_to_concept[dest_path] = concept_id
                self.image_to_concept[main_dest_path] = concept_id
                
                # Update concept info
                self.concepts[concept_id]['images'].append(dest_path)
                self.concepts[concept_id]['last_updated'] = time.time()
                
                self.save_concept_data()
                print(f"✅ Added image to concept {concept_id}: {dest_path}")
                return True
            except Exception as e:
                print(f"❌ Error adding image to concept: {e}")
                return False
        
        return False
    
    def get_concept_for_image(self, image_path: str) -> Optional[str]:
        """Get the concept ID for a given image"""
        return self.image_to_concept.get(image_path)
    
    def get_concept_images(self, concept_id: str) -> List[str]:
        """Get all images for a concept"""
        if concept_id in self.concepts:
            return self.concepts[concept_id]['images']
        return []
    
    def get_all_concepts(self) -> Dict:
        """Get all concept information"""
        return self.concepts
    
    def get_concept_summary(self) -> str:
        """Get a summary of all concepts"""
        if not self.concepts:
            return "No concepts created yet"
        
        summary = f"📁 Concept Summary ({len(self.concepts)} concepts):\n"
        for concept_id, info in sorted(self.concepts.items()):
            image_count = len(info['images'])
            created_round = info['created_round']
            last_updated = time.strftime('%H:%M:%S', time.localtime(info['last_updated']))
            summary += f"  • {concept_id}: {image_count} images (Round {created_round}, Updated: {last_updated})\n"
        
        return summary
    
    def export_concept_data(self) -> str:
        """Export concept data to a readable format"""
        if not self.concepts:
            return "No concepts to export"
        
        export_file = os.path.join(self.concepts_folder, "concept_export.txt")
        try:
            with open(export_file, 'w') as f:
                f.write("=== CONCEPT TRACKING EXPORT ===\n")
                f.write(f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                if self.current_session_folder:
                    f.write(f"Session Folder: {self.current_session_folder}\n")
                f.write("\n")
                
                for concept_id, info in sorted(self.concepts.items()):
                    f.write(f"CONCEPT: {concept_id}\n")
                    f.write(f"  Created: Round {info['created_round']}\n")
                    f.write(f"  Group: {info.get('group', 'Unknown')}\n")
                    f.write(f"  Images: {len(info['images'])}\n")
                    f.write(f"  Folder: {info['folder']}\n")
                    f.write("  Image List:\n")
                    for img_path in info['images']:
                        f.write(f"    - {os.path.basename(img_path)}\n")
                    f.write("\n")
            
            return f"✅ Concept data exported to {export_file}"
        except Exception as e:
            return f"❌ Export failed: {e}"

# Initialize concept tracker
concept_tracker = ConceptTracker()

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
                    
                    # Save generated image with new naming convention
                    timestamp = int(time.time())
                    current_round = game_state['current_round']
                    filename = f"stage_{current_round}_group_{group}_{timestamp}.png"
                    
                    # Save to main generated images folder first
                    main_filepath = f"generated_images/{filename}"
                    os.makedirs("generated_images", exist_ok=True)
                    image.save(main_filepath, format='PNG')
                    
                    # Also save to round-specific folder for compatibility
                    round_filepath = f"round_{current_round}_generated/{filename}"
                    os.makedirs(f"round_{current_round}_generated", exist_ok=True)
                    shutil.copy2(main_filepath, round_filepath)
                    
                    filepath = main_filepath  # Use main filepath for tracking
                    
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
        "submitted_images",
        "concepts",
        "generated_images",
        "initual_image"
    ]
    for directory in directories:
        os.makedirs(directory, exist_ok=True)
    print("✅ Game directories created")
    
    # Check if initial image folder has images
    initial_folder = "initual_image"
    if os.path.exists(initial_folder):
        image_count = len([f for f in os.listdir(initial_folder) 
                          if f.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp'))])
        if image_count == 0:
            print(f"⚠️ Warning: No images found in '{initial_folder}' folder. Please add some images to start the game.")
        else:
            print(f"✅ Found {image_count} images in '{initial_folder}' folder")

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
    
    # Sort files by name to ensure consistent ordering for numbered files
    image_files.sort()
    
    # Shuffle the images
    random.shuffle(image_files)
    print(f"✅ Loaded {len(image_files)} initial images: {[os.path.basename(f) for f in image_files]}")
    return image_files

# Get prompt images for current round
def get_prompt_images_for_round(round_number):
    """Get images from previous round to use as prompts for current round"""
    if round_number == 1:
        # Round 1: Use initial images
        return get_initial_images()
    else:
        # Round N: Use generated images from previous round
        # First try main generated_images folder
        main_folder = "generated_images"
        if os.path.exists(main_folder):
            image_files = []
            for file in os.listdir(main_folder):
                if file.lower().endswith(('.png', '.jpg', '.jpeg')):
                    # Check if this is from the previous round
                    if file.startswith(f"stage_{round_number-1}_"):
                        image_files.append(os.path.join(main_folder, file))
            
            if image_files:
                # Shuffle the images
                random.shuffle(image_files)
                print(f"✅ Loaded {len(image_files)} images from Round {round_number-1} (main folder)")
                return image_files
        
        # Fallback to round-specific folder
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
        print(f"✅ Loaded {len(image_files)} images from Round {round_number-1} (fallback)")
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
        # Start Round 1 - Create new game session
        game_state['game_status'] = 'active'
        game_state['current_round'] = 1
        game_state['current_prompt_images'] = distribute_prompt_images(1)
        game_state['submitted_count'] = 0
        game_state['total_players'] = len(user_sessions)
        
        # Create new game session folder with timestamp
        timestamp = int(time.time())
        game_state['game_session_id'] = timestamp
        session_folder = f"generated_images/session_{timestamp}"
        game_state['game_session_folder'] = session_folder
        
        # Set the session folder in concept tracker
        concept_tracker.set_session_folder(session_folder)
        
        # Create session folder within generated_images
        os.makedirs(session_folder, exist_ok=True)
        
        # Reset all user sessions
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
            user_sessions[session_id]['current_prompt'] = None
            user_sessions[session_id]['current_generation'] = None
            user_sessions[session_id]['current_prompt_image'] = None
        
        return f"🎮 Round 1 started! Session {timestamp} created. {len(game_state['current_prompt_images'])} initial images distributed to {len(user_sessions)} players"
    
    else:
        # Check if previous round is complete
        if game_state['submitted_count'] < game_state['total_players']:
            return f"⚠️ Cannot advance: Only {game_state['submitted_count']}/{game_state['total_players']} players submitted"
        
        # Advance to next round
        game_state['current_round'] += 1
        game_state['current_prompt_images'] = distribute_prompt_images(game_state['current_round'])
        game_state['submitted_count'] = 0
        
        # Reset submission status for new round
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
            user_sessions[session_id]['current_prompt'] = None
            user_sessions[session_id]['current_generation'] = None
            user_sessions[session_id]['current_prompt_image'] = None
        
        return f"🔄 Round {game_state['current_round']} started! Using images from Round {game_state['current_round']-1} as prompts"

def reset_game():
    """Reset the game to waiting state"""
    game_state['game_status'] = 'waiting'
    game_state['current_round'] = 1
    game_state['current_prompt_images'] = []
    game_state['submitted_count'] = 0
    game_state['total_players'] = 0
    game_state['game_session_id'] = None
    game_state['game_session_folder'] = None
    
    # Clear all user sessions
    user_sessions.clear()
    
    # Reset concept tracker session folder
    concept_tracker.current_session_folder = None
    
    return "🔄 Game reset to waiting state"

def get_game_stats():
    """Get current game statistics"""
    game_status = game_state['game_status']
    round_num = game_state['current_round']
    submitted = game_state['submitted_count']
    total = game_state['total_players']
    session_id = game_state.get('game_session_id')
    
    stats = f"Status: {game_status.title()}\n"
    stats += f"Round: {round_num}\n"
    stats += f"Submitted: {submitted}/{total}"
    
    if session_id:
        stats += f"\nSession: {session_id}"
    
    # Check if round is complete
    if game_status == 'active' and total > 0 and submitted >= total:
        stats += f"\n🎉 ROUND COMPLETE! Ready for next round."
    
    return stats

def check_round_completion():
    """Check if current round is complete and ready for advancement"""
    if game_state['game_status'] != 'active':
        return "Game is not active"
    
    submitted = game_state['submitted_count']
    total = game_state['total_players']
    current_round = game_state['current_round']
    
    if total == 0:
        return "No players in game"
    
    if submitted >= total:
        return f"🎉 Round {current_round} Complete! All {submitted}/{total} players submitted. Ready for next round!"
    else:
        return f"⏳ Round {current_round} in progress: {submitted}/{total} players submitted"

def get_active_players():
    """Get list of active players"""
    if not user_sessions:
        return "No players connected"
    
    players = []
    for session_id, session in user_sessions.items():
        group = session.get('group', 'Unknown')
        submitted = "✅" if session.get('has_submitted', False) else "⏳"
        concept_id = session.get('concept_id', 'None')
        players.append(f"Group {group}: {submitted} (Concept: {concept_id})")
    
    return "\n".join(players)

def get_concept_tracking_info():
    """Get concept tracking information for display"""
    summary = concept_tracker.get_concept_summary()
    
    # Add current round info
    current_round = game_state['current_round']
    summary += f"\n🎯 Current Round: {current_round}"
    
    # Add session info
    session_id = game_state.get('game_session_id')
    session_folder = game_state.get('game_session_folder')
    if session_id and session_folder:
        summary += f"\n📁 Session: {session_id} ({session_folder})"
    else:
        summary += "\n📁 Session: Not started yet"
    
    # Add active concepts info
    active_concepts = set()
    for session in user_sessions.values():
        if session.get('concept_id'):
            active_concepts.add(session['concept_id'])
    
    if active_concepts:
        summary += f"\n🔄 Active Concepts: {', '.join(sorted(active_concepts))}"
    else:
        summary += "\n🔄 No active concepts yet"
    
    return summary

def get_session_concept_history(session_id):
    """Get concept history for a specific session"""
    if not session_id or session_id not in user_sessions:
        return "Session not found"
    
    session = user_sessions[session_id]
    concept_id = session.get('concept_id')
    
    if not concept_id:
        return "No concept assigned to this session"
    
    concept_images = concept_tracker.get_concept_images(concept_id)
    if not concept_images:
        return f"Concept {concept_id} has no images"
    
    history = f"📁 Concept {concept_id} History:\n"
    for i, img_path in enumerate(concept_images, 1):
        filename = os.path.basename(img_path)
        history += f"  {i}. {filename}\n"
    
    return history

def get_session_folder_structure():
    """Get the current session folder structure"""
    session_folder = game_state.get('game_session_folder')
    if not session_folder:
        return "No active session folder"
    
    if not os.path.exists(session_folder):
        return f"Session folder not found: {session_folder}"
    
    structure = f"📁 Session Folder: {session_folder}\n\n"
    
    try:
        for root, dirs, files in os.walk(session_folder):
            level = root.replace(session_folder, '').count(os.sep)
            indent = '  ' * level
            folder_name = os.path.basename(root)
            if folder_name:
                structure += f"{indent}📂 {folder_name}/\n"
            
            sub_indent = '  ' * (level + 1)
            for file in sorted(files):
                if file.endswith('.png'):
                    structure += f"{sub_indent}🖼️ {file}\n"
        
        return structure
    except Exception as e:
        return f"Error reading folder structure: {e}"

def get_initial_image_status():
    """Get status of initial images"""
    initial_folder = "initual_image"
    if not os.path.exists(initial_folder):
        return "❌ Initial image folder not found"
    
    image_files = []
    for file in os.listdir(initial_folder):
        if file.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
            image_files.append(file)
    
    if not image_files:
        return "❌ No images found in initial image folder"
    
    # Sort files to show numbered files in order
    image_files.sort()
    
    status = f"✅ Found {len(image_files)} initial images:\n"
    for i, filename in enumerate(image_files, 1):
        status += f"  {i}. {filename}\n"
    
    return status

# Client functions
def create_session(group: int) -> str:
    """Create a new user session"""
    session_id = f"session_{group}_{int(time.time())}"
    user_sessions[session_id] = {
        'group': group,
        'has_submitted': False,
        'current_prompt': None,
        'current_generation': None,
        'concept_id': None,
        'current_prompt_image': None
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
                    # Create new concept for this initial image
                    concept_id = concept_tracker.create_new_concept(source_path, current_round, session['group'])
                    session['concept_id'] = concept_id
                    
                    session['has_submitted'] = True
                    session['submitted_image'] = source_path  # Use original path
                    game_state['submitted_count'] += 1
                    
                    return session_id, f"✅ Initial image submitted! Concept {concept_id} created. ({game_state['submitted_count']}/{game_state['total_players']} players)"
        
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
        
        # Add to existing concept based on prompt image
        prompt_image_path = session.get('current_prompt_image')
        if prompt_image_path:
            concept_id = concept_tracker.get_concept_for_image(prompt_image_path)
            if concept_id:
                concept_tracker.add_image_to_concept(dest_path, concept_id, current_round, session['group'], "generated")
                session['concept_id'] = concept_id
            else:
                print(f"⚠️ Could not find concept for prompt image: {prompt_image_path}")
        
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
        # Check if player has an initial image assigned
        if session.get('current_prompt_image'):
            return "🎨 Initial image loaded! Waiting for server to start the game... (Server needs to click 'Next Round')"
        else:
            return "⏸️ Waiting for server to start the game... (Server needs to click 'Next Round')"
    
    elif game_status == 'active':
        concept_info = ""
        if session.get('concept_id'):
            concept_info = f" (Concept: {session['concept_id']})"
        
        if session.get('has_submitted', False):
            return f"✅ Round {current_round} image submitted! Waiting for other players...{concept_info}"
        else:
            if current_round == 1:
                return "🎨 Here's your initial image! Submit it when ready."
            else:
                return f"🎨 Round {current_round}: Generate images based on the prompt image! Submit your best one.{concept_info}"
    
    return "Unknown status"

def load_prompt_image(session_id):
    """Load prompt image for current round (only called when needed)"""
    if not session_id or session_id not in user_sessions:
        return None
    
    current_round = game_state['current_round']
    game_status = game_state['game_status']
    
    # For Round 1, use the pre-distributed images from game_state
    if current_round == 1 and game_status == 'active':
        if game_state['current_prompt_images']:
            user_index = list(user_sessions.keys()).index(session_id) % len(game_state['current_prompt_images'])
            if user_index < len(game_state['current_prompt_images']):
                image_path = game_state['current_prompt_images'][user_index]
                if os.path.exists(image_path):
                    try:
                        # Store the prompt image path in the session for concept tracking
                        user_sessions[session_id]['current_prompt_image'] = image_path
                        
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
    
    # For other rounds, get images from previous round
    if current_round > 1:
        # First try main generated_images folder
        main_folder = "generated_images"
        prompt_images = []
        
        if os.path.exists(main_folder):
            for file in os.listdir(main_folder):
                if file.lower().endswith(('.png', '.jpg', '.jpeg')):
                    # Check if this is from the previous round
                    if file.startswith(f"stage_{current_round-1}_"):
                        filepath = os.path.join(main_folder, file)
                        prompt_images.append(filepath)
        
        # If no images found in main folder, try round-specific folder
        if not prompt_images:
            previous_round_folder = f"round_{current_round-1}_generated"
            if os.path.exists(previous_round_folder):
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
                    # Store the prompt image path in the session for concept tracking
                    user_sessions[session_id]['current_prompt_image'] = image_path
                    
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

def load_initial_image_for_join(session_id):
    """Load initial image when player joins (even if game not started)"""
    if not session_id or session_id not in user_sessions:
        print(f"❌ Session {session_id} not found for initial image loading")
        return None
    
    # Always load initial images for joining players
    prompt_images = get_initial_images()
    if not prompt_images:
        print("❌ No initial images available")
        return None
    
    # Distribute images to players
    player_count = len(user_sessions)
    if player_count == 0:
        print("❌ No players in session")
        return None
    
    # Get image for this user
    user_index = list(user_sessions.keys()).index(session_id) % len(prompt_images)
    if user_index < len(prompt_images):
        image_path = prompt_images[user_index]
        if os.path.exists(image_path):
            try:
                # Store the prompt image path in the session for concept tracking
                user_sessions[session_id]['current_prompt_image'] = image_path
                
                # Load image with proper error handling
                with Image.open(image_path) as img:
                    # Convert to RGB if necessary
                    if img.mode != 'RGB':
                        img = img.convert('RGB')
                    resized = resize_image_to_canvas(img)
                    print(f"✅ Loaded initial image for session {session_id}: {os.path.basename(image_path)}")
                    return resized
            except Exception as e:
                print(f"❌ Error loading initial image {image_path}: {e}")
                return None
        else:
            print(f"❌ Image file not found: {image_path}")
            return None
    else:
        print(f"❌ User index {user_index} out of range for {len(prompt_images)} images")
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
                    gr.Markdown("### Manual Refresh")
                    with gr.Row():
                        refresh_stats_btn = gr.Button("📊 Stats", variant="secondary", size="sm")
                        refresh_players_btn = gr.Button("👥 Players", variant="secondary", size="sm")
                        check_round_btn = gr.Button("✅ Check Round", variant="secondary", size="sm")
                    gr.Markdown("### Active Players")
                    players_display = gr.Textbox(label="Connected Players", value="No players connected", interactive=False, lines=5)
            
            # Concept tracking section
            gr.Markdown("### 📁 Concept Tracking")
            concept_display = gr.Textbox(label="Concept Summary", value="No concepts created yet", interactive=False, lines=8)
            with gr.Row():
                export_concept_btn = gr.Button("📤 Export Concept Data", variant="secondary")
                folder_structure_btn = gr.Button("📂 Show Folder Structure", variant="secondary")
                initial_image_btn = gr.Button("🖼️ Check Initial Images", variant="secondary")
                refresh_concepts_btn = gr.Button("🔄 Refresh", variant="secondary")
        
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
        with gr.Row():
            submit_btn = gr.Button("📤 Submit Image", variant="secondary")
            refresh_image_btn = gr.Button("🔄 Refresh Image", variant="secondary")
            check_status_btn = gr.Button("📊 Check Status", variant="secondary")
        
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
            fn=load_initial_image_for_join,
            inputs=[session_state],
            outputs=[prompt_image_display]
        )
        
        generate_btn.click(
            fn=handle_generate,
            inputs=[prompt_input, group_selector, session_state],
            outputs=[session_state, current_generation_id, generation_status]
        )
        
        # Manual generation status check - no automatic polling
        # Users can check status manually by clicking generate again or using refresh
        
        # Manual game status update - no automatic refreshing
        # Users can check status manually by clicking refresh
        
        submit_btn.click(
            fn=handle_submit,
            inputs=[session_state, current_generation_id],
            outputs=[session_state, game_status]
        )
        
        # Manual refresh button - tries both functions
        def refresh_image_manual(session_id):
            """Manually refresh image display"""
            if not session_id:
                return None
            
            # Try loading prompt image first (for active games)
            result = load_prompt_image(session_id)
            if result is not None:
                return result
            
            # If that fails, try loading initial image (for waiting games)
            return load_initial_image_for_join(session_id)
        
        refresh_image_btn.click(
            fn=refresh_image_manual,
            inputs=[session_state],
            outputs=[prompt_image_display]
        )
        
        # Manual status check button
        def check_status_manual(session_id, generation_id):
            """Manually check generation status and game status"""
            if not session_id:
                return None, "No session"
            
            # Check generation status if there's a generation ID
            if generation_id:
                image, status_msg = poll_generation_status(generation_id)
                if image is not None:
                    return image, status_msg
            
            # Update game status
            game_status_msg = update_game_status(session_id)
            return None, game_status_msg
        
        check_status_btn.click(
            fn=check_status_manual,
            inputs=[session_state, current_generation_id],
            outputs=[generated_image_display, generation_status]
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
            fn=get_concept_tracking_info,
            outputs=[concept_display]
        )
        
        # Add manual refresh buttons for server
        refresh_stats_btn = gr.Button("📊 Refresh Stats", variant="secondary", size="sm")
        refresh_players_btn = gr.Button("👥 Refresh Players", variant="secondary", size="sm")
        refresh_concepts_btn = gr.Button("📁 Refresh Concepts", variant="secondary", size="sm")
        
        reset_btn.click(
            fn=reset_game,
            outputs=[stage_info]
        ).then(
            fn=get_game_stats,
            outputs=[stats_display]
        ).then(
            fn=get_active_players,
            outputs=[players_display]
        ).then(
            fn=get_concept_tracking_info,
            outputs=[concept_display]
        )
        
        export_concept_btn.click(
            fn=concept_tracker.export_concept_data,
            outputs=[concept_display]
        )
        
        folder_structure_btn.click(
            fn=get_session_folder_structure,
            outputs=[concept_display]
        )
        
        initial_image_btn.click(
            fn=get_initial_image_status,
            outputs=[concept_display]
        )
        
        # Manual refresh button event handlers
        refresh_stats_btn.click(
            fn=get_game_stats,
            outputs=[stats_display]
        )
        
        refresh_players_btn.click(
            fn=get_active_players,
            outputs=[players_display]
        )
        
        refresh_concepts_btn.click(
            fn=get_concept_tracking_info,
            outputs=[concept_display]
        )
        
        check_round_btn.click(
            fn=check_round_completion,
            outputs=[stage_info]
        )
        
        # Manual updates only - no automatic refreshing
        # Server can manually refresh stats using the buttons
        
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
