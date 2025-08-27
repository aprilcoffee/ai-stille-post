import gradio as gr
from PIL import Image
import requests 
from transformers import CLIPProcessor, CLIPModel
import os
import torch

# Load CLIP model
print("Loading CLIP model...")
model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32")
processor = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
print("CLIP model loaded successfully!")

def analyze_image_with_text(image, text_prompt):
    """Analyze image with text using CLIP model"""
    try:
        if image is None:
            return "❌ Please upload an image first."
        
        if not text_prompt.strip():
            return "❌ Please enter a text prompt."
        
        # Convert image to RGB if needed
        if image.mode != 'RGB':
            image = image.convert("RGB")
        
        # Process image and text with CLIP
        inputs = processor(text=[text_prompt], images=image, return_tensors="pt", padding=True)
        
        # Get model outputs
        outputs = model(**inputs)
        logits_per_image = outputs.logits_per_image
        
        # Get similarity score
        similarity_score = logits_per_image.item()
        
        # Format the result
        result = f"""
## 📊 Analysis Results

**Text Prompt:** {text_prompt}

**Similarity Score:** {similarity_score:.4f}

### Interpretation:
- **Higher scores** (closer to positive numbers) indicate stronger similarity
- **Lower scores** (closer to negative numbers) indicate weaker similarity
- **Score range** typically varies between -10 and +10

### What this means:
The CLIP model has analyzed how well your image matches the text description. 
A higher score suggests the image content aligns well with your text prompt.
        """
        
        return result
        
    except Exception as e:
        return f"❌ Analysis failed: {str(e)}"

def analyze_multiple_prompts(image, text_prompts):
    """Analyze image with multiple text prompts"""
    try:
        if image is None:
            return "❌ Please upload an image first."
        
        if not text_prompts.strip():
            return "❌ Please enter text prompts (one per line)."
        
        # Convert image to RGB if needed
        if image.mode != 'RGB':
            image = image.convert("RGB")
        
        # Split prompts by lines
        prompts = [p.strip() for p in text_prompts.split('\n') if p.strip()]
        
        if not prompts:
            return "❌ No valid prompts found."
        
        results = []
        results.append("## 📊 Multi-Prompt Analysis Results\n")
        
        for i, prompt in enumerate(prompts, 1):
            try:
                # Process image and text with CLIP
                inputs = processor(text=[prompt], images=image, return_tensors="pt", padding=True)
                outputs = model(**inputs)
                similarity_score = outputs.logits_per_image.item()
                
                results.append(f"**{i}. {prompt}**")
                results.append(f"   Score: {similarity_score:.4f}\n")
                
            except Exception as e:
                results.append(f"**{i}. {prompt}**")
                results.append(f"   Error: {str(e)}\n")
        
        return "\n".join(results)
        
    except Exception as e:
        return f"❌ Analysis failed: {str(e)}"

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
        
        Upload an image from your phone and analyze it with text descriptions using OpenAI's CLIP model.
        
        **How it works:**
        1. 📱 Upload an image from your phone
        2. ✍️ Enter a text description
        3. 🔍 Get a similarity score showing how well the image matches your text
        
        **Perfect for:**
        - Analyzing photos you take
        - Testing image-text similarity
        - Understanding AI vision capabilities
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
                            label="Describe what you want to analyze in the image",
                            placeholder="e.g., a cat sitting on a chair, a beautiful sunset, a person smiling...",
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
                
                # Event handlers for single analysis
                analyze_btn.click(
                    fn=analyze_image_with_text,
                    inputs=[image_input, text_input],
                    outputs=[results_output]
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
                
                # Event handlers for multiple analysis
                analyze_multi_btn.click(
                    fn=analyze_multiple_prompts,
                    inputs=[image_input_multi, text_input_multi],
                    outputs=[results_output_multi]
                )
            
            # Examples and help
            with gr.TabItem("💡 Examples & Help", id=3):
                gr.Markdown("""
                ## 🎯 Example Prompts to Try
                
                ### Basic Objects:
                - "a cat"
                - "a dog"
                - "a car"
                - "a tree"
                
                ### Actions:
                - "a person running"
                - "someone cooking"
                - "a bird flying"
                - "a child playing"
                
                ### Emotions:
                - "a happy person"
                - "a sad face"
                - "an angry expression"
                - "a surprised look"
                
                ### Scenes:
                - "a beautiful sunset"
                - "a busy street"
                - "a quiet park"
                - "a crowded restaurant"
                
                ### Colors:
                - "a red car"
                - "a blue sky"
                - "a green tree"
                - "a yellow flower"
                
                ## 📊 Understanding Scores
                
                **Score Range:** Typically between -10 and +10
                
                - **High positive scores** (e.g., +5 to +10): Strong match
                - **Low positive scores** (e.g., +1 to +5): Moderate match
                - **Negative scores** (e.g., -1 to -10): Weak or no match
                
                ## 🔧 Tips for Better Analysis
                
                1. **Be specific:** "a black cat" is better than "an animal"
                2. **Use descriptive words:** "a smiling person" vs "a person"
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
        auth=None,
        show_tips=True
    )
