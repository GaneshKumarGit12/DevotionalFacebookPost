@echo off
setlocal EnableDelayedExpansion
title Open Facebook in Edge - Devotional Post Studio
set "SESSION_DIR="

REM Load FB_BROWSER_SESSION_DIR from local .env if configured
if exist "%~dp0.env" (
    for /f "usebackq tokens=1,* delims==" %%A in ("%~dp0.env") do (
        if /i "%%A"=="FB_BROWSER_SESSION_DIR" set "SESSION_DIR=%%B"
    )
)

if "%SESSION_DIR%"=="" set "SESSION_DIR=%~dp0user_data\automation_session"
if not exist "%SESSION_DIR%" mkdir "%SESSION_DIR%" 2>nul

echo ======================================================================
echo       Devotional Post Studio - Facebook Edge Session Helper
echo ======================================================================
echo.
echo [1/2] Cleaning stale Chromium lockfiles...
del /f /q "%SESSION_DIR%\SingletonLock" 2>nul
del /f /q "%SESSION_DIR%\SingletonCookie" 2>nul
del /f /q "%SESSION_DIR%\SingletonSocket" 2>nul
del /f /q "%SESSION_DIR%\lockfile" 2>nul

echo [2/2] Opening Microsoft Edge with profile: "%SESSION_DIR%"
set "EDGE_EXE="
if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" set "EDGE_EXE=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if exist "C:\Program Files\Microsoft\Edge\Application\msedge.exe" set "EDGE_EXE=C:\Program Files\Microsoft\Edge\Application\msedge.exe"

if "%EDGE_EXE%"=="" (
    start "" msedge.exe --new-window --user-data-dir="%SESSION_DIR%" --no-first-run --no-default-browser-check "https://www.facebook.com/"
) else (
    start "" "%EDGE_EXE%" --new-window --user-data-dir="%SESSION_DIR%" --no-first-run --no-default-browser-check "https://www.facebook.com/"
)

echo.
echo Sign in to Facebook and verify your Page, then close Edge before posting.
pause
