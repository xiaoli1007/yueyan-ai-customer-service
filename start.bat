@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Starting Yueyan AI customer service v1.2 ...
python server.py
if errorlevel 1 pause
