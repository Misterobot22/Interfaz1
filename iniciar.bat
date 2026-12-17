@echo off
cd /d "%~dp0"
python -c "import pynput, pywebostv" 2>nul || python -m pip install -r requirements.txt --quiet
python server.py
pause
