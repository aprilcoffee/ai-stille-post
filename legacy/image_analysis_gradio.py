import gradio as gr
from PIL import Image
import requests 
from transformers import CLIPProcessor, CLIPModel
import os
import torch
import matplotlib.pyplot as plt
import numpy as np

# Load CLIP model
print("Loading CLIP model...")
model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32")
processor = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
print("CLIP model loaded successfully!")

def analyze_image_with_text(image, text_prompt):
    """Analyze image with text using CLIP model"""
    try:
        if image is None:
            return "❌ Please upload an image first.", None
        
        if not text_prompt.strip():
            return "❌ Please enter a text prompt.", None
        
        # Convert image to RGB if needed
        if image.mode != 'RGB':
            image = image.convert("RGB")
        
        # Split by commas and clean up each keyword
        keywords = [kw.strip() for kw in text_prompt.split(',') if kw.strip()]
        
        if not keywords:
            return "❌ No valid keywords found. Please enter keywords separated by commas.", None
        
        # Collect all scores first
        scores = []
        valid_keywords = []
        
        for keyword in keywords:
            try:
                # Process image and text with CLIP
                inputs = processor(text=[keyword], images=image, return_tensors="pt", padding=True)
                outputs = model(**inputs)
                similarity_score = outputs.logits_per_image.item()
                
                scores.append(similarity_score)
                valid_keywords.append(keyword)
                
            except Exception as e:
                print(f"Error analyzing keyword '{keyword}': {e}")
                continue
        
        if not scores:
            return "❌ No valid keywords could be analyzed.", None
        
        # Convert to numpy array for softmax
        scores_array = np.array(scores)
        
        # Apply softmax to get probabilities
        softmax_scores = torch.nn.functional.softmax(torch.tensor(scores_array), dim=0).numpy()
        
        # Create comparison graph
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))
        
        # Original scores bar chart
        bars1 = ax1.bar(range(len(valid_keywords)), scores_array, 
                       color=['#ff6b6b' if s < 0 else '#4ecdc4' if s < 5 else '#45b7d1' for s in scores_array])
        ax1.set_title('Original CLIP Scores', fontsize=14, fontweight='bold')
        ax1.set_xlabel('Keywords')
        ax1.set_ylabel('Score')
        ax1.set_xticks(range(len(valid_keywords)))
        ax1.set_xticklabels(valid_keywords, rotation=45, ha='right')
        ax1.grid(True, alpha=0.3)
        
        # Add value labels on bars
        for i, (bar, score) in enumerate(zip(bars1, scores_array)):
            height = bar.get_height()
            ax1.text(bar.get_x() + bar.get_width()/2., height + 0.1,
                    f'{score:.2f}', ha='center', va='bottom', fontweight='bold')
        
        # Softmax probabilities bar chart
        bars2 = ax2.bar(range(len(valid_keywords)), softmax_scores * 100, 
                       color=['#ff6b6b' if s < 0.1 else '#4ecdc4' if s < 0.3 else '#45b7d1' for s in softmax_scores])
        ax2.set_title('Softmax Probabilities (%)', fontsize=14, fontweight='bold')
        ax2.set_xlabel('Keywords')
        ax2.set_ylabel('Probability (%)')
        ax2.set_xticks(range(len(valid_keywords)))
        ax2.set_xticklabels(valid_keywords, rotation=45, ha='right')
        ax2.grid(True, alpha=0.3)
        
        # Add value labels on bars
        for i, (bar, prob) in enumerate(zip(bars2, softmax_scores)):
            height = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width()/2., height + 0.5,
                    f'{prob*100:.1f}%', ha='center', va='bottom', fontweight='bold')
        
        plt.tight_layout()
        
        # Create text results
        results = []
        results.append("## 📊 Analysis Results\n")
        
        # Show results for each keyword
        for i, (keyword, score, prob) in enumerate(zip(valid_keywords, scores_array, softmax_scores), 1):
            results.append(f"**{i}. {keyword}**")
            results.append(f"   Original Score: {score:.4f}")
            results.append(f"   Probability: {prob*100:.2f}%")
            
            # Add interpretation
            if score > 5:
                results.append("   💚 Strong match")
            elif score > 0:
                results.append("   🟡 Moderate match")
            else:
                results.append("   🔴 Weak match")
            results.append("")
        
        # Add overall interpretation
        results.append("### 📈 Score Interpretation:")
        results.append("- **💚 Strong match** (5+): Very good similarity")
        results.append("- **🟡 Moderate match** (0-5): Some similarity")
        results.append("- **🔴 Weak match** (<0): Little to no similarity")
        results.append("\n### 🎯 Softmax Probabilities:")
        results.append("- **Higher percentages** indicate relatively better matches")
        results.append("- **Probabilities sum to 100%** across all keywords")
        results.append("- **Useful for comparing** relative strengths between keywords")
        
        return "\n".join(results), fig
        
    except Exception as e:
        return f"❌ Analysis failed: {str(e)}", None

def analyze_multiple_prompts(image, text_prompts):
    """Analyze image with multiple text prompts"""
    try:
        if image is None:
            return "❌ Please upload an image first.", None
        
        if not text_prompts.strip():
            return "❌ Please enter text prompts (one per line).", None
        
        # Convert image to RGB if needed
        if image.mode != 'RGB':
            image = image.convert("RGB")
        
        # Split prompts by lines
        prompts = [p.strip() for p in text_prompts.split('\n') if p.strip()]
        
        if not prompts:
            return "❌ No valid prompts found.", None
        
        # Collect all scores first
        scores = []
        valid_prompts = []
        
        for prompt in prompts:
            try:
                # Process image and text with CLIP
                inputs = processor(text=[prompt], images=image, return_tensors="pt", padding=True)
                outputs = model(**inputs)
                similarity_score = outputs.logits_per_image.item()
                
                scores.append(similarity_score)
                valid_prompts.append(prompt)
                
            except Exception as e:
                print(f"Error analyzing prompt '{prompt}': {e}")
                continue
        
        if not scores:
            return "❌ No valid prompts could be analyzed.", None
        
        # Convert to numpy array for softmax
        scores_array = np.array(scores)
        
        # Apply softmax to get probabilities
        softmax_scores = torch.nn.functional.softmax(torch.tensor(scores_array), dim=0).numpy()
        
        # Create comparison graph
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))
        
        # Original scores bar chart
        bars1 = ax1.bar(range(len(valid_prompts)), scores_array, 
                       color=['#ff6b6b' if s < 0 else '#4ecdc4' if s < 5 else '#45b7d1' for s in scores_array])
        ax1.set_title('Original CLIP Scores', fontsize=14, fontweight='bold')
        ax1.set_xlabel('Prompts')
        ax1.set_ylabel('Score')
        ax1.set_xticks(range(len(valid_prompts)))
        ax1.set_xticklabels([p[:20] + '...' if len(p) > 20 else p for p in valid_prompts], rotation=45, ha='right')
        ax1.grid(True, alpha=0.3)
        
        # Add value labels on bars
        for i, (bar, score) in enumerate(zip(bars1, scores_array)):
            height = bar.get_height()
            ax1.text(bar.get_x() + bar.get_width()/2., height + 0.1,
                    f'{score:.2f}', ha='center', va='bottom', fontweight='bold')
        
        # Softmax probabilities bar chart
        bars2 = ax2.bar(range(len(valid_prompts)), softmax_scores * 100, 
                       color=['#ff6b6b' if s < 0.1 else '#4ecdc4' if s < 0.3 else '#45b7d1' for s in softmax_scores])
        ax2.set_title('Softmax Probabilities (%)', fontsize=14, fontweight='bold')
        ax2.set_xlabel('Prompts')
        ax2.set_ylabel('Probability (%)')
        ax2.set_xticks(range(len(valid_prompts)))
        ax2.set_xticklabels([p[:20] + '...' if len(p) > 20 else p for p in valid_prompts], rotation=45, ha='right')
        ax2.grid(True, alpha=0.3)
        
        # Add value labels on bars
        for i, (bar, prob) in enumerate(zip(bars2, softmax_scores)):
            height = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width()/2., height + 0.5,
                    f'{prob*100:.1f}%', ha='center', va='bottom', fontweight='bold')
        
        plt.tight_layout()
        
        # Create text results
        results = []
        results.append("## 📊 Multi-Prompt Analysis Results\n")
        
        # Show results for each prompt
        for i, (prompt, score, prob) in enumerate(zip(valid_prompts, scores_array, softmax_scores), 1):
            results.append(f"**{i}. {prompt}**")
            results.append(f"   Original Score: {score:.4f}")
            results.append(f"   Probability: {prob*100:.2f}%")
            
            # Add interpretation
            if score > 5:
                results.append("   💚 Strong match")
            elif score > 0:
                results.append("   🟡 Moderate match")
            else:
                results.append("   🔴 Weak match")
            results.append("")
        
        return "\n".join(results), fig
        
    except Exception as e:
        return f"❌ Analysis failed: {str(e)}", None

def get_image_info(image):
    """Get basic information about the uploaded image"""
    if image is None:
        return "❌ No image uploaded."
    
    try:
        width, height = image.size
        mode = image.mode
        format_info = getattr(image, 'format', 'Unknown')
        
        info = f"""
## 📸 Image Information

**Dimensions:** {width} × {height} pixels
**Color Mode:** {mode}
**Format:** {format_info}

**File Size:** {len(image.tobytes()) // 1024} KB (approximate)
        """
        
        return info
        
    except Exception as e:
        return f"❌ Error getting image info: {str(e)}"

# Create Gradio interface
def create_interface():
    with gr.Blocks(
        title="Image Analysis with CLIP",
        theme=gr.themes.Soft(),
        css="""
        .gradio-container {
            max-width: 100% !important;
            padding: 10px !important;
        }
        
        /* Mobile-friendly design */
        .mobile-friendly {
            font-size: 14px !important;
        }
        
        /* Custom styling for results */
        .results-box {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 20px;
            border-radius: 10px;
            margin: 10px 0;
        }
        
        /* Upload area styling */
        .upload-area {
            border: 2px dashed #667eea;
            border-radius: 10px;
            padding: 20px;
            text-align: center;
            background: #f8f9fa;
        }
        
        /* Button styling */
        .analyze-btn {
            background: linear-gradient(45deg, #667eea, #764ba2) !important;
            color: white !important;
            border: none !important;
            border-radius: 25px !important;
            padding: 12px 30px !important;
            font-weight: bold !important;
            box-shadow: 0 4px 15px rgba(102, 126, 234, 0.4) !important;
            transition: all 0.3s ease !important;
        }
        
        .analyze-btn:hover {
            transform: translateY(-2px) !important;
            box-shadow: 0 6px 20px rgba(102, 126, 234, 0.6) !important;
        }
        
        /* Mobile responsive */
        @media (max-width: 768px) {
            .gradio-container {
                padding: 5px !important;
            }
            .mobile-friendly {
                font-size: 12px !important;
            }
        }
        """
    ) as demo:
        
        gr.Markdown("""
        # 🖼️ Image Analysis with CLIP
        
        Upload an image from your phone and analyze it with multiple keywords using OpenAI's CLIP model.
        
        **How it works:**
        1. 📱 Upload an image from your phone
        2. ✍️ Enter keywords separated by commas (e.g., "cat, animal, pet, furry")
        3. 🔍 Get similarity scores for each keyword showing how well the image matches
        
        **Perfect for:**
        - Analyzing photos you take with multiple keywords
        - Testing image-text similarity across different concepts
        - Understanding AI vision capabilities
        - Quick keyword analysis of images
        """)
        
        with gr.Tabs():
            # Single prompt analysis
            with gr.TabItem("🔍 Single Analysis", id=1):
                with gr.Row():
                    with gr.Column(scale=1):
                        gr.Markdown("### 📱 Upload Image")
                        image_input = gr.Image(
                            label="Upload your image",
                            type="pil",
                            height=400,
                            elem_classes="upload-area"
                        )
                        
                        gr.Markdown("### 📊 Image Info")
                        image_info_btn = gr.Button("📋 Get Image Info", variant="secondary")
                        image_info_output = gr.Markdown("Upload an image to see its information.")
                    
                    with gr.Column(scale=1):
                        gr.Markdown("### ✍️ Text Analysis")
                        text_input = gr.Textbox(
                            label="Enter keywords to analyze (separated by commas)",
                            placeholder="e.g., cat, animal, pet, furry, black, sitting, chair, indoor...",
                            lines=3,
                            elem_classes="mobile-friendly"
                        )
                        
                        analyze_btn = gr.Button(
                            "🔍 Analyze Image",
                            variant="primary",
                            size="lg",
                            elem_classes="analyze-btn"
                        )
                        
                        gr.Markdown("### 📊 Results")
                        results_output = gr.Markdown("Click 'Analyze Image' to see results.")
                        graph_output = gr.Plot(label="Comparison Graph", visible=True)
                
                # Event handlers for single analysis
                analyze_btn.click(
                    fn=analyze_image_with_text,
                    inputs=[image_input, text_input],
                    outputs=[results_output, graph_output]
                )
                
                image_info_btn.click(
                    fn=get_image_info,
                    inputs=[image_input],
                    outputs=[image_info_output]
                )
            
            # Multiple prompts analysis
            with gr.TabItem("📝 Multiple Prompts", id=2):
                with gr.Row():
                    with gr.Column(scale=1):
                        gr.Markdown("### 📱 Upload Image")
                        image_input_multi = gr.Image(
                            label="Upload your image",
                            type="pil",
                            height=400,
                            elem_classes="upload-area"
                        )
                    
                    with gr.Column(scale=1):
                        gr.Markdown("### ✍️ Multiple Text Prompts")
                        text_input_multi = gr.Textbox(
                            label="Enter multiple descriptions (one per line)",
                            placeholder="a cat\nan animal\na pet\na furry creature\n...",
                            lines=8,
                            elem_classes="mobile-friendly"
                        )
                        
                        analyze_multi_btn = gr.Button(
                            "🔍 Analyze All Prompts",
                            variant="primary",
                            size="lg",
                            elem_classes="analyze-btn"
                        )
                        
                        gr.Markdown("### 📊 Results")
                        results_output_multi = gr.Markdown("Click 'Analyze All Prompts' to see results.")
                        graph_output_multi = gr.Plot(label="Comparison Graph", visible=True)
                
                # Event handlers for multiple analysis
                analyze_multi_btn.click(
                    fn=analyze_multiple_prompts,
                    inputs=[image_input_multi, text_input_multi],
                    outputs=[results_output_multi, graph_output_multi]
                )
            
            # Examples and help
            with gr.TabItem("💡 Examples & Help", id=3):
                gr.Markdown("""
                ## 🎯 Example Keyword Combinations to Try
                
                ### Basic Objects:
                - "cat, animal, pet, furry"
                - "dog, canine, pet, loyal"
                - "car, vehicle, transportation, metal"
                - "tree, plant, nature, green"
                
                ### Actions:
                - "running, person, movement, athletic"
                - "cooking, food, kitchen, chef"
                - "flying, bird, sky, wings"
                - "playing, child, fun, outdoor"
                
                ### Emotions:
                - "happy, smile, joy, positive"
                - "sad, frown, tears, negative"
                - "angry, mad, upset, emotion"
                - "surprised, shocked, amazed, expression"
                
                ### Scenes:
                - "sunset, beautiful, sky, orange"
                - "street, busy, urban, city"
                - "park, quiet, nature, peaceful"
                - "restaurant, food, dining, people"
                
                ### Colors:
                - "red, car, vehicle, bright"
                - "blue, sky, color, bright"
                - "green, tree, nature, plant"
                - "yellow, flower, bright, color"
                
                ### Mixed Analysis:
                - "cat, black, sitting, chair, indoor, pet"
                - "person, smiling, outdoor, nature, happy"
                - "food, delicious, colorful, fresh, healthy"
                """)
                
                gr.Markdown("""
                ## 📊 Understanding Scores
                
                **Score Range:** Typically between -10 and +10
                
                - **High positive scores** (e.g., +5 to +10): Strong match
                - **Low positive scores** (e.g., +1 to +5): Moderate match
                - **Negative scores** (e.g., -1 to -10): Weak or no match
                
                ## 🔧 Tips for Better Analysis
                
                1. **Use comma-separated keywords:** "cat, animal, pet, furry"
                2. **Be specific:** "black cat" is better than "animal"
                3. **Try multiple variations:** Test different ways to describe the same thing
                4. **Consider context:** Include background elements if relevant
                
                ## 📱 Mobile Usage Tips
                
                - Take photos in good lighting for better analysis
                - Make sure the main subject is clearly visible
                - Try different angles and perspectives
                - Use the camera's focus feature for sharp images
                """)
        
        # Footer
        gr.Markdown("""
        ---
        **Powered by OpenAI CLIP Model** | Built with Gradio | Mobile-friendly design
        
        *Upload images from your phone and analyze them with AI-powered text understanding!*
        """)
    
    return demo

# Create and launch the interface
if __name__ == "__main__":
    demo = create_interface()
    demo.launch(
        server_name="0.0.0.0", 
        server_port=7860, 
        share=True,
        show_error=True,
        inbrowser=True,
        auth=None
    )
