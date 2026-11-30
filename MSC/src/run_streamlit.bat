@echo off
echo ============================================
echo Healthcare Claims Denial Prediction System
echo Streamlit Web Interface
echo ============================================
echo.

REM Activate virtual environment
echo Activating virtual environment...
call .venv\Scripts\activate.bat

REM Check if activation was successful
if errorlevel 1 (
    echo ERROR: Failed to activate virtual environment
    echo Please ensure .venv exists and is properly set up
    pause
    exit /b 1
)

echo Virtual environment activated
echo.

REM Start Streamlit
echo Starting Streamlit application...
echo.
echo The application will open in your default browser
echo URL: http://localhost:8501
echo.
echo Press Ctrl+C to stop the server
echo.

streamlit run streamlit_app.py

pause
