@echo off
chcp 65001 > nul
cd /d %~dp0
echo [myHRRadar] 서버를 시작합니다: http://127.0.0.1:8002
python -m uvicorn backend.main:app --reload --port 8002
pause
