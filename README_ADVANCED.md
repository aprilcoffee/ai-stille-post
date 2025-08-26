# 🎨 Advanced AI Image Generator Server

A sophisticated Gradio-based server with real-time client-server interaction, group management, and comprehensive data tracking for research studies.

## 🌟 Key Features

### **Client-Server Architecture**
- **Real-time Progress Tracking**: Live progress updates during image generation
- **Session Management**: Individual user sessions with group assignments
- **Queue Management**: Background processing with generation queuing
- **Auto-refresh**: Real-time status updates every 2 seconds

### **Group Study Support**
- **Group Assignment**: Users select groups 0-10
- **Timestamped Submissions**: Files saved with group and timestamp
- **Submission Tracking**: Complete metadata for each submission
- **Statistics Dashboard**: Real-time group and submission statistics

### **Server Control & Monitoring**
- **Dual Server Setup**: Main server + Dashboard server
- **Real-time Monitoring**: CPU, memory, GPU, and disk usage
- **Data Export**: JSON and CSV export capabilities
- **File Management**: Automatic cleanup and organization

## 🏗️ Architecture

```
┌─────────────────┐    ┌──────────────────┐    ┌─────────────────┐
│   Client UI     │    │   Main Server    │    │  Dashboard      │
│   (Port 7860)   │◄──►│   (Port 7860)    │◄──►│  (Port 7861)    │
└─────────────────┘    └──────────────────┘    └─────────────────┘
         │                       │                       │
         │                       │                       │
         ▼                       ▼                       ▼
┌─────────────────┐    ┌──────────────────┐    ┌─────────────────┐
│  Group Select   │    │  Generation      │    │  Real-time      │
│  Text Prompt    │    │  Queue           │    │  Monitoring     │
│  Generate Btn   │    │  Progress Track  │    │  Statistics     │
│  Submit Btn     │    │  File Storage    │    │  Data Export    │
└─────────────────┘    └──────────────────┘    └─────────────────┘
```

## 🚀 Quick Start

### **Option 1: Automated Startup**
```bash
# Start both servers automatically
python start_advanced.py
```

### **Option 2: Manual Startup**
```bash
# Terminal 1: Start main server
python advanced_server.py

# Terminal 2: Start dashboard (optional)
python server_dashboard.py
```

### **Access Points**
- **Main Interface**: http://localhost:7860
- **Dashboard**: http://localhost:7861

## 📋 User Workflow

### **1. Group Selection**
- Select group number (0-10) using the slider
- System creates a unique session for the user
- Group assignment is stored for all subsequent actions

### **2. Image Generation**
- Enter text prompt describing desired image
- Optionally add negative prompt to avoid unwanted elements
- Adjust generation parameters (steps, guidance scale)
- Click "Generate Image" to start generation
- Real-time progress bar shows generation status
- Image appears automatically when complete

### **3. Image Submission**
- Review generated image
- Click "Submit Image" when satisfied
- Image is saved with timestamped filename: `group_X_YYYYMMDD_HHMMSS.png`
- Submission metadata is recorded in JSON format

## 📊 Server Dashboard Features

### **Real-time Monitoring**
- **System Stats**: CPU, memory, GPU, disk usage
- **Server Status**: Uptime, total submissions, active generations
- **Group Statistics**: Submissions per group
- **Auto-refresh**: Updates every 10 seconds

### **Data Management**
- **Recent Submissions**: Last 10 submissions with details
- **File Listing**: All submitted images with metadata
- **Data Export**: JSON/CSV export of all submissions
- **Cleanup Tools**: Remove old data by age

### **Server Controls**
- **Restart Simulation**: Reset server timestamps
- **Data Cleanup**: Remove submissions older than X days
- **File Management**: List and organize submitted files

## 📁 File Structure

```
ai-stille-post/
├── advanced_server.py          # Main server with group management
├── server_dashboard.py         # Monitoring dashboard
├── start_advanced.py           # Automated startup script
├── submitted_images/           # Generated images storage
│   ├── group_0_20241201_143022.png
│   ├── group_1_20241201_143045.png
│   └── submissions.json        # Submission metadata
├── requirements.txt            # Python dependencies
└── README_ADVANCED.md          # This file
```

## 🔧 Configuration

### **Server Settings** (in `advanced_server.py`)
```python
# Generation parameters
DEFAULT_STEPS = 50
DEFAULT_GUIDANCE = 7.5
IMAGE_SIZE = 512

# Queue settings
MAX_QUEUE_SIZE = 10
GENERATION_TIMEOUT = 300  # seconds

# File naming
TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S"
```

### **Dashboard Settings** (in `server_dashboard.py`)
```python
# Monitoring intervals
STATS_UPDATE_INTERVAL = 5  # seconds
AUTO_REFRESH_INTERVAL = 10  # seconds

# Export settings
EXPORT_FORMATS = ["JSON", "CSV"]
CLEANUP_DEFAULT_DAYS = 7
```

## 📈 Data Collection

### **Submission Metadata**
Each submission includes:
- Session ID (unique user identifier)
- Generation ID (unique generation identifier)
- Group number (0-10)
- Text prompt
- Negative prompt
- Generation parameters (steps, guidance)
- Timestamp (ISO format)
- Generation time (seconds)
- File path and filename

### **Example Submission Record**
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "generation_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
  "group": 3,
  "prompt": "A beautiful sunset over mountains",
  "filename": "group_3_20241201_143022.png",
  "filepath": "submitted_images/group_3_20241201_143022.png",
  "submitted_at": "2024-12-01T14:30:22.123456",
  "generation_time": 45.2
}
```

## 🔍 Real-time Features

### **Progress Tracking**
- Live progress bar during generation
- Queue position display
- Generation status updates
- Error handling and reporting

### **Auto-refresh**
- Status updates every 2 seconds
- Image display updates automatically
- Dashboard refreshes every 10 seconds
- No manual refresh required

### **Background Processing**
- Non-blocking image generation
- Queue management for multiple users
- Thread-safe operations
- Graceful error handling

## 🛠️ Troubleshooting

### **Common Issues**

**"Session expired"**
- Solution: Select group again to create new session
- Cause: Session timeout or server restart

**"Generation failed"**
- Check GPU memory availability
- Reduce image size or generation steps
- Verify model loading

**"Dashboard not updating"**
- Check if dashboard server is running on port 7861
- Verify file permissions for submissions.json
- Check browser console for errors

### **Performance Optimization**

**For High User Load:**
- Increase queue size in configuration
- Use multiple GPU instances
- Implement load balancing
- Add Redis for session management

**For Memory Issues:**
- Reduce image size
- Use CPU offloading
- Implement memory cleanup
- Monitor system resources

## 🔐 Security Considerations

### **Current Implementation**
- Basic session management
- File access controls
- Input validation
- Error handling

### **Production Recommendations**
- Add authentication system
- Implement rate limiting
- Use HTTPS
- Add input sanitization
- Implement audit logging

## 📊 Research Applications

This server is ideal for:
- **User Studies**: Group-based image generation experiments
- **A/B Testing**: Compare different prompts or parameters
- **Data Collection**: Gather user-generated content
- **Behavioral Analysis**: Study user interaction patterns
- **Quality Assessment**: Evaluate AI model performance

## 🤝 Contributing

To extend the server:
1. Add new models to the generation pipeline
2. Implement additional data collection fields
3. Create custom dashboard widgets
4. Add authentication and user management
5. Implement advanced analytics

## 📄 License

This project is licensed under the MIT License - see the LICENSE file for details.

## 🙏 Acknowledgments

- [Gradio](https://gradio.app/) for the web interface framework
- [Hugging Face](https://huggingface.co/) for the diffusers library
- [Stability AI](https://stability.ai/) for the Stable Diffusion models
