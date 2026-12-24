@echo off
rem Open the window using the Python installed on this PC
cd /d "%~dp0"
where pythonw >nul 2>nul || (echo Python 3.12 not found. & pause & exit /b 1)
python -c "import customtkinter, torch, demucs" 2>nul || (echo Please run: pip install -r requirements.txt & pause & exit /b 1)
start "" pythonw "%~dp0KTVGenerator.py"
