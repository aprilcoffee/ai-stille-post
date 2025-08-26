import gradio as gr
import json
import os
import time
from datetime import datetime
from typing import Dict, List
import threading
import psutil

# Server monitoring data
server_stats = {
    'start_time': datetime.now().isoformat(),
    'total_generations': 0,
    'active_generations': 0,
    'completed_generations': 0,
    'failed_generations': 0,
    'total_submissions': 0,
    'cpu_usage': 0,
    'memory_usage': 0,
    'gpu_usage': 0,
    'disk_usage': 0
}

def get_system_stats():
    """Get current system statistics"""
    try:
        # CPU usage
        server_stats['cpu_usage'] = psutil.cpu_percent(interval=1)
        
        # Memory usage
        memory = psutil.virtual_memory()
        server_stats['memory_usage'] = memory.percent
        
        # Disk usage
        disk = psutil.disk_usage('/')
        server_stats['disk_usage'] = (disk.used / disk.total) * 100
        
        # GPU usage (if available)
        try:
            import torch
            if torch.cuda.is_available():
                server_stats['gpu_usage'] = torch.cuda.memory_allocated() / torch.cuda.max_memory_allocated() * 100
        except:
            server_stats['gpu_usage'] = 0
            
    except Exception as e:
        print(f"Error getting system stats: {e}")

def load_submission_data():
    """Load submission data from JSON file"""
    try:
        if os.path.exists("submitted_images/submissions.json"):
            with open("submitted_images/submissions.json", 'r') as f:
                return json.load(f)
    except Exception as e:
        print(f"Error loading submission data: {e}")
    return []

def get_server_status() -> str:
    """Get current server status"""
    submissions = load_submission_data()
    
    # Update stats
    server_stats['total_submissions'] = len(submissions)
    
    # Group statistics
    group_stats = {}
    for submission in submissions:
        group = submission['group']
        if group not in group_stats:
            group_stats[group] = 0
        group_stats[group] += 1
    
    status = f"""
🚀 Server Status Report
=======================

📊 General Statistics:
• Server Uptime: {datetime.fromisoformat(server_stats['start_time']).strftime('%Y-%m-%d %H:%M:%S')}
• Total Submissions: {server_stats['total_submissions']}
• CPU Usage: {server_stats['cpu_usage']:.1f}%
• Memory Usage: {server_stats['memory_usage']:.1f}%
• Disk Usage: {server_stats['disk_usage']:.1f}%
• GPU Usage: {server_stats['gpu_usage']:.1f}%

📈 Group Statistics:
"""
    
    for group in sorted(group_stats.keys()):
        status += f"• Group {group}: {group_stats[group]} images\n"
    
    if not group_stats:
        status += "• No submissions yet\n"
    
    return status

def get_recent_submissions() -> str:
    """Get recent submission details"""
    submissions = load_submission_data()
    
    if not submissions:
        return "No submissions yet."
    
    # Sort by submission time (most recent first)
    submissions.sort(key=lambda x: x['submitted_at'], reverse=True)
    
    result = "📋 Recent Submissions:\n\n"
    
    for i, submission in enumerate(submissions[:10]):  # Show last 10
        timestamp = datetime.fromisoformat(submission['submitted_at']).strftime('%Y-%m-%d %H:%M:%S')
        result += f"{i+1}. Group {submission['group']} - {submission['filename']}\n"
        result += f"   Time: {timestamp}\n"
        result += f"   Prompt: {submission['prompt'][:50]}...\n"
        result += f"   Generation Time: {submission.get('generation_time', 0):.1f}s\n\n"
    
    return result

def get_file_list() -> str:
    """Get list of submitted files"""
    try:
        if not os.path.exists("submitted_images"):
            return "No submitted_images directory found."
        
        files = [f for f in os.listdir("submitted_images") if f.endswith('.png')]
        
        if not files:
            return "No image files found."
        
        result = "📁 Submitted Image Files:\n\n"
        
        for i, filename in enumerate(sorted(files)):
            filepath = os.path.join("submitted_images", filename)
            file_size = os.path.getsize(filepath) / 1024  # KB
            file_time = datetime.fromtimestamp(os.path.getmtime(filepath)).strftime('%Y-%m-%d %H:%M:%S')
            
            result += f"{i+1}. {filename}\n"
            result += f"   Size: {file_size:.1f} KB\n"
            result += f"   Modified: {file_time}\n\n"
        
        return result
        
    except Exception as e:
        return f"Error reading files: {e}"

def export_data(format_type: str) -> str:
    """Export submission data in different formats"""
    submissions = load_submission_data()
    
    if not submissions:
        return "No data to export."
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    if format_type == "JSON":
        filename = f"export_submissions_{timestamp}.json"
        with open(filename, 'w') as f:
            json.dump(submissions, f, indent=2)
        return f"Data exported to {filename}"
    
    elif format_type == "CSV":
        import csv
        filename = f"export_submissions_{timestamp}.csv"
        with open(filename, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['Group', 'Filename', 'Prompt', 'Submitted At', 'Generation Time'])
            for submission in submissions:
                writer.writerow([
                    submission['group'],
                    submission['filename'],
                    submission['prompt'],
                    submission['submitted_at'],
                    submission.get('generation_time', 0)
                ])
        return f"Data exported to {filename}"
    
    else:
        return "Invalid export format. Use 'JSON' or 'CSV'."

def clear_old_data(days: int) -> str:
    """Clear old submission data"""
    try:
        if days <= 0:
            return "Please specify a positive number of days."
        
        submissions = load_submission_data()
        cutoff_time = datetime.now().timestamp() - (days * 24 * 3600)
        
        kept_submissions = []
        removed_count = 0
        
        for submission in submissions:
            submission_time = datetime.fromisoformat(submission['submitted_at']).timestamp()
            if submission_time > cutoff_time:
                kept_submissions.append(submission)
            else:
                # Remove old file
                try:
                    if os.path.exists(submission['filepath']):
                        os.remove(submission['filepath'])
                        removed_count += 1
                except:
                    pass
        
        # Save updated submissions
        with open("submitted_images/submissions.json", 'w') as f:
            json.dump(kept_submissions, f, indent=2)
        
        return f"Cleared {removed_count} old submissions (older than {days} days). Kept {len(kept_submissions)} recent submissions."
        
    except Exception as e:
        return f"Error clearing data: {e}"

def restart_server() -> str:
    """Simulate server restart"""
    global server_stats
    server_stats['start_time'] = datetime.now().isoformat()
    return "Server restart simulated. Start time updated."

# Background monitoring thread
def background_monitor():
    """Background thread for monitoring system stats"""
    while True:
        try:
            get_system_stats()
            time.sleep(5)  # Update every 5 seconds
        except Exception as e:
            print(f"Monitoring error: {e}")

# Start monitoring thread
monitor_thread = threading.Thread(target=background_monitor, daemon=True)
monitor_thread.start()

# Create the dashboard interface
with gr.Blocks(
    title="Server Dashboard - AI Image Generator",
    theme=gr.themes.Soft(),
    css="""
    .gradio-container {
        max-width: 1200px !important;
        margin: 0 auto !important;
    }
    .dashboard-header {
        text-align: center;
        margin-bottom: 2rem;
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
        padding: 1rem;
        border-radius: 10px;
    }
    """
) as dashboard:
    
    gr.HTML("""
    <div class="dashboard-header">
        <h1>🖥️ Server Dashboard</h1>
        <p>Real-time monitoring and control for AI Image Generator Server</p>
    </div>
    """)
    
    with gr.Row():
        with gr.Column(scale=1):
            # Server Status
            gr.Markdown("### 📊 Server Status")
            status_btn = gr.Button("🔄 Refresh Status", variant="primary")
            status_display = gr.Textbox(
                label="Current Status",
                interactive=False,
                lines=15
            )
            
            # System Controls
            gr.Markdown("### ⚙️ System Controls")
            restart_btn = gr.Button("🔄 Restart Server", variant="secondary")
            clear_days = gr.Number(label="Clear data older than (days)", value=7)
            clear_btn = gr.Button("🗑️ Clear Old Data", variant="secondary")
            control_status = gr.Textbox(
                label="Control Status",
                interactive=False,
                lines=3
            )
        
        with gr.Column(scale=1):
            # Recent Submissions
            gr.Markdown("### 📋 Recent Submissions")
            submissions_btn = gr.Button("🔄 Refresh Submissions", variant="primary")
            submissions_display = gr.Textbox(
                label="Recent Activity",
                interactive=False,
                lines=15
            )
            
            # File Management
            gr.Markdown("### 📁 File Management")
            files_btn = gr.Button("📂 List Files", variant="primary")
            files_display = gr.Textbox(
                label="File List",
                interactive=False,
                lines=10
            )
    
    # Data Export
    with gr.Row():
        gr.Markdown("### 📤 Data Export")
        export_format = gr.Radio(
            choices=["JSON", "CSV"],
            value="JSON",
            label="Export Format"
        )
        export_btn = gr.Button("📤 Export Data", variant="primary")
        export_status = gr.Textbox(
            label="Export Status",
            interactive=False,
            lines=2
        )
    
    # Auto-refresh
    auto_refresh = gr.Checkbox(
        label="Auto-refresh every 10 seconds",
        value=True
    )
    
    # Event handlers
    def handle_status_refresh():
        return get_server_status()
    
    def handle_submissions_refresh():
        return get_recent_submissions()
    
    def handle_files_refresh():
        return get_file_list()
    
    def handle_restart():
        return restart_server()
    
    def handle_clear_data(days):
        return clear_old_data(int(days))
    
    def handle_export(format_type):
        return export_data(format_type)
    
    # Connect events
    status_btn.click(
        fn=handle_status_refresh,
        outputs=[status_display]
    )
    
    submissions_btn.click(
        fn=handle_submissions_refresh,
        outputs=[submissions_display]
    )
    
    files_btn.click(
        fn=handle_files_refresh,
        outputs=[files_display]
    )
    
    restart_btn.click(
        fn=handle_restart,
        outputs=[control_status]
    )
    
    clear_btn.click(
        fn=handle_clear_data,
        inputs=[clear_days],
        outputs=[control_status]
    )
    
    export_btn.click(
        fn=handle_export,
        inputs=[export_format],
        outputs=[export_status]
    )
    
    # Auto-refresh functionality
    def auto_refresh_status():
        return get_server_status()
    
    def auto_refresh_submissions():
        return get_recent_submissions()
    
    dashboard.load(
        fn=auto_refresh_status,
        outputs=[status_display],
        every=10
    )
    
    dashboard.load(
        fn=auto_refresh_submissions,
        outputs=[submissions_display],
        every=10
    )
    
    # Initial load
    dashboard.load(
        fn=handle_status_refresh,
        outputs=[status_display]
    )
    
    dashboard.load(
        fn=handle_submissions_refresh,
        outputs=[submissions_display]
    )

if __name__ == "__main__":
    dashboard.launch(
        server_name="0.0.0.0",
        server_port=7861,  # Different port from main server
        share=True,  # Enable public link
        show_error=True
    )
