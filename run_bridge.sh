#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -d ".venv" ]; then
    echo "[INFO] Environment not set up yet. Running installer..."
    ./install.sh
fi

source .venv/bin/activate

if [ ! -f ".env" ]; then
    echo "[ERROR] .env file is missing! Please configure your .env file."
    exit 1
fi

echo "========================================================"
echo "  Starting Antigravity Telegram Remote Approval Bridge  "
echo "========================================================"
python antigravity_telegram_bridge.py
