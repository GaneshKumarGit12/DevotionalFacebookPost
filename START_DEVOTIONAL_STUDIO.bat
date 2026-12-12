@echo off
setlocal
title Devotional Post Studio
cd /d "%~dp0"

echo ======================================================================
echo                   Devotional Post Studio Launcher
echo ======================================================================
echo.
echo Starting FastAPI Backend (http://localhost:8000)...
start "Devotional Backend" cmd /k "cd /d %~dp0backend && .venv\Scripts\uvicorn.exe app.main:app --reload --port 8000"

timeout /t 2 /nobreak >nul
echo Starting React Frontend (http://localhost:5173)...
start "Devotional Frontend" cmd /k "cd /d %~dp0frontend && npm run dev"

timeout /t 3 /nobreak >nul
start "" "http://localhost:5173"
echo Studio launched in your browser!
