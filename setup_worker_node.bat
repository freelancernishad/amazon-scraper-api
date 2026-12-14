@echo off
setlocal EnableDelayedExpansion
title Amazon Scraper API - Worker Node Setup
color 0A

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

echo ============================================================================
echo   AMAZON SCRAPER API - NEW WINDOWS WORKER NODE SETUP
echo ============================================================================
echo   Project Folder: %APP_DIR%
echo.
echo   TIP: Right-click this file and choose "Run as administrator" so
echo        Cloudflare Tunnel can install as a Windows Service automatically.
echo ============================================================================
echo.

:: ---- STEP 1: Ask Port & Subdomain Name --------------------------------------
set "API_PORT=8765"
set /p "API_PORT=Enter unique local port [default: 8765]: "
if "%API_PORT%"=="" set "API_PORT=8765"

set "NODE_SUB=node2"
set /p "NODE_SUB=Enter Cloudflare subdomain name for this PC (e.g. node2, node3) [default: node2]: "
if "%NODE_SUB%"=="" set "NODE_SUB=node2"

echo.
echo [1/6] Checking Python 3.12 installation...
set "PY_EXE="

for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python3127\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
) do (
    if not defined PY_EXE if exist %%~P set "PY_EXE=%%~P"
)

if not defined PY_EXE (
    where py >nul 2>&1
    if !errorlevel! equ 0 (
        for /f "delims=" %%i in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do set "PY_EXE=%%i"
    )
)

if not defined PY_EXE (
    echo   Python not found. Installing Python 3.12 via winget...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    if not defined PY_EXE if exist "C:\Program Files\Python312\python.exe" set "PY_EXE=C:\Program Files\Python312\python.exe"
    if not defined PY_EXE if exist "C:\Python312\python.exe" set "PY_EXE=C:\Python312\python.exe"
)

if not defined PY_EXE (
    echo.
    echo [ERROR] Could not find Python automatically.
    echo Please install Python 3.12 from https://www.python.org/downloads/
    echo and re-run this script.
    pause
    exit /b 1
)
echo   Using Python: %PY_EXE%

:: ---- STEP 2: Create venv & Install Packages ---------------------------------
echo.
echo [2/6] Setting up virtual environment and installing dependencies...
cd /d "%APP_DIR%"
if not exist "%APP_DIR%\.venv\Scripts\python.exe" (
    "%PY_EXE%" -m venv .venv
)
"%APP_DIR%\.venv\Scripts\python.exe" -m pip install --upgrade pip
"%APP_DIR%\.venv\Scripts\pip.exe" install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] pip install failed. Check the error above.
    pause
    exit /b 1
)

:: ---- STEP 3: Create start_api.bat & Windows Startup VBS ---------------------
echo.
echo [3/6] Creating start_api.bat (Port %API_PORT%) and Windows Startup auto-run...

(
    echo @echo off
    echo cd /d "%APP_DIR%"
    echo set PORT=%API_PORT%
    echo "%APP_DIR%\.venv\Scripts\python.exe" run.py ^>^> "%APP_DIR%\server.log" 2^>^&1
) > "%APP_DIR%\start_api.bat"

set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS_FILE=%STARTUP_DIR%\amazon-scraper-startup.vbs"

(
    echo Set WshShell = CreateObject("WScript.Shell"^)
    echo WshShell.Run """%APP_DIR%\start_api.bat""", 0, False
) > "%VBS_FILE%"

echo   Created: %APP_DIR%\start_api.bat
echo   Created: %VBS_FILE%

:: ---- STEP 4: Start Server & Verify Health -----------------------------------
echo.
echo [4/6] Starting Amazon Scraper API in background on Port %API_PORT%...
start "" wscript.exe "%VBS_FILE%"
timeout /t 4 /nobreak >nul
echo   Health check (http://localhost:%API_PORT%/health):
curl.exe -s "http://localhost:%API_PORT%/health"
echo.

:: ---- STEP 5: Install cloudflared --------------------------------------------
echo.
echo [5/6] Checking Cloudflare Tunnel (cloudflared)...
set "CF_EXE="
where cloudflared >nul 2>&1
if %errorlevel% equ 0 (
    for /f "delims=" %%i in ('where cloudflared') do if not defined CF_EXE set "CF_EXE=%%i"
)
if not defined CF_EXE if exist "C:\Program Files (x86)\cloudflared\cloudflared.exe" set "CF_EXE=C:\Program Files (x86)\cloudflared\cloudflared.exe"
if not defined CF_EXE if exist "C:\Program Files\cloudflared\cloudflared.exe" set "CF_EXE=C:\Program Files\cloudflared\cloudflared.exe"

if not defined CF_EXE (
    echo   Installing Cloudflare.cloudflared via winget...
    winget install --id Cloudflare.cloudflared --accept-package-agreements --accept-source-agreements
    if exist "C:\Program Files (x86)\cloudflared\cloudflared.exe" set "CF_EXE=C:\Program Files (x86)\cloudflared\cloudflared.exe"
    if exist "C:\Program Files\cloudflared\cloudflared.exe" set "CF_EXE=C:\Program Files\cloudflared\cloudflared.exe"
)

if defined CF_EXE (
    echo   Found cloudflared: %CF_EXE%
) else (
    echo   [WARN] cloudflared not found in PATH yet. You may need to reopen terminal after winget install.
)

:: ---- STEP 6: Interactive Cloudflare Tunnel Instructions ---------------------
echo.
echo ============================================================================
echo [6/6] CLOUDFLARE TUNNEL SETUP STEPS (DO THIS IN YOUR BROWSER NOW)
echo ============================================================================
echo.
echo   Step A - Create Tunnel in Cloudflare Dashboard:
echo     1. Open https://dash.cloudflare.com
echo     2. Left sidebar -^> Networking -^> Tunnels -^> Create a tunnel
echo     3. Select "Cloudflared" -^> Name it: laptop-%NODE_SUB% -^> Save tunnel
echo     4. Under "Choose your environment", click "Windows" (64-bit)
echo     5. Copy ONLY the long token (starts with eyJ...) OR the full install command
echo.
set "CF_TOKEN="
set /p "CF_TOKEN=Paste your Cloudflare Tunnel Token here (or press Enter to skip): "

if not "%CF_TOKEN%"=="" (
    :: Strip leading "cloudflared.exe service install " if user pasted full command
    set "CF_TOKEN=!CF_TOKEN:cloudflared.exe service install =!"
    set "CF_TOKEN=!CF_TOKEN:cloudflared service install =!"
    echo.
    echo   Installing Cloudflare Tunnel as a Windows Service...
    if defined CF_EXE (
        "%CF_EXE%" service install !CF_TOKEN!
    ) else (
        cloudflared.exe service install !CF_TOKEN!
    )
    if !errorlevel! equ 0 (
        echo   [OK] Cloudflare Tunnel service installed and running!
    ) else (
        echo   [WARN] Service install returned an error. Make sure you ran this .bat as Administrator!
    )
)

echo.
echo ============================================================================
echo   FINAL 2 STEPS TO CONNECT THIS PC TO CPANEL MASTER
echo ============================================================================
echo.
echo   Step B - Add Public Hostname in Cloudflare Tunnel:
echo     1. On your Tunnel page (laptop-%NODE_SUB%), click "+ Add route" -^> "Published application"
echo     2. Subdomain:   %NODE_SUB%
echo     3. Domain:      goldenmarkstore.com
echo     4. Path:        (leave empty)
echo     5. Service URL: http://localhost:%API_PORT%
echo     6. Click "Add route"
echo     7. Test in browser: https://%NODE_SUB%.goldenmarkstore.com/health
echo.
echo   Step C - Add this PC to cPanel WORKER_NODES:
echo     1. cPanel -^> Setup Python App -^> Environment variables -^> WORKER_NODES
echo     2. Append with comma (no spaces), e.g.:
echo        https://node1.goldenmarkstore.com,https://%NODE_SUB%.goldenmarkstore.com
echo     3. Click SAVE
echo     4. In cPanel Terminal run:
echo        cd /home/mustgyyu/amazon-scraper-api ^&^& git checkout -- passenger_wsgi.py
echo     5. Click RESTART in Setup Python App
echo     6. Verify: https://amazon-scraper-api.goldenmarkstore.com/health
echo.
echo ============================================================================
echo   DONE! This PC will auto-start Port %API_PORT% + Cloudflare Tunnel on every boot.
echo ============================================================================
pause
