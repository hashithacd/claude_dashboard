"""Terminal/Command Center page - Run commands from the app"""
import streamlit as st
import subprocess
import sys
import os
from pathlib import Path
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the terminal/command center page"""
    st.markdown('<p class="main-header">💻 Command Center</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Execute commands and view system logs</p>', unsafe_allow_html=True)

    tab1, tab2, tab3 = st.tabs(["⚡ Quick Actions", "🖥️ Custom Commands", "📜 View Logs"])

    with tab1:
        render_quick_actions()

    with tab2:
        render_custom_commands()

    with tab3:
        render_logs()


def run_command(command, description):
    """Run a command and display output in real-time"""
    st.info(f"🔄 Running: {description}")

    output_container = st.empty()
    progress_bar = st.progress(0)

    try:
        # Create process
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            shell=True,
            cwd=os.getcwd()
        )

        output_lines = []

        # Read output line by line
        for line in iter(process.stdout.readline, ''):
            if line:
                output_lines.append(line.rstrip())
                # Display last 50 lines
                display_text = '\n'.join(output_lines[-50:])
                output_container.code(display_text, language='bash')

        # Wait for completion
        process.wait()

        progress_bar.progress(100)

        if process.returncode == 0:
            st.success(f"✅ Command completed successfully!")
            return True, '\n'.join(output_lines)
        else:
            st.error(f"❌ Command failed with exit code: {process.returncode}")
            return False, '\n'.join(output_lines)

    except Exception as e:
        st.error(f"❌ Error running command: {str(e)}")
        logger.error(f"Command execution error: {e}", exc_info=True)
        return False, str(e)


def render_quick_actions():
    """Render quick action buttons for common tasks"""
    st.subheader("Quick Actions")

    st.info("""
    Execute common tasks with a single click. Output will be displayed in real-time below.
    """)

    # Database operations
    st.markdown("### 📊 Database Operations")

    col1, col2, col3 = st.columns(3)

    with col1:
        if st.button("📈 Show Database Stats", width='stretch'):
            st.markdown("#### Command Output:")
            run_command("python app.py stats", "Show database statistics")

    with col2:
        if st.button("🔄 Initialize Database", width='stretch'):
            if st.checkbox("⚠️ Confirm initialization", key="init_db"):
                st.markdown("#### Command Output:")
                run_command("python app.py init-db", "Initialize database")
            else:
                st.warning("Check the box above to confirm")

    with col3:
        st.write("")  # Spacer

    st.markdown("---")

    # Data loading
    st.markdown("### 📤 Data Loading")

    data_file = st.text_input(
        "Data File Path",
        value="data/dataset.xlsx",
        help="Path to your claims data file"
    )

    col1, col2 = st.columns(2)

    with col1:
        if st.button("📥 Load Data from File", width='stretch'):
            st.markdown("#### Command Output:")
            cmd = f'python app.py init-db --data-file "{data_file}"'
            run_command(cmd, f"Load data from {data_file}")

    st.markdown("---")

    # Model training
    st.markdown("### 🎯 Model Training")

    col1, col2 = st.columns(2)

    with col1:
        skip_load = st.checkbox("Skip data loading", value=True, help="Use existing database data")
        use_mp = st.checkbox("Use multiprocessing", value=False, help="Enable parallel processing")

    with col2:
        n_jobs = st.slider("Number of CPU cores", min_value=-1, max_value=os.cpu_count(), value=-1)

    if st.button("🚀 Train Models", type="primary", width='stretch'):
        st.markdown("#### Command Output:")

        cmd_parts = ["python app.py train"]
        if skip_load:
            cmd_parts.append("--skip-data-load")
        if use_mp:
            cmd_parts.append("--use-multiprocessing")
        if n_jobs != -1:
            cmd_parts.append(f"--n-jobs {n_jobs}")

        cmd = " ".join(cmd_parts)
        run_command(cmd, "Train machine learning models")

    st.markdown("---")

    # Predictions
    st.markdown("### 🔮 Make Predictions")

    col1, col2 = st.columns(2)

    with col1:
        input_file = st.text_input(
            "Input File",
            value="new_claims.csv",
            help="File with claims to predict"
        )

    with col2:
        output_file = st.text_input(
            "Output File",
            value="predictions.csv",
            help="Where to save predictions"
        )

    save_db = st.checkbox("Save predictions to database", value=False)

    if st.button("🔮 Run Predictions", width='stretch'):
        st.markdown("#### Command Output:")

        cmd = f'python app.py predict --input "{input_file}" --output "{output_file}"'
        if save_db:
            cmd += " --save-db"

        run_command(cmd, "Make predictions")

    st.markdown("---")

    # System commands
    st.markdown("### 🛠️ System Commands")

    col1, col2, col3 = st.columns(3)

    with col1:
        if st.button("📦 Check Dependencies", width='stretch'):
            st.markdown("#### Command Output:")
            run_command("pip list", "List installed packages")

    with col2:
        if st.button("🔍 Check Python Version", width='stretch'):
            st.markdown("#### Command Output:")
            run_command("python --version", "Check Python version")

    with col3:
        if st.button("📁 List Data Files", width='stretch'):
            st.markdown("#### Command Output:")
            if sys.platform == "win32":
                run_command("dir data /b", "List data directory")
            else:
                run_command("ls -la data/", "List data directory")


def render_custom_commands():
    """Render custom command execution interface"""
    st.subheader("Custom Command Execution")

    st.info("""
    **Execute any command** from the application. Use with caution!

    **Examples:**
    - `python app.py stats`
    - `python app.py train --skip-data-load`
    - `pip install package-name`
    - `ls -la` (Linux/Mac) or `dir` (Windows)
    """)

    # Command templates
    st.markdown("### 📋 Command Templates")

    template = st.selectbox(
        "Select a template (optional)",
        [
            "-- Custom Command --",
            "python app.py stats",
            "python app.py train --skip-data-load",
            "python app.py predict --input INPUT --output OUTPUT",
            "python app.py init-db --data-file FILE",
            "pip list",
            "pip install PACKAGE",
            "python --version"
        ]
    )

    # Custom command input
    st.markdown("### ⌨️ Enter Command")

    if template == "-- Custom Command --":
        default_cmd = ""
    else:
        default_cmd = template

    command = st.text_area(
        "Command",
        value=default_cmd,
        height=100,
        help="Enter the command to execute",
        placeholder="python app.py stats"
    )

    col1, col2, col3 = st.columns([1, 1, 2])

    with col1:
        execute_button = st.button("▶️ Execute", type="primary", width='stretch')

    with col2:
        if st.button("🗑️ Clear", width='stretch'):
            st.rerun()

    if execute_button:
        if not command.strip():
            st.error("Please enter a command")
        else:
            st.markdown("### 📤 Command Output")
            st.code(f"$ {command}", language='bash')

            success, output = run_command(command, command)

            # Option to download output
            if output:
                st.download_button(
                    label="📥 Download Output",
                    data=output,
                    file_name=f"command_output_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
                    mime="text/plain"
                )


def render_logs():
    """Render log viewing interface"""
    st.subheader("System Logs")

    logs_dir = Path("logs")

    if not logs_dir.exists():
        st.warning("No logs directory found")
        return

    log_files = sorted(list(logs_dir.glob("*.log")), key=lambda x: x.stat().st_mtime, reverse=True)

    if not log_files:
        st.info("No log files found")
        return

    st.write(f"**Found {len(log_files)} log files**")

    # Select log file
    selected_log = st.selectbox(
        "Select log file",
        options=[f.name for f in log_files],
        format_func=lambda x: f"{x} ({datetime.fromtimestamp(Path(logs_dir / x).stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')})"
    )

    if selected_log:
        log_path = logs_dir / selected_log

        # Display log file info
        col1, col2, col3 = st.columns(3)

        with col1:
            file_size = log_path.stat().st_size / 1024  # KB
            st.metric("File Size", f"{file_size:.2f} KB")

        with col2:
            mod_time = datetime.fromtimestamp(log_path.stat().st_mtime)
            st.metric("Last Modified", mod_time.strftime("%H:%M:%S"))

        with col3:
            # Count lines
            try:
                with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                    line_count = sum(1 for _ in f)
                st.metric("Lines", f"{line_count:,}")
            except:
                st.metric("Lines", "N/A")

        # Log viewing options
        st.markdown("### 📄 Log Content")

        col1, col2, col3 = st.columns(3)

        with col1:
            view_mode = st.radio(
                "View Mode",
                ["Last 100 lines", "Last 500 lines", "Last 1000 lines", "Full file"],
                horizontal=False
            )

        with col2:
            filter_text = st.text_input("Filter by text", "")
            filter_level = st.multiselect(
                "Filter by level",
                ["ERROR", "WARNING", "INFO", "DEBUG"],
                default=[]
            )

        with col3:
            auto_refresh = st.checkbox("Auto-refresh", value=False)
            if auto_refresh:
                st.info("Refreshing every 5 seconds...")
                import time
                time.sleep(5)
                st.rerun()

        # Read and display log
        try:
            with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                if view_mode == "Last 100 lines":
                    lines = f.readlines()[-100:]
                elif view_mode == "Last 500 lines":
                    lines = f.readlines()[-500:]
                elif view_mode == "Last 1000 lines":
                    lines = f.readlines()[-1000:]
                else:
                    lines = f.readlines()

            # Apply filters
            if filter_text:
                lines = [line for line in lines if filter_text.lower() in line.lower()]

            if filter_level:
                filtered_lines = []
                for line in lines:
                    if any(level in line for level in filter_level):
                        filtered_lines.append(line)
                lines = filtered_lines

            log_content = ''.join(lines)

            if not log_content.strip():
                st.info("No log entries match the filters")
            else:
                st.code(log_content, language='log')

                # Download button
                st.download_button(
                    label="📥 Download Log",
                    data=log_content,
                    file_name=selected_log,
                    mime="text/plain"
                )

        except Exception as e:
            st.error(f"Error reading log file: {str(e)}")
