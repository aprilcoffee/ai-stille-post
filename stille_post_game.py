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
    'current_round': 0,  # 0 = initial stage, 1+ = game rounds
    'game_status': 'initial',  # initial, waiting, active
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
        self.concepts_folder = None
        self.current_session_folder = None
        # Don't load concept data during initialization since concepts_folder is None
    
    def set_session_folder(self, session_folder):
        """Set the current game session folder"""
        self.current_session_folder = session_folder
        self.concepts_folder = f"{session_folder}/concepts"
        os.makedirs(session_folder, exist_ok=True)
        os.makedirs(self.concepts_folder, exist_ok=True)
        print(f"✅ Set session folder: {session_folder}")
        # Load concept data after setting the folder
        self.load_concept_data()
    
    def load_concept_data(self):
        """Load existing concept tracking data from file"""
        if self.concepts_folder is None:
            print("ℹ️ No concepts folder set yet, skipping concept data load")
            return
            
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
        else:
            print("ℹ️ No existing concept data found, starting fresh")
    
    def save_concept_data(self):
        """Save concept tracking data to file"""
        if self.concepts_folder is None:
            print("ℹ️ No concepts folder set yet, skipping concept data save")
            return
            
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
        elif self.concepts_folder:
            concept_folder = os.path.join(self.concepts_folder, concept_id)
        else:
            print("❌ No session folder or concepts folder set")
            return None
        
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
                
                # Also copy to main generated_images folder if it exists
                if current_session_image_folder:
                    main_dest_path = os.path.join(f"{current_session_image_folder}/generated_images", filename)
                    os.makedirs(f"{current_session_image_folder}/generated_images", exist_ok=True)
                    shutil.copy2(image_path, main_dest_path)
                else:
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
        
        if self.concepts_folder is None:
            return "❌ No concepts folder set, cannot export"
        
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
                    main_filepath = f"{current_session_image_folder}/generated_images/{filename}"
                    os.makedirs(f"{current_session_image_folder}/generated_images", exist_ok=True)
                    image.save(main_filepath, format='PNG')
                    
                    # Also save to round-specific folder for compatibility
                    round_filepath = f"{current_session_image_folder}/round_{current_round}_generated/{filename}"
                    os.makedirs(f"{current_session_image_folder}/round_{current_round}_generated", exist_ok=True)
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
    # Create main image folder with timestamp
    timestamp = int(time.time())
    main_image_folder = f"image/session_{timestamp}"
    
    # Create all subdirectories within the main image folder
    directories = [
        main_image_folder,
        f"{main_image_folder}/initial_generation",  # Free generation before game starts
        f"{main_image_folder}/round_1_generated",
        f"{main_image_folder}/round_2_generated", 
        f"{main_image_folder}/round_3_generated",
        f"{main_image_folder}/round_4_generated",
        f"{main_image_folder}/round_5_generated",
        f"{main_image_folder}/submitted_images",
        f"{main_image_folder}/concepts",
        f"{main_image_folder}/generated_images"
    ]
    
    for directory in directories:
        os.makedirs(directory, exist_ok=True)
    
    print(f"✅ Game directories created in {main_image_folder}")
    
    # Store the main image folder path globally
    global current_session_image_folder
    current_session_image_folder = main_image_folder
    
    return main_image_folder

# Global variable to store current session image folder
current_session_image_folder = None

# Load initial images for Round 1 (DEPRECATED - now using initial_generation)
def get_initial_images():
    """Load and shuffle initial images from initial_generation folder"""
    global current_session_image_folder
    
    if current_session_image_folder is None:
        print("❌ No session image folder initialized")
        return []
    
    initial_folder = f"{current_session_image_folder}/initial_generation"
    if not os.path.exists(initial_folder):
        print(f"❌ Initial generation folder '{initial_folder}' not found")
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

def get_placeholder_image():
    """Get the placeholder image from root initual_image folder"""
    placeholder_path = "initual_image/black.jpg"
    if os.path.exists(placeholder_path):
        try:
            with Image.open(placeholder_path) as img:
                if img.mode != 'RGB':
                    img = img.convert('RGB')
                return img
        except Exception as e:
            print(f"❌ Error loading placeholder image: {e}")
            return None
    else:
        print(f"❌ Placeholder image not found: {placeholder_path}")
        return None

# Get prompt images for current round
def get_prompt_images_for_round(round_number):
    """Get images from previous round to use as prompts for current round"""
    global current_session_image_folder
    
    if current_session_image_folder is None:
        print("❌ No session image folder initialized")
        return []
    
    if round_number == 1:
        # Round 1: Use submitted initial images from initial_generation folder
        initial_generation_folder = f"{current_session_image_folder}/initial_generation"
        if os.path.exists(initial_generation_folder):
            submitted_images = []
            for file in os.listdir(initial_generation_folder):
                if file.lower().endswith(('.png', '.jpg', '.jpeg')):
                    filepath = os.path.join(initial_generation_folder, file)
                    submitted_images.append(filepath)
            
            if submitted_images:
                # Sort for consistent ordering
                submitted_images = sorted(submitted_images)
                print(f"✅ Loaded {len(submitted_images)} submitted initial images for Round 1")
                return submitted_images
            else:
                print(f"❌ No submitted initial images found in '{initial_generation_folder}'")
                return []
        else:
            print(f"❌ Initial generation folder '{initial_generation_folder}' not found")
            return []
    else:
        # Round N: Use generated images from previous round
        # First try main generated_images folder
        main_folder = f"{current_session_image_folder}/generated_images"
        if os.path.exists(main_folder):
            image_files = []
            for file in os.listdir(main_folder):
                if file.lower().endswith(('.png', '.jpg', '.jpeg')):
                    # Check if this is from the previous round
                    if file.startswith(f"stage_{round_number-1}_"):
                        image_files.append(os.path.join(main_folder, file))
            
            if image_files:
                # Sort for consistent ordering
                image_files = sorted(image_files)
                print(f"✅ Loaded {len(image_files)} images from Round {round_number-1} (main folder)")
                return image_files
        
        # Fallback to round-specific folder
        previous_round_folder = f"{current_session_image_folder}/round_{round_number-1}_generated"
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
        
        # Sort for consistent ordering
        image_files = sorted(image_files)
        print(f"✅ Loaded {len(image_files)} images from Round {round_number-1} (fallback)")
        return image_files

# Distribute prompt images to players with rotation
def distribute_prompt_images(round_number):
    """Distribute prompt images to players for current round with rotation"""
    prompt_images = get_prompt_images_for_round(round_number)
    if not prompt_images:
        return []
    
    # Get the list of active players (sorted by session_id for consistency)
    active_players = sorted(user_sessions.keys())
    num_players = len(active_players)
    
    if num_players == 0:
        return prompt_images  # Return as-is if no players
    
    # Handle case where we have more images than players (cycle through images)
    if len(prompt_images) > num_players:
        # Use only the first num_players images
        prompt_images = prompt_images[:num_players]
    elif len(prompt_images) < num_players:
        # Cycle through available images if we have fewer images than players
        while len(prompt_images) < num_players:
            prompt_images.extend(prompt_images[:min(len(prompt_images), num_players - len(prompt_images))])
        prompt_images = prompt_images[:num_players]
    
    # Create a rotation mapping
    # For round N, rotate by N positions (so each round gets different rotation)
    # Cap rotation at 7 positions maximum for variety
    max_rotation = min(7, num_players)
    rotation_offset = round_number % max_rotation
    if rotation_offset == 0 and num_players > 1:
        rotation_offset = 1  # Ensure we always rotate if possible
    
    # Create rotated list
    rotated_images = prompt_images[rotation_offset:] + prompt_images[:rotation_offset]
    
    # Map players to their rotated images for concept tracking
    player_image_mapping = {}
    for i, player_id in enumerate(active_players):
        if i < len(rotated_images):
            player_image_mapping[player_id] = rotated_images[i]
    
    # Store the mapping for concept tracking
    game_state['player_image_mapping'] = player_image_mapping
    
    print(f"🔄 Round {round_number}: Rotated images by {rotation_offset} positions (max: {max_rotation})")
    print(f"   Players: {num_players}, Images: {len(prompt_images)}")
    print(f"   Original order: {[os.path.basename(img) for img in prompt_images]}")
    print(f"   Rotated order:  {[os.path.basename(img) for img in rotated_images]}")
    print(f"   Player mapping: {[(player_id, os.path.basename(img)) for player_id, img in player_image_mapping.items()]}")
    
    return rotated_images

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
    
    if game_state['game_status'] == 'initial':
        # Check if all players have submitted their initial images
        player_count = len(user_sessions)
        if player_count == 0:
            return "❌ No players connected. Please have players join before starting the game."
        
        if game_state['submitted_count'] < player_count:
            return f"⚠️ Cannot start game: Only {game_state['submitted_count']}/{player_count} players have submitted their initial images."
        
        # Warn if only 1 player (rotation will repeat)
        if player_count == 1:
            print("⚠️ Only 1 player - rotation will repeat the same image")
        
        # Start Round 1 - Use submitted initial images as prompts
        game_state['game_status'] = 'active'
        game_state['current_round'] = 1
        game_state['total_players'] = len(user_sessions)
        
        # Get submitted initial images to use as prompts for Round 1 with rotation
        game_state['current_prompt_images'] = distribute_prompt_images(1)
        if not game_state['current_prompt_images']:
            return "❌ No submitted initial images found. Players must submit images first."
        
        print(f"✅ Using {len(game_state['current_prompt_images'])} submitted initial images as Round 1 prompts with rotation")
        
        # Create new game session folder with timestamp
        timestamp = int(time.time())
        game_state['game_session_id'] = timestamp
        session_folder = f"{current_session_image_folder}/session_{timestamp}"
        game_state['game_session_folder'] = session_folder
        
        # Set the session folder in concept tracker
        concept_tracker.set_session_folder(session_folder)
        
        # Create session folder within the main image folder
        os.makedirs(session_folder, exist_ok=True)
        
        # Reset submission status for Round 1
        for session_id in user_sessions:
            user_sessions[session_id]['has_submitted'] = False
            user_sessions[session_id]['current_prompt'] = None
            user_sessions[session_id]['current_generation'] = None
            user_sessions[session_id]['current_prompt_image'] = None
        
        return f"🎮 Round 1 started! Using {len(game_state['current_prompt_images'])} submitted initial images as prompts. Images will appear automatically."
    
    elif game_state['game_status'] == 'active':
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
        
        return f"🔄 Round {game_state['current_round']} started! Using images from Round {game_state['current_round']-1} as prompts. Images will appear automatically."
    
    else:
        return "❌ Game is not in a valid state to advance."

def reset_game():
    """Reset the game to initial state"""
    game_state['game_status'] = 'initial'
    game_state['current_round'] = 0
    game_state['current_prompt_images'] = []
    game_state['submitted_count'] = 0
    game_state['total_players'] = 0
    game_state['game_session_id'] = None
    game_state['game_session_folder'] = None
    
    # Clear all user sessions
    user_sessions.clear()
    
    # Reset concept tracker session folder
    concept_tracker.current_session_folder = None
    
    return "🔄 Game reset to initial stage"

def get_game_stats():
    """Get current game statistics"""
    game_status = game_state['game_status']
    round_num = game_state['current_round']
    submitted = game_state['submitted_count']
    total = game_state['total_players']
    session_id = game_state.get('game_session_id')
    
    stats = f"Status: {game_status.title()}\n"
    
    if game_status == 'initial':
        total_players = len(user_sessions)
        stats += f"Initial Stage\n"
        stats += f"Submitted: {submitted}/{total_players}"
        if total_players > 0 and submitted >= total_players:
            stats += f"\n🎉 INITIAL STAGE COMPLETE! Ready to start Round 1."
    else:
        stats += f"Round: {round_num}\n"
        stats += f"Submitted: {submitted}/{total}"
        
        if session_id:
            stats += f"\nSession: {session_id}"
        
        # Check if round is complete
        if game_status == 'active' and total > 0 and submitted >= total:
            stats += f"\n🎉 ROUND COMPLETE! Ready for next round."
    
    return stats

def get_current_stage_info():
    """Get current stage information for display"""
    game_status = game_state['game_status']
    
    if game_status == 'initial':
        submitted = game_state['submitted_count']
        total_players = len(user_sessions)
        
        if total_players == 0:
            return "🎨 Initial Stage: Waiting for players to join..."
        elif submitted >= total_players:
            return f"🎉 Initial Stage Complete! All {submitted}/{total_players} players submitted. Ready to start Round 1!"
        else:
            return f"🎨 Initial Stage: {submitted}/{total_players} players submitted"
    
    elif game_status == 'active':
        submitted = game_state['submitted_count']
        total = game_state['total_players']
        current_round = game_state['current_round']
        
        if total == 0:
            return "No players in game"
        
        if submitted >= total:
            return f"🎉 Round {current_round} Complete! All {submitted}/{total} players submitted. Ready for next round!"
        else:
            return f"🎮 Round {current_round}: {submitted}/{total} players submitted"
    
    else:
        return "Game is not in a valid state"

def check_round_completion():
    """Check if current round is complete and ready for advancement"""
    game_status = game_state['game_status']
    
    if game_status == 'initial':
        submitted = game_state['submitted_count']
        total_players = len(user_sessions)
        
        if total_players == 0:
            return "No players in game"
        
        if submitted >= total_players:
            return f"🎉 Initial Stage Complete! All {submitted}/{total_players} players submitted. Ready to start Round 1!"
        else:
            return f"⏳ Initial Stage in progress: {submitted}/{total_players} players submitted"
    
    elif game_status == 'active':
        submitted = game_state['submitted_count']
        total = game_state['total_players']
        current_round = game_state['current_round']
        
        if total == 0:
            return "No players in game"
        
        if submitted >= total:
            return f"🎉 Round {current_round} Complete! All {submitted}/{total} players submitted. Ready for next round!"
        else:
            return f"⏳ Round {current_round} in progress: {submitted}/{total} players submitted"
    
    else:
        return "Game is not in a valid state"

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

def load_last_generated_image(session_id):
    """Load the last generated image for a session"""
    if not session_id or session_id not in user_sessions:
        return None
    
    session = user_sessions[session_id]
    generation_id = session.get('current_generation')
    
    if generation_id:
        status = generation_manager.get_generation_status(generation_id)
        if status['status'] == 'completed':
            image = status.get('image')
            if image:
                # Ensure the image is in the right format for display
                if image.mode != 'RGB':
                    image = image.convert('RGB')
                return image
    
    return None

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
    global current_session_image_folder
    
    if current_session_image_folder is None:
        return "❌ No session image folder initialized"
    
    initial_folder = f"{current_session_image_folder}/initial_generation"
    if not os.path.exists(initial_folder):
        return f"❌ Initial generation folder not found: {initial_folder}"
    
    image_files = []
    for file in os.listdir(initial_folder):
        if file.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
            image_files.append(file)
    
    if not image_files:
        return f"❌ No images found in initial generation folder: {initial_folder}"
    
    # Sort files to show numbered files in order
    image_files.sort()
    
    status = f"✅ Found {len(image_files)} submitted initial images in {initial_folder}:\n"
    for i, filename in enumerate(image_files, 1):
        status += f"  {i}. {filename}\n"
    
    return status

def refresh_all_prompt_images():
    """Refresh prompt images for all active players"""
    if not user_sessions:
        return "No active players to refresh"
    
    refreshed_count = 0
    for session_id in user_sessions:
        # Try to load prompt image for each session
        image = load_prompt_image(session_id)
        if image is not None:
            refreshed_count += 1
    
    return f"✅ Refreshed prompt images for {refreshed_count}/{len(user_sessions)} players"

def validate_player_image_count():
    """Validate that the number of players matches the number of submitted initial images"""
    global current_session_image_folder
    
    if current_session_image_folder is None:
        return "❌ No session image folder initialized"
    
    initial_folder = f"{current_session_image_folder}/initial_generation"
    if not os.path.exists(initial_folder):
        return f"❌ Initial generation folder not found: {initial_folder}"
    
    # Count submitted initial images
    image_files = []
    for file in os.listdir(initial_folder):
        if file.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
            image_files.append(file)
    
    player_count = len(user_sessions)
    image_count = len(image_files)
    
    if player_count == 0:
        return f"ℹ️ No players connected. Found {image_count} submitted initial images."
    
    if player_count == image_count:
        return f"✅ Perfect match! {player_count} players and {image_count} submitted initial images."
    elif player_count < image_count:
        return f"⚠️ More images than players: {player_count} players, {image_count} images. Some images won't be used."
    else:
        return f"ℹ️ Fewer images than players: {player_count} players, {image_count} images. Images will be cycled/repeated as needed."

def validate_game_flow():
    """Validate the current game flow and identify any issues"""
    game_status = game_state['game_status']
    current_round = game_state['current_round']
    
    issues = []
    
    # Check minimum players (any number is fine, even 1 for testing)
    if len(user_sessions) == 0:
        issues.append("ℹ️ No players connected yet")
    elif len(user_sessions) == 1:
        issues.append("ℹ️ Only 1 player - rotation will repeat the same image")
    
    # Check initial stage
    if game_status == 'initial':
        submitted_count = game_state['submitted_count']
        total_players = len(user_sessions)
        if submitted_count > total_players:
            issues.append(f"❌ Submitted count ({submitted_count}) exceeds player count ({total_players})")
        elif submitted_count == total_players and total_players > 0:
            issues.append("✅ Initial stage complete - ready to start Round 1")
    
    # Check active game
    elif game_status == 'active':
        if current_round < 1:
            issues.append("❌ Invalid round number for active game")
        else:
            submitted_count = game_state['submitted_count']
            total_players = game_state['total_players']
            if submitted_count > total_players:
                issues.append(f"❌ Submitted count ({submitted_count}) exceeds total players ({total_players})")
            elif submitted_count == total_players and total_players > 0:
                issues.append(f"✅ Round {current_round} complete - ready for next round")
    
    # Check folder structure
    if current_session_image_folder and not os.path.exists(current_session_image_folder):
        issues.append(f"❌ Session folder missing: {current_session_image_folder}")
    
    # Add rotation info
    player_count = len(user_sessions)
    if player_count > 0:
        max_rotation = min(7, player_count)
        issues.append(f"🔄 Rotation: Max {max_rotation} positions (capped at 7)")
        if player_count <= 7:
            issues.append(f"   All {player_count} players will get different rotations")
        else:
            issues.append(f"   With {player_count} players, rotation cycles through 7 positions")
    
    if not issues:
        return "✅ Game flow validation passed"
    else:
        return "\n".join(issues)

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
    if game_state['game_status'] not in ['initial', 'active']:
        return session_id, None, "Game is not ready. Please wait for the server to start the game."
    
    if not prompt.strip():
        return session_id, None, "Please enter a prompt."
    
    if session_id not in user_sessions:
        return session_id, None, "Session expired. Please select a group again."
    
    # Allow generation during initial stage, but check submission status during active game
    if game_state['game_status'] == 'active' and user_sessions[session_id].get('has_submitted', False):
        return session_id, None, "You have already submitted an image for this round."
    
    if generation_manager.sd_pipeline is None:
        return session_id, None, "Model not loaded. Please restart the server."
    
    # Store the prompt for later reference
    user_sessions[session_id]['current_prompt'] = prompt
    
    generation_id = generation_manager.start_generation(session_id, prompt, group)
    user_sessions[session_id]['current_generation'] = generation_id
    
    # Check if generation is already complete (for quick responses)
    status = generation_manager.get_generation_status(generation_id)
    if status['status'] == 'completed':
        return session_id, generation_id, f"✅ Generation completed! Click Submit when ready."
    elif status['status'] == 'failed':
        return session_id, generation_id, f"❌ Generation failed: {status.get('error', 'Unknown error')}"
    else:
        return session_id, generation_id, f"🚀 Started generating new image for Group {group}..."

def handle_submit(session_id, generation_id):
    """Handle image submission"""
    if game_state['game_status'] not in ['initial', 'active']:
        return session_id, "Game is not ready. Please wait for the server to start the game."
    
    if not session_id or session_id not in user_sessions:
        return session_id, "Session expired. Please select a group again."
    
    session = user_sessions[session_id]
    current_round = game_state['current_round']
    
    if current_round == 0:
        # Submit initial generated image (Initial stage)
        if not generation_id:
            return session_id, "❌ No generation in progress"
        
        status = generation_manager.get_generation_status(generation_id)
        if status['status'] != 'completed':
            return session_id, f"❌ Generation not complete: {status['status']}"
        
        # Move generated image to initial_generation folder
        source_path = status['filepath']
        timestamp = int(time.time())
        filename = f"initial_{session['group']}_{session_id}_{timestamp}.png"
        dest_path = f"{current_session_image_folder}/initial_generation/{filename}"
        
        # Ensure directory exists
        os.makedirs(f"{current_session_image_folder}/initial_generation", exist_ok=True)
        
        # Copy with proper handling
        shutil.copy2(source_path, dest_path)
        
        # Create new concept for this initial image
        concept_id = concept_tracker.create_new_concept(dest_path, 0, session['group'])
        session['concept_id'] = concept_id
        
        session['has_submitted'] = True
        session['submitted_image'] = dest_path
        game_state['submitted_count'] += 1
        
        return session_id, f"✅ Initial image submitted! Concept {concept_id} created. ({game_state['submitted_count']}/{len(user_sessions)} players)"
    
    elif current_round == 1:
        # Submit generated image for Round 1 (based on rotated initial images)
        if user_sessions[session_id].get('has_submitted', False):
            return session_id, "You have already submitted an image for this round. Wait for next round."
        
        if not generation_id:
            return session_id, "❌ No generation in progress"
        
        status = generation_manager.get_generation_status(generation_id)
        if status['status'] != 'completed':
            return session_id, f"❌ Generation not complete: {status['status']}"
        
        # Move generated image to round_1_generated folder
        source_path = status['filepath']
        timestamp = int(time.time())
        filename = f"stage_{current_round}_group_{session['group']}_{timestamp}.png"
        dest_path = f"{current_session_image_folder}/round_{current_round}_generated/{filename}"
        
        # Ensure directory exists
        os.makedirs(f"{current_session_image_folder}/round_{current_round}_generated", exist_ok=True)
        
        # Copy with proper handling
        shutil.copy2(source_path, dest_path)
        
        # Get the concept ID from the prompt image (rotated initial image)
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
        
        return session_id, f"✅ Round 1 image submitted! ({game_state['submitted_count']}/{game_state['total_players']} players)"
    
    else:
        # Submit generated image (Round N)
        if user_sessions[session_id].get('has_submitted', False):
            return session_id, "You have already submitted an image for this round. Wait for next round."
        
        if not generation_id:
            return session_id, "❌ No generation in progress"
        
        status = generation_manager.get_generation_status(generation_id)
        if status['status'] != 'completed':
            return session_id, f"❌ Generation not complete: {status['status']}"
        
        # Move generated image to submitted_images folder
        source_path = status['filepath']
        timestamp = int(time.time())
        filename = f"generated_{session['group']}_{session_id}_{timestamp}.png"
        dest_path = f"{current_session_image_folder}/submitted_images/{filename}"
        
        # Ensure directory exists
        os.makedirs(f"{current_session_image_folder}/submitted_images", exist_ok=True)
        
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
        # Return the PIL image object directly for Gradio to display
        image = status.get('image')
        if image:
            # Ensure the image is in the right format for display
            if image.mode != 'RGB':
                image = image.convert('RGB')
            return image, "✅ Generation completed! Click Submit when ready."
        else:
            return None, "❌ Generated image not found"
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
    
    if game_status == 'initial':
        # Initial stage: players can generate freely
        if session.get('has_submitted', False):
            return "✅ Initial image submitted! Waiting for other players to submit..."
        else:
            return "🎨 Initial Stage: Generate any image you like! Submit your best one when ready."
    
    elif game_status == 'active':
        concept_info = ""
        if session.get('concept_id'):
            concept_info = f" (Concept: {session['concept_id']})"
        
        if session.get('has_submitted', False):
            return f"✅ Round {current_round} image submitted! Waiting for other players...{concept_info}"
        else:
            if current_round == 1:
                return "🎨 Here's your prompt image! Generate a new image based on it and submit when ready."
            else:
                return f"🎨 Round {current_round}: Generate images based on the prompt image! Submit your best one.{concept_info}"
    
    return "Unknown status"

def load_prompt_image(session_id):
    """Load prompt image for current round (only called when needed)"""
    if not session_id or session_id not in user_sessions:
        return None
    
    current_round = game_state['current_round']
    game_status = game_state['game_status']
    
    # For Round 1, use the pre-distributed images from game_state with rotation
    if current_round == 1 and game_status == 'active':
        if game_state['current_prompt_images']:
            # Use the player-image mapping from rotation
            player_image_mapping = game_state.get('player_image_mapping', {})
            if session_id in player_image_mapping:
                image_path = player_image_mapping[session_id]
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
            else:
                # Fallback to old method if mapping not available
                user_index = list(user_sessions.keys()).index(session_id) % len(game_state['current_prompt_images'])
                if user_index < len(game_state['current_prompt_images']):
                    image_path = game_state['current_prompt_images'][user_index]
                    if os.path.exists(image_path):
                        try:
                            user_sessions[session_id]['current_prompt_image'] = image_path
                            with Image.open(image_path) as img:
                                if img.mode != 'RGB':
                                    img = img.convert('RGB')
                                return resize_image_to_canvas(img)
                        except Exception as e:
                            print(f"Error loading prompt image {image_path}: {e}")
                            return None
        return None
    
    # For other rounds, get images from previous round with rotation
    if current_round > 1:
        # First try main generated_images folder
        main_folder = f"{current_session_image_folder}/generated_images"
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
            previous_round_folder = f"{current_session_image_folder}/round_{current_round-1}_generated"
            if os.path.exists(previous_round_folder):
                for file in os.listdir(previous_round_folder):
                    if file.lower().endswith(('.png', '.jpg', '.jpeg')):
                        filepath = os.path.join(previous_round_folder, file)
                        prompt_images.append(filepath)
        
        if not prompt_images:
            return None
        
        # Sort for consistent ordering before rotation
        prompt_images = sorted(prompt_images)
        
        # Use rotation mapping if available
        player_image_mapping = game_state.get('player_image_mapping', {})
        if session_id in player_image_mapping:
            image_path = player_image_mapping[session_id]
            if os.path.exists(image_path):
                try:
                    user_sessions[session_id]['current_prompt_image'] = image_path
                    with Image.open(image_path) as img:
                        if img.mode != 'RGB':
                            img = img.convert('RGB')
                        return resize_image_to_canvas(img)
                except Exception as e:
                    print(f"Error loading prompt image {image_path}: {e}")
                    return None
        
        # Fallback to old method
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
    """Load placeholder image when player joins (before game starts)"""
    if not session_id or session_id not in user_sessions:
        print(f"❌ Session {session_id} not found for initial image loading")
        return None
    
    # Load placeholder image from root initual_image folder
    placeholder_image = get_placeholder_image()
    if placeholder_image:
        resized = resize_image_to_canvas(placeholder_image)
        print(f"✅ Loaded placeholder image for session {session_id}")
        return resized
    else:
        print("❌ Could not load placeholder image")
        return None

# Create Gradio interface
def create_interface():
    # Create directories and get the main image folder
    main_image_folder = create_game_directories()
    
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
                    stage_info = gr.Textbox(label="Current Round", value="🎨 Initial Stage: Waiting for players to join...", interactive=False)
                    advance_btn = gr.Button("🚀 Next Round", variant="primary", size="lg")
                    gr.Markdown("### Game Statistics")
                    stats_display = gr.Textbox(label="Statistics", value="No active sessions", interactive=False, lines=3)
                with gr.Column(scale=1):
                    gr.Markdown("### Quick Actions")
                    reset_btn = gr.Button("🔄 Reset Game", variant="secondary", size="lg")
                    check_round_btn = gr.Button("✅ Check Round", variant="secondary", size="sm")
                    refresh_prompts_btn = gr.Button("🖼️ Refresh Prompts", variant="secondary", size="sm")
                    validate_count_btn = gr.Button("🔢 Validate Count", variant="secondary", size="sm")
                    validate_flow_btn = gr.Button("🔍 Validate Flow", variant="secondary", size="sm")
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
        
        # 1. Join Game section
        gr.Markdown("### 1. Join Game")
        with gr.Row():
            group_selector = gr.Slider(minimum=0, maximum=10, value=0, step=1, label="Select your group number")
            join_btn = gr.Button("🎯 Join Game", variant="primary")
            session_state = gr.State("")
        
        # 2. Game Status section
        gr.Markdown("### 2. Game Status")
        game_status = gr.Textbox(
            label="Game Status",
            interactive=False,
            value="Select a group to begin",
            lines=2
        )
        
        # 3. Prompt Image section
        gr.Markdown("### 3. Prompt Image")
        prompt_image_display = gr.Image(label="Prompt/Initial Image", type="pil", height=280, width=280)
        
        # 4. Generate Status and Image Generation section
        gr.Markdown("### 4. Generate Image")
        with gr.Row():
            with gr.Column(scale=1):
                # 4-1. Generate Image (text box input)
                prompt_input = gr.Textbox(label="Describe your image", placeholder="A serene landscape with mountains and a lake...", lines=3)
                # 4-2. Generate image button
                generate_btn = gr.Button("🚀 Generate Image", variant="primary")
                current_generation_id = gr.State("")
            with gr.Column(scale=1):
                # 4-3. Generate status
                generation_status = gr.Textbox(
                    label="Generation Status",
                    interactive=False,
                    value="",
                    lines=1
                )
                # 4-4. Generated image
                generated_image_display = gr.Image(label="Generated Image", type="pil", height=280, width=280)
        
        # 5. Action Buttons section
        gr.Markdown("### 5. Actions")
        with gr.Row():
            submit_btn = gr.Button("📤 Submit Image", variant="secondary")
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
        ).then(
            fn=load_last_generated_image,
            inputs=[session_state],
            outputs=[generated_image_display]
        )
        
        # Auto-poll for generation status - Keep this for generated images
        timer = gr.Timer(3.0)  # Check every 3 seconds
        timer.tick(
            fn=poll_generation_status,
            inputs=[current_generation_id],
            outputs=[generated_image_display, generation_status]
        )
        
        # Auto-update game status and prompt images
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
        
        # Simple status check button
        def check_status_manual(session_id, generation_id):
            """Manually check generation status and game status"""
            if not session_id:
                return None, "No session"
            
            # Check generation status if there's a generation ID
            if generation_id:
                image, status_msg = poll_generation_status(generation_id)
                if image is not None:
                    return image, status_msg
                else:
                    return None, status_msg
            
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
            fn=get_current_stage_info,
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
            fn=get_current_stage_info,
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
        

        
        check_round_btn.click(
            fn=get_current_stage_info,
            outputs=[stage_info]
        )
        
        refresh_prompts_btn.click(
            fn=refresh_all_prompt_images,
            outputs=[stage_info]
        )
        
        validate_count_btn.click(
            fn=validate_player_image_count,
            outputs=[stage_info]
        )
        
        validate_flow_btn.click(
            fn=validate_game_flow,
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
