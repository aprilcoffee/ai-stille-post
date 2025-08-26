#!/usr/bin/env python3
"""
Test script to verify the AI Image Generator setup
"""

import sys
import importlib
import torch

def test_imports():
    """Test if all required packages can be imported"""
    print("🔍 Testing package imports...")
    
    packages = [
        'gradio',
        'torch',
        'torchvision', 
        'diffusers',
        'transformers',
        'PIL',
        'numpy',
        'cv2'
    ]
    
    failed_imports = []
    
    for package in packages:
        try:
            if package == 'PIL':
                importlib.import_module('PIL.Image')
            else:
                importlib.import_module(package)
            print(f"✅ {package}")
        except ImportError as e:
            print(f"❌ {package}: {e}")
            failed_imports.append(package)
    
    return len(failed_imports) == 0

def test_gpu():
    """Test GPU availability"""
    print("\n🖥️  Testing GPU availability...")
    
    if not torch.cuda.is_available():
        print("⚠️  CUDA not available - will use CPU")
        return False
    
    try:
        gpu_name = torch.cuda.get_device_name(0)
        gpu_memory = torch.cuda.get_device_properties(0).total_memory / 1024**3
        print(f"✅ GPU: {gpu_name}")
        print(f"✅ VRAM: {gpu_memory:.1f}GB")
        return True
    except Exception as e:
        print(f"❌ GPU test failed: {e}")
        return False

def test_gradio():
    """Test Gradio installation"""
    print("\n🌐 Testing Gradio...")
    
    try:
        import gradio as gr
        print(f"✅ Gradio version: {gr.__version__}")
        return True
    except Exception as e:
        print(f"❌ Gradio test failed: {e}")
        return False

def test_diffusers():
    """Test Diffusers installation"""
    print("\n🤖 Testing Diffusers...")
    
    try:
        from diffusers import StableDiffusionPipeline
        print("✅ Diffusers pipeline import successful")
        return True
    except Exception as e:
        print(f"❌ Diffusers test failed: {e}")
        return False

def test_memory():
    """Test available memory"""
    print("\n💾 Testing memory...")
    
    try:
        import psutil
        memory = psutil.virtual_memory()
        print(f"✅ RAM: {memory.total / 1024**3:.1f}GB total, {memory.available / 1024**3:.1f}GB available")
        
        if memory.available < 8 * 1024**3:  # Less than 8GB
            print("⚠️  Low memory available - may affect performance")
            return False
        return True
    except ImportError:
        print("⚠️  psutil not available - memory check skipped")
        return True

def main():
    """Run all tests"""
    print("🧪 AI Image Generator Setup Test")
    print("=" * 40)
    
    tests = [
        ("Package Imports", test_imports),
        ("Gradio", test_gradio),
        ("Diffusers", test_diffusers),
        ("GPU", test_gpu),
        ("Memory", test_memory)
    ]
    
    results = []
    
    for test_name, test_func in tests:
        try:
            result = test_func()
            results.append((test_name, result))
        except Exception as e:
            print(f"❌ {test_name} test crashed: {e}")
            results.append((test_name, False))
    
    # Summary
    print("\n" + "=" * 40)
    print("📊 Test Summary:")
    
    passed = 0
    for test_name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{test_name}: {status}")
        if result:
            passed += 1
    
    print(f"\nOverall: {passed}/{len(results)} tests passed")
    
    if passed == len(results):
        print("🎉 All tests passed! Your setup is ready.")
        print("Run 'python run_server.py' to start the server.")
    else:
        print("⚠️  Some tests failed. Please check the errors above.")
        print("You may need to install missing packages or check your system requirements.")
    
    return passed == len(results)

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
