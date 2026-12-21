@echo off
cd /d "%~dp0"
start "Pagina (uvicorn)" cmd /k python -m uvicorn main:app --reload
start "Bot de Telegram" cmd /k python bot.py
