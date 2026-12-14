#!/data/data/com.termux/files/usr/bin/bash
set -e

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

echo "============================================================================"
echo "  AMAZON SCRAPER API - ANDROID TERMUX WORKER NODE SETUP"
echo "============================================================================"
echo "  Folder: $APP_DIR"
echo "  IMPORTANT: Install Termux from F-Droid (NOT Google Play Store)."
echo "============================================================================"
echo ""

read -r -p "Enter local port [default: 8765]: " API_PORT
API_PORT="${API_PORT:-8765}"

read -r -p "Enter Cloudflare subdomain name (e.g. node3, phone1) [default: node3]: " NODE_SUB
NODE_SUB="${NODE_SUB:-node3}"

echo ""
echo "[1/5] Upgrading Termux base packages & installing Python, lxml, pillow, cloudflared..."
pkg update -y
pkg upgrade -y -o Dpkg::Options::="--force-confold"
pkg install -y python git cloudflared python-lxml python-pillow curl clang libffi openssl rust binutils

echo ""
echo "[2/5] Creating virtual environment (--system-site-packages) & installing Python deps..."
if [ ! -d "$APP_DIR/.venv" ]; then
    python -m venv --system-site-packages "$APP_DIR/.venv"
fi
"$APP_DIR/.venv/bin/python" -m pip install --upgrade pip
"$APP_DIR/.venv/bin/pip" install bottle cheroot beautifulsoup4 marshmallow curl_cffi

echo ""
echo "[3/5] Acquiring Termux wake-lock (prevents Android CPU sleep)..."
termux-wake-lock 2>/dev/null || true

echo ""
echo "============================================================================"
echo "[4/5] CLOUDFLARE TUNNEL SETUP STEPS (DO THIS IN YOUR BROWSER NOW)"
echo "============================================================================"
echo ""
echo "  Step A - Create Tunnel in Cloudflare Dashboard:"
echo "    1. Open https://dash.cloudflare.com"
echo "    2. Networking -> Tunnels -> Create a tunnel -> Cloudflared"
echo "    3. Name it: android-${NODE_SUB} -> Save tunnel"
echo "    4. Copy ONLY the long Tunnel Token (starts with eyJ...)"
echo ""
read -r -p "Paste your Cloudflare Tunnel Token (or press Enter to skip for now): " CF_TOKEN
CF_TOKEN="${CF_TOKEN#cloudflared service install }"
CF_TOKEN="${CF_TOKEN#cloudflared.exe service install }"
CF_TOKEN="${CF_TOKEN#cloudflared tunnel run --token }"

if [ -n "$CF_TOKEN" ]; then
    printf "%s" "$CF_TOKEN" > "$APP_DIR/.cf_token"
    chmod 600 "$APP_DIR/.cf_token"
fi

echo ""
echo "[5/5] Creating start_termux.sh, stop_termux.sh, restart_termux.sh..."

cat > "$APP_DIR/start_termux.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$APP_DIR"
termux-wake-lock 2>/dev/null || true

# Start API server in background
if ! pgrep -f "$APP_DIR/run.py" >/dev/null 2>&1; then
    PORT=$API_PORT nohup "$APP_DIR/.venv/bin/python" "$APP_DIR/run.py" >> "$APP_DIR/server.log" 2>&1 &
    echo "Started Amazon Scraper API on Port $API_PORT (PID \$!)"
else
    echo "Amazon Scraper API is already running."
fi

# Start Cloudflare Tunnel in background if token is saved
if [ -f "$APP_DIR/.cf_token" ]; then
    if ! pgrep -f "cloudflared tunnel run" >/dev/null 2>&1; then
        TOKEN="\$(cat "$APP_DIR/.cf_token")"
        nohup cloudflared tunnel run --token "\$TOKEN" >> "$APP_DIR/tunnel.log" 2>&1 &
        echo "Started Cloudflare Tunnel (PID \$!)"
    else
        echo "Cloudflare Tunnel is already running."
    fi
else
    echo "[WARN] No .cf_token found. Run setup_termux_node.sh to save your token."
fi

sleep 3
echo ""
echo "Local health check (http://localhost:$API_PORT/health):"
curl -s "http://localhost:$API_PORT/health"
echo ""
EOF

cat > "$APP_DIR/stop_termux.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
pkill -f "$APP_DIR/run.py" 2>/dev/null && echo "Stopped Amazon Scraper API." || echo "API was not running."
pkill -f "cloudflared tunnel run" 2>/dev/null && echo "Stopped Cloudflare Tunnel." || echo "Tunnel was not running."
termux-wake-unlock 2>/dev/null || true
EOF

cat > "$APP_DIR/restart_termux.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
bash "$APP_DIR/stop_termux.sh"
sleep 2
bash "$APP_DIR/start_termux.sh"
EOF

chmod +x "$APP_DIR/start_termux.sh" "$APP_DIR/stop_termux.sh" "$APP_DIR/restart_termux.sh"

echo ""
echo "Starting API + Tunnel now..."
bash "$APP_DIR/start_termux.sh"

echo ""
echo "============================================================================"
echo "  FINAL 3 STEPS TO FINISH ANDROID WORKER NODE"
echo "============================================================================"
echo ""
echo "  1. Android Battery Setting (VERY IMPORTANT):"
echo "     Phone Settings -> Apps -> Termux -> Battery -> Unrestricted"
echo "     (So Android does not kill Termux when the screen is locked.)"
echo ""
echo "  2. Cloudflare Tunnel Route (in https://dash.cloudflare.com):"
echo "     - Open tunnel 'android-${NODE_SUB}' -> + Add route -> Published application"
echo "     - Subdomain:   ${NODE_SUB}"
echo "     - Domain:      goldenmarkstore.com"
echo "     - Service URL: http://localhost:${API_PORT}"
echo "     - Test:        https://${NODE_SUB}.goldenmarkstore.com/health"
echo ""
echo "  3. Add to cPanel WORKER_NODES:"
echo "     - Append: ,https://${NODE_SUB}.goldenmarkstore.com"
echo "     - Click SAVE -> run 'git checkout -- passenger_wsgi.py' -> click RESTART"
echo ""
echo "  Useful commands in Termux:"
echo "     bash ~/amazon-scraper-api/start_termux.sh"
echo "     bash ~/amazon-scraper-api/stop_termux.sh"
echo "     bash ~/amazon-scraper-api/restart_termux.sh"
echo "============================================================================"
