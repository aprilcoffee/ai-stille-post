#!/usr/bin/env python3
"""
Advanced AI Image Generator Server Startup Script
Runs both the main server and dashboard server
"""

import os
import sys
import subprocess
import threading
import time
import signal
import psutil

def check_dependencies():
    """Check if required packages are installed"""
    required_packages = [
        'gradio', 'torch', 'diffusers', 'transformers', 
        'Pillow', 'numpy', 'psutil'
    ]
    
    missing_packages = []
    
    for package in required_packages:
        try:
            __import__(package.replace('-', '_'))
            print(f"✅ {package}")
        except ImportError:
            missing_packages.append(package)
            print(f"❌ {package} - Missing")
    
    if missing_packages:
        print(f"\n📦 Installing missing packages: {', '.join(missing_packages)}")
        try:
            subprocess.check_call([
                sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt'
            ])
            print("✅ Dependencies installed successfully")
            return True
        except subprocess.CalledProcessError:
            print("❌ Failed to install dependencies")
            return False
    
    return True

def start_server(script_name, port, description):
    """Start a server process"""
    try:
        print(f"🚀 Starting {description} on port {port}...")
        process = subprocess.Popen([
            sys.executable, script_name
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        
        # Wait a bit for startup
        time.sleep(3)
        
        if process.poll() is None:
            print(f"✅ {description} started successfully (PID: {process.pid})")
            return process
        else:
            stdout, stderr = process.communicate()
            print(f"❌ {description} failed to start:")
            print(f"STDOUT: {stdout}")
            print(f"STDERR: {stderr}")
            return None
            
    except Exception as e:
        print(f"❌ Error starting {description}: {e}")
        return None

def monitor_process(process, description):
    """Monitor a server process"""
    try:
        stdout, stderr = process.communicate()
        if process.returncode != 0:
            print(f"⚠️ {description} stopped with return code {process.returncode}")
            if stderr:
                print(f"Error: {stderr}")
    except Exception as e:
        print(f"Error monitoring {description}: {e}")

def cleanup_processes(processes):
    """Clean up running processes"""
    print("\n🛑 Shutting down servers...")
    
    for process, description in processes:
        if process and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=5)
                print(f"✅ {description} stopped")
            except subprocess.TimeoutExpired:
                process.kill()
                print(f"⚠️ {description} force killed")
            except Exception as e:
                print(f"❌ Error stopping {description}: {e}")

def main():
    """Main startup function"""
    print("🎨 Advanced AI Image Generator Server")
    print("=" * 50)
    
    # Check dependencies
    print("📦 Checking dependencies...")
    if not check_dependencies():
        sys.exit(1)
    
    # Check if output directory exists
    if not os.path.exists("submitted_images"):
        os.makedirs("submitted_images")
        print("📁 Created submitted_images directory")
    
    # Start servers
    processes = []
    
    # Start main server
    main_process = start_server("advanced_server.py", 7860, "Main Server")
    if main_process:
        processes.append((main_process, "Main Server"))
    
    # Start dashboard server
    dashboard_process = start_server("server_dashboard.py", 7861, "Dashboard Server")
    if dashboard_process:
        processes.append((dashboard_process, "Dashboard Server"))
    
    if not processes:
        print("❌ No servers started successfully")
        sys.exit(1)
    
    print("\n" + "=" * 50)
    print("🌐 Servers are running:")
    print("• Main Server: http://localhost:7860")
    print("• Dashboard: http://localhost:7861")
    print("\nPress Ctrl+C to stop all servers")
    print("=" * 50)
    
    # Set up signal handler for graceful shutdown
    def signal_handler(signum, frame):
        cleanup_processes(processes)
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Monitor processes
    try:
        while True:
            # Check if any process has died
            for process, description in processes:
                if process.poll() is not None:
                    print(f"⚠️ {description} has stopped unexpectedly")
                    cleanup_processes(processes)
                    sys.exit(1)
            
            time.sleep(5)
            
    except KeyboardInterrupt:
        print("\n👋 Shutting down...")
        cleanup_processes(processes)

if __name__ == "__main__":
    main()
