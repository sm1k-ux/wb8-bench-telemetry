@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist venv (
    echo [WB8 Bench] Создаю виртуальное окружение Python...
    python -m venv venv
)
call venv\Scripts\activate.bat
pip install -q -r requirements.txt
start "" http://127.0.0.1:8090
python -m uvicorn app_web:app --host 127.0.0.1 --port 8090
pause
