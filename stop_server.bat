@echo off
setlocal EnableDelayedExpansion
title Amazon Scraper API - Stop Background Server
color 0C

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

set "API_PORT=8765"
if exist "%APP_DIR%\start_api.bat" (
    for /f "tokens=2 delims==" %%a in ('findstr /i /b "set PORT=" "%APP_DIR%\start_api.bat"') do set "API_PORT=%%a"
)

echo ============================================================================
echo   Stopping Amazon Scraper API (Port %API_PORT%)...
echo ============================================================================
echo.

set "STOPPED=0"
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%API_PORT% .*LISTENING"') do (
    if not "%%p"=="0" (
        echo   Killing PID %%p listening on port %API_PORT%...
        taskkill /F /T /PID %%p >nul 2>&1
        set "STOPPED=1"
    )
)

if "%STOPPED%"=="1" (
    echo.
    echo   [OK] Amazon Scraper API on Port %API_PORT% has been stopped.
) else (
    echo   [INFO] No server was running on Port %API_PORT%.
)

echo.
pause
