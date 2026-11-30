# 💻 Command Center Guide

## Overview

The **Command Center** is an integrated terminal within the Streamlit application that allows you to execute all CLI commands directly from the web interface. No need to switch to a separate terminal window!

## Features

### ⚡ Quick Actions Tab

Pre-built buttons for common tasks:

#### Database Operations
- **Show Database Stats** - View database statistics
- **Initialize Database** - Reset and initialize the database

#### Data Loading
- **Load Data from File** - Import claims from CSV/Excel
- Configure file path before loading

#### Model Training
- **Train Models** - Full ML pipeline training
- Options:
  - Skip data loading (use existing data)
  - Enable multiprocessing
  - Set number of CPU cores

#### Make Predictions
- **Run Predictions** - Predict denial categories
- Configure:
  - Input file path
  - Output file path
  - Save to database option

#### System Commands
- **Check Dependencies** - List installed packages
- **Check Python Version** - Verify Python installation
- **List Data Files** - View files in data directory

### 🖥️ Custom Commands Tab

Execute any command you want:

#### Features:
- **Command Templates** - Quick-select common commands
- **Custom Input** - Type any command
- **Real-time Output** - See execution results live
- **Download Output** - Save command output to file

#### Example Commands:

**Application Commands:**
```bash
python app.py stats
python app.py train --skip-data-load
python app.py predict --input new_claims.csv --output predictions.csv
python app.py init-db --data-file data/dataset.xlsx
```

**System Commands:**
```bash
python --version
pip list
pip install package-name
```

**File Operations (Windows):**
```bash
dir data
dir data\models
```

**File Operations (Linux/Mac):**
```bash
ls -la data/
ls -la data/models/
```

### 📜 View Logs Tab

View and filter system logs:

#### Features:
- **Select Log File** - Choose from available log files
- **File Information** - Size, modification time, line count
- **View Modes**:
  - Last 100 lines
  - Last 500 lines
  - Last 1000 lines
  - Full file
- **Filters**:
  - Filter by text search
  - Filter by log level (ERROR, WARNING, INFO, DEBUG)
- **Auto-refresh** - Automatically update every 5 seconds
- **Download Logs** - Save logs to file

## Usage Examples

### 1. Training Models

**Via Quick Actions:**
1. Go to Command Center → Quick Actions
2. Scroll to "Model Training"
3. Check "Skip data loading" if data already loaded
4. Set number of CPU cores
5. Click "🚀 Train Models"
6. Watch real-time output

**Via Custom Commands:**
1. Go to Command Center → Custom Commands
2. Select template: `python app.py train --skip-data-load`
3. Modify if needed
4. Click "▶️ Execute"

### 2. Making Predictions

**Via Quick Actions:**
1. Go to Command Center → Quick Actions
2. Scroll to "Make Predictions"
3. Enter input file: `new_claims.csv`
4. Enter output file: `predictions.csv`
5. Check "Save to database" if needed
6. Click "🔮 Run Predictions"

### 3. Viewing Logs

1. Go to Command Center → View Logs
2. Select log file from dropdown
3. Choose view mode (e.g., "Last 100 lines")
4. Optional: Filter by text or log level
5. Enable auto-refresh to monitor live
6. Download if needed

### 4. Checking System Status

**Quick way:**
1. Go to Command Center → Quick Actions
2. Click "📈 Show Database Stats"
3. View output

### 5. Installing New Packages

1. Go to Command Center → Custom Commands
2. Type: `pip install package-name`
3. Click "▶️ Execute"
4. Watch installation progress

## Benefits

### Why Use Command Center?

1. **No Terminal Switching** - Everything in one place
2. **Real-time Feedback** - See output as it happens
3. **Easy for Non-Technical Users** - Buttons instead of commands
4. **Log Access** - View logs without file system navigation
5. **Command History** - Templates remember common commands
6. **Safety** - Visual confirmation before execution

## Tips

### Best Practices:

1. **Use Quick Actions for Common Tasks** - Faster and safer
2. **Check Logs After Errors** - View Logs tab helps debug
3. **Download Important Output** - Save training logs, etc.
4. **Use Templates** - Prevent typos in commands
5. **Monitor Long Operations** - Keep tab open for progress

### Safety Notes:

⚠️ **Important:**
- The Command Center executes real commands
- Be careful with database initialization (erases data)
- Don't run unknown commands
- Always confirm destructive operations

### Performance Tips:

- Long-running commands (training) may take time
- Don't close the browser tab during execution
- Use auto-refresh sparingly (can slow down browser)
- Download large logs instead of viewing in browser

## Troubleshooting

### Command doesn't execute:
- Check if command is valid
- Verify file paths exist
- Ensure you're in correct directory

### Output not showing:
- Wait a few seconds for buffer to fill
- Check if command produces output
- Try in regular terminal first

### Logs not visible:
- Ensure logs directory exists
- Check if application has written logs
- Verify log file permissions

## Keyboard Shortcuts

None specific to Command Center, but Streamlit shortcuts work:
- **Ctrl + R** - Rerun app (refresh page)
- **Ctrl + K** - Clear cache

## Integration with Other Pages

The Command Center complements other pages:

- **Data Management** - Quick actions for data loading
- **Model Training** - Execute training from command center
- **Predictions** - Run batch predictions
- **Analytics** - No need to regenerate reports manually

## Future Enhancements

Planned features:
- Command history tracking
- Scheduled command execution
- Command favorites/bookmarks
- Multi-command scripts
- Output comparison tools

## FAQ

**Q: Can I run multiple commands at once?**
A: Currently, one command at a time. Wait for completion before next.

**Q: Are commands saved?**
A: No command history yet. Use templates for common commands.

**Q: Can I stop a running command?**
A: Not currently. The command must complete. Don't close the tab.

**Q: Is this safe to use?**
A: Yes, but be careful with destructive commands (init-db, delete, etc.)

**Q: Can I schedule commands?**
A: Not yet. This is a planned feature.

## Examples Gallery

### Example 1: Full Workflow
```bash
# 1. Check system
python --version

# 2. Load data
python app.py init-db --data-file data/dataset.xlsx

# 3. Check stats
python app.py stats

# 4. Train models
python app.py train --skip-data-load

# 5. Make predictions
python app.py predict --input new_claims.csv --output predictions.csv
```

### Example 2: Debugging
```bash
# Check what's in data directory
dir data  # Windows
ls -la data/  # Linux/Mac

# View specific log
# (Use View Logs tab for this)

# Check package versions
pip show scikit-learn
pip show tensorflow
```

### Example 3: Maintenance
```bash
# Update packages
pip install --upgrade streamlit

# Check disk usage
dir /s data  # Windows
du -sh data/*  # Linux/Mac

# Backup models
# (Use Model Management page for this)
```

## Support

For issues with Command Center:
1. Check error messages in output
2. View logs in View Logs tab
3. Try command in regular terminal
4. Check file paths and permissions
5. Refer to main README.md

## Version History

**v1.0.0** (2026-01-22)
- Initial release
- Quick actions for common tasks
- Custom command execution
- Log viewer with filters
- Real-time output display

---

**Need Help?**
- Check tooltips in the app
- Refer to main documentation
- Use Quick Actions for safety
