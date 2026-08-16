#!/usr/bin/env bash
set -e

echo "========================================================"
echo "  Antigravity Telegram Bridge 1-Click Installer (Unix)  "
echo "========================================================"
echo ""

# Check for Python 3
if ! command -v python3 &> /dev/null; then
    echo "[ERROR] python3 is not installed or not in PATH!"
    echo "Please install Python 3.10+ using your package manager (brew, apt, dnf)."
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Create virtual environment
if [ ! -d ".venv" ]; then
    echo "[INFO] Creating Python virtual environment in .venv..."
    python3 -m venv .venv
fi

# Activate virtual environment
echo "[INFO] Activating virtual environment..."
source .venv/bin/activate

# Install package
echo "[INFO] Installing package and dependencies..."
python -m pip install --upgrade pip
pip install -e .

# Copy .env.example if .env does not exist
if [ ! -f ".env" ]; then
    if [ -f ".env.example" ]; then
        echo "[INFO] Creating initial .env from .env.example..."
        cp .env.example .env
        echo ""
        echo "========================================================"
        echo "[IMPORTANT] Configuration Required!"
        echo "Please edit the .env file with your:"
        echo "  1. TELEGRAM_BOT_TOKEN (from @BotFather)"
        echo "  2. TELEGRAM_CHAT_ID (from @userinfobot)"
        echo "========================================================"
    fi
fi

chmod +x run_bridge.sh 2>/dev/null || true

echo ""
echo "========================================================"
echo "✅ Installation Complete!"
echo "To start the bridge, run: ./run_bridge.sh"
echo "========================================================"
