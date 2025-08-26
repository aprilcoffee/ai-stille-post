#!/usr/bin/env python3
"""
CUDA and GPU Test Script
Diagnoses CUDA setup issues and provides solutions
"""

import sys
import os

def test_basic_imports():
    """Test basic PyTorch imports"""
    print("🔍 Testing basic imports...")
    
    try:
        import torch
        print(f"✅ PyTorch version: {torch.__version__}")
        return torch
    except ImportError as e:
        print(f"❌ PyTorch import failed: {e}")
        return None

def test_cuda_availability(torch):
    """Test CUDA availability"""
    print("\n🖥️ Testing CUDA availability...")
    
    if not torch:
        print("❌ PyTorch not available")
        return False
    
    if not torch.cuda.is_available():
        print("❌ CUDA not available")
        print("Possible causes:")
        print("  - No NVIDIA GPU")
        print("  - CUDA drivers not installed")
        print("  - PyTorch installed without CUDA support")
        return False
    
    print("✅ CUDA is available")
    print(f"✅ CUDA version: {torch.version.cuda}")
    print(f"✅ Number of GPUs: {torch.cuda.device_count()}")
    
    for i in range(torch.cuda.device_count()):
        gpu_name = torch.cuda.get_device_name(i)
        gpu_memory = torch.cuda.get_device_properties(i).total_memory / 1024**3
        print(f"✅ GPU {i}: {gpu_name} ({gpu_memory:.1f}GB)")
    
    return True

def test_cuda_memory():
    """Test CUDA memory allocation"""
    print("\n💾 Testing CUDA memory...")
    
    try:
        import torch
        
        if not torch.cuda.is_available():
            print("❌ CUDA not available for memory test")
            return False
        
        # Get current memory usage
        allocated = torch.cuda.memory_allocated() / 1024**3
        cached = torch.cuda.memory_reserved() / 1024**3
        total = torch.cuda.get_device_properties(0).total_memory / 1024**3
        
        print(f"✅ GPU Memory - Allocated: {allocated:.2f}GB, Cached: {cached:.2f}GB, Total: {total:.2f}GB")
        
        # Try to allocate a small tensor
        try:
            test_tensor = torch.randn(1000, 1000, device='cuda')
            print("✅ Small tensor allocation successful")
            del test_tensor
            torch.cuda.empty_cache()
            return True
        except Exception as e:
            print(f"❌ Tensor allocation failed: {e}")
            return False
            
    except Exception as e:
        print(f"❌ Memory test failed: {e}")
        return False

def test_diffusers_import():
    """Test diffusers import"""
    print("\n🤖 Testing diffusers import...")
    
    try:
        from diffusers import StableDiffusionPipeline
        print("✅ Diffusers import successful")
        return True
    except ImportError as e:
        print(f"❌ Diffusers import failed: {e}")
        return False

def test_model_loading():
    """Test model loading with minimal setup"""
    print("\n📦 Testing model loading...")
    
    try:
        import torch
        from diffusers import StableDiffusionPipeline, EulerDiscreteScheduler
        
        if not torch.cuda.is_available():
            print("⚠️ CUDA not available, testing CPU loading...")
            device = "cpu"
            dtype = torch.float32
        else:
            device = "cuda"
            dtype = torch.float16
        
        print(f"Loading model on {device} with {dtype}...")
        
        # Load with minimal settings
        model_id = "stabilityai/stable-diffusion-2-1"
        scheduler = EulerDiscreteScheduler.from_pretrained(model_id, subfolder="scheduler")
        
        pipeline = StableDiffusionPipeline.from_pretrained(
            model_id,
            scheduler=scheduler,
            torch_dtype=dtype,
            safety_checker=None,
            requires_safety_checker=False
        )
        
        if device == "cuda":
            pipeline.enable_attention_slicing()
            pipeline = pipeline.to(device)
        
        print("✅ Model loaded successfully")
        
        # Test generation
        print("Testing generation...")
        with torch.no_grad():
            image = pipeline(
                prompt="test",
                num_inference_steps=5,  # Very few steps for testing
                width=256,  # Small size for testing
                height=256
            ).images[0]
        
        print("✅ Generation test successful")
        return True
        
    except Exception as e:
        print(f"❌ Model loading failed: {e}")
        return False

def provide_solutions():
    """Provide solutions for common issues"""
    print("\n🔧 Solutions for common issues:")
    print("\n1. If CUDA is not available:")
    print("   - Install NVIDIA drivers")
    print("   - Install CUDA toolkit")
    print("   - Reinstall PyTorch with CUDA support:")
    print("     pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118")
    
    print("\n2. If CUDA memory allocation fails:")
    print("   - Close other GPU applications")
    print("   - Reduce batch size or image size")
    print("   - Use CPU fallback (slower but functional)")
    print("   - Restart the system to clear GPU memory")
    
    print("\n3. If model loading fails:")
    print("   - Check internet connection")
    print("   - Ensure sufficient disk space (~4GB)")
    print("   - Try loading on CPU instead of GPU")
    print("   - Clear PyTorch cache: torch.cuda.empty_cache()")

def main():
    """Main test function"""
    print("🧪 CUDA and GPU Diagnostic Test")
    print("=" * 50)
    
    # Run tests
    torch = test_basic_imports()
    cuda_available = test_cuda_availability(torch)
    memory_ok = test_cuda_memory() if cuda_available else False
    diffusers_ok = test_diffusers_import()
    model_ok = test_model_loading()
    
    # Summary
    print("\n" + "=" * 50)
    print("📊 Test Summary:")
    print(f"PyTorch: {'✅' if torch else '❌'}")
    print(f"CUDA Available: {'✅' if cuda_available else '❌'}")
    print(f"CUDA Memory: {'✅' if memory_ok else '❌'}")
    print(f"Diffusers: {'✅' if diffusers_ok else '❌'}")
    print(f"Model Loading: {'✅' if model_ok else '❌'}")
    
    if all([torch, cuda_available, memory_ok, diffusers_ok, model_ok]):
        print("\n🎉 All tests passed! Your setup is ready.")
    else:
        print("\n⚠️ Some tests failed. Check the solutions below.")
        provide_solutions()
    
    return all([torch, cuda_available, memory_ok, diffusers_ok, model_ok])

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
