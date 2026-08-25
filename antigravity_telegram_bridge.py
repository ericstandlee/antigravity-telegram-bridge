#!/usr/bin/env python3
"""
Antigravity Telegram Remote Approval & Steering Bridge v3.0
============================================================
A modular, secure Python background service connecting Antigravity IDE's
Chrome DevTools Protocol (CDP) debugging interface to Telegram mobile notifications,
AI Risk Badging, Live Telemetry Streaming, and Bi-Directional Remote Control.
"""

import os
import sys
import asyncio
import logging
import subprocess
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

if sys.platform == "win32":
    if sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.stderr is not None:
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

from src.security import SecretRedactor, SecurityManager
from src.approval_manager import ApprovalManager
from src.risk_engine import RiskEngine
from src.telemetry import TelemetryStreamer
from src.cdp_client import AntigravityCDPClient
from src.telegram_bot import AntigravityTelegramBot

# Load environment configuration
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Configure logging (both file and console if available)
LOG_FILE = os.path.join(BASE_DIR, "bridge.log")
log_handlers = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
if sys.stdout is not None:
    log_handlers.append(logging.StreamHandler(sys.stdout))

logging.basicConfig(
    format="%(asctime)s - [%(levelname)s] - %(name)s - %(message)s",
    level=logging.INFO,
    handlers=log_handlers,
)
logger = logging.getLogger("AntigravityTelegramBridge")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
CDP_HOST = os.getenv("CDP_HOST", "localhost").strip()
CDP_PORT_RAW = os.getenv("CDP_PORT", "auto").strip().lower()
CDP_PORT = 9333 if (CDP_PORT_RAW == "auto" or not CDP_PORT_RAW.isdigit()) else int(CDP_PORT_RAW)


PID_FILE = os.path.join(BASE_DIR, ".bridge.pid")


def is_python_process(pid: int) -> bool:
    """Safely verify that a PID belongs to a Python process before termination without opening a console window."""
    try:
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                creationflags=creationflags,
            ).strip().lower()
            return "python" in res
        else:
            with open(f"/proc/{pid}/cmdline", "r") as f:
                return "python" in f.read().lower()
    except Exception:
        return False


def acquire_instance_lock():
    """Ensure only one bridge instance runs by tracking PID in a lockfile with signature verification."""
    current_pid = os.getpid()
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, "r") as f:
                old_pid = int(f.read().strip())
            if old_pid != current_pid and is_python_process(old_pid):
                # Terminate verified old Python bridge instance if still alive
                try:
                    if sys.platform == "win32":
                        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                        subprocess.run(
                            ["taskkill", "/F", "/PID", str(old_pid)],
                            capture_output=True,
                            timeout=5.0,
                            creationflags=creationflags,
                        )
                    else:
                        import signal
                        os.kill(old_pid, signal.SIGTERM)
                    logger.info(f"Safely terminated previous verified bridge process (PID {old_pid})")
                except Exception:
                    pass
        except Exception:
            pass
    try:
        with open(PID_FILE, "w") as f:
            f.write(str(current_pid))
    except Exception as e:
        logger.warning(f"Could not write PID lockfile: {e}")




def release_instance_lock():
    """Remove PID lockfile upon shutdown."""
    try:
        if os.path.exists(PID_FILE):
            os.remove(PID_FILE)
    except Exception:
        pass


async def main():
    acquire_instance_lock()
    logger.info("Initializing Antigravity Telegram Remote Control Bridge v3.0...")

    if not TELEGRAM_BOT_TOKEN or TELEGRAM_BOT_TOKEN == "your_telegram_bot_token_here":
        logger.error("❌ TELEGRAM_BOT_TOKEN is missing or set to placeholder!")
        if sys.stdout is not None:
            print("\n[ERROR] TELEGRAM_BOT_TOKEN is not configured.")
            print("Please edit your .env file with TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
        sys.exit(1)

    # Initialize Security Engine & Risk Engine
    redactor = SecretRedactor()
    security_manager = SecurityManager(TELEGRAM_CHAT_ID)
    risk_engine = RiskEngine()

    # Initialize Telemetry & State Engine
    approval_ttl_raw = os.getenv("APPROVAL_TTL_SECONDS", "0").strip()
    approval_ttl = int(approval_ttl_raw) if approval_ttl_raw.isdigit() else 0
    approval_manager = ApprovalManager(default_ttl_seconds=approval_ttl)
    telemetry_streamer = TelemetryStreamer(chat_id=TELEGRAM_CHAT_ID)

    # Initialize CDP WebSocket Client with Risk & Telemetry Engines
    cdp_client = AntigravityCDPClient(
        host=CDP_HOST,
        port=CDP_PORT,
        redactor=redactor,
        risk_engine=risk_engine,
        telemetry_streamer=telemetry_streamer,
    )

    # Initialize Telegram Bot Service
    bot_service = AntigravityTelegramBot(
        token=TELEGRAM_BOT_TOKEN,
        chat_id=TELEGRAM_CHAT_ID,
        cdp_client=cdp_client,
        approval_manager=approval_manager,
        security_manager=security_manager,
        telemetry_streamer=telemetry_streamer,
        risk_engine=risk_engine,
    )

    # Start Telegram Bot Polling
    await bot_service.start()

    # Launch CDP Listener Loop Task
    cdp_task = asyncio.create_task(cdp_client.listen_loop())

    logger.info("✅ Bridge Service v3.0 is fully active! Listening for events & remote commands...")

    try:
        await asyncio.gather(cdp_task)
    except asyncio.CancelledError:
        pass
    finally:
        logger.info("Stopping Bridge service components...")
        await bot_service.stop()
        release_instance_lock()


def main_cli():
    """CLI entrypoint for antigravity-bridge command."""
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bridge service interrupted by user.")


if __name__ == "__main__":
    main_cli()
