@echo off
setlocal EnableDelayedExpansion
title Amazon Scraper API - Restart Background Server
color 0B

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

set "API_PORT=8765"
if exist "%APP_DIR%\start_api.bat" (
    for /f "tokens=2 delims==" %%a in ('findstr /i /b "set PORT=" "%APP_DIR%\start_api.bat"') do set "API_PORT=%%a"
)

echo ============================================================================
echo   Restarting Amazon Scraper API (Port %API_PORT%)...
echo ============================================================================
echo.

echo [1/3] Stopping existing server on Port %API_PORT%...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%API_PORT% .*LISTENING"') do (
    if not "%%p"=="0" (
        echo   Stopping PID %%p...
        taskkill /F /T /PID %%p >nul 2>&1
    )
)
timeout /t 2 /nobreak >nul

echo.
echo [2/3] Starting server in background...
set "VBS_FILE=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\amazon-scraper-startup.vbs"
if exist "%VBS_FILE%" (
    start "" wscript.exe "%VBS_FILE%"
    goto :check_health
)

if exist "%APP_DIR%\start_api.bat" (
    start "" /B cmd /c "%APP_DIR%\start_api.bat"
    goto :check_health
)

echo   [ERROR] start_api.bat not found. Please run setup_worker_node.bat first.
pause
exit /b 1

:check_health
timeout /t 3 /nobreak >nul
echo.
echo [3/3] Health check (http://localhost:%API_PORT%/health):
curl.exe -s "http://localhost:%API_PORT%/health"
echo.
echo.
echo ============================================================================
echo   DONE. Server is running in background on Port %API_PORT%.
echo ============================================================================
echo.
pause
