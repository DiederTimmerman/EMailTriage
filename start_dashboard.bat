@echo off
rem Starts the backend (port 8000) and the Streamlit dashboard (port 8501), then opens the browser.
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

start "Backend" cmd /k "%PY% -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"
timeout /t 4 /nobreak >nul
start "Dashboard" cmd /k "%PY% -m streamlit run frontend\app_multi.py --server.port 8501"
timeout /t 5 /nobreak >nul
start "" http://localhost:8501
