@echo off
cd /d "%~dp0"
python -c "import requests, bs4" 2>nul
if errorlevel 1 (
  echo Installing dependencies...
  python -m pip install requests beautifulsoup4
)
start "" http://127.0.0.1:8765
python serve.py
