# ⚡ Antigravity Telegram Remote Approval Bridge v3.1

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/Python-3.10%2B-brightgreen.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)]()
[![Antigravity IDE](https://img.shields.io/badge/Antigravity%20IDE-Compatible-orange.svg)]()
[![Tests](https://img.shields.io/badge/Tests-87%20Passed-success.svg)]()

> **Control, monitor, steer, and authorize your Google Antigravity AI coding agents securely from anywhere using Telegram.**

---

## 🌟 Why Antigravity Telegram Bridge?

Autonomous AI coding agents in **Google Antigravity IDE** often pause to request authorization for terminal command executions, file modifications, package installations, and dangerous multi-choice actions.

The **Antigravity Telegram Bridge** connects your Antigravity IDE workspaces directly to your private Telegram chat via the Chrome DevTools Protocol (CDP). You get instant mobile alerts, real-time telemetry streaming, multi-project steering, and 1-tap decision execution with zero latency.

---

## 🏗️ Architecture Overview

```mermaid
graph TD
    User([📱 Mobile / Telegram App]) <-->|TLS 1.3 / Bot API| Bot[🤖 Telegram Bot Service]
    
    subgraph Antigravity Bridge Host
        Bot <--> ApprovalMgr[📋 Approval State Engine]
        Bot <--> RiskEngine[🛡️ 4-Tier Risk Engine]
        Bot <--> Redactor[🔒 Secret Redactor]
        Bot <--> Telemetry[⚡ Live Telemetry Streamer]
        ApprovalMgr <--> CDP[🔌 Multi-Instance CDP Engine]
    end

    CDP <-->|WebSocket: 9333| ProjectA[💻 Antigravity Project 1]
    CDP <-->|WebSocket: 9334| ProjectB[💻 Antigravity Project 2]
    CDP <-->|WebSocket: 9335| ProjectC[💻 Antigravity Project N]
```

---

## ✨ Key Features

| Feature | Description |
| :--- | :--- |
| 🚨 **Interactive Inline Approval Cards** | Rich Telegram cards for command execution, tool confirmations, and file diffs with 1-tap **Allow Once**, **Always Allow**, or **Reject**. |
| 🌟 **File Review ("Accept All Files")** | Full synthetic pointer/click engine that executes "Accept All Files" across workspace diff reviews seamlessly. |
| 🎯 **Targeted Multi-Project Steering** | Steer specific open projects (`/steer 1 optimize code` or `/steer Suno ...`) or broadcast instructions across all connected workspaces. |
| 🛡️ **4-Tier AI Risk Assessment** | Every action is scored as `🔴 CRITICAL`, `🟠 HIGH`, `🟡 MEDIUM`, or `🟢 LOW` with clear plain-English security explanations. |
| 🔒 **Multi-Layer Secret Redactor** | Masks Gemini/Google Cloud keys (`AIza...`), GitHub PATs (`ghp_...`), AWS Access Keys (`AKIA...`), and Slack tokens automatically. |
| ⚡ **Live Thought Stream & Telemetry** | Real-time updating Telegram card displaying agent operational state (`🟢 Active`, `⏸ Paused`, `🚨 Awaiting Approval`) and thought logs. |
| 💬 **Deny with Custom Feedback** | Reject a prompt and send natural language redirection instructions straight to the Antigravity agent. |
| ⏱ **Infinite / Configurable TTL** | Set decisions to stay active indefinitely (`TTL = 0`) or configure custom expiration windows (e.g. 30 minutes). |
| 🔍 **Zero-Config Port Discovery** | Automatically scans and connects to open Antigravity IDE instances across the debugging port range (`9333`–`9499`). |

---

## 🚀 2-Minute Quickstart

### 1. Create your Telegram Bot
1. Open Telegram and search for [@BotFather](https://t.me/BotFather).
2. Send `/newbot`, choose a name and username (e.g., `MyAntigravityBridgeBot`).
3. Copy the **HTTP API Token** provided by BotFather.

### 2. Get your Personal Chat ID
1. Search for [@userinfobot](https://t.me/userinfobot) on Telegram and send `/start`.
2. Copy your numeric **Id** (e.g., `123456789`).

---

### 3. Install & Configure

#### Option A: 1-Click Installer (Recommended)

**On Windows:**
```cmd
git clone https://github.com/ericstandlee/antigravity-telegram-bridge.git
cd antigravity-telegram-bridge
install.bat
```

**On macOS / Linux:**
```bash
git clone https://github.com/ericstandlee/antigravity-telegram-bridge.git
cd antigravity-telegram-bridge
chmod +x install.sh run_bridge.sh
./install.sh
```

#### Option B: Manual Setup via `pip`
```bash
git clone https://github.com/ericstandlee/antigravity-telegram-bridge.git
cd antigravity-telegram-bridge
python -m venv .venv

# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -e .
```

---

### 4. Configure `.env`
Copy `.env.example` to `.env` and fill in your credentials:

```bash
# Windows:
copy .env.example .env

# macOS/Linux:
cp .env.example .env
```

Edit `.env`:
```ini
TELEGRAM_BOT_TOKEN=your_bot_token_from_botfather
TELEGRAM_CHAT_ID=your_numeric_chat_id
CDP_HOST=localhost
CDP_PORT=9333
APPROVAL_TTL_SECONDS=0
```

---

### 5. Launch the Bridge!

**Windows:** Double-click `run_bridge.bat` or run:
```cmd
run_bridge.bat
```

**macOS / Linux:**
```bash
./run_bridge.sh
```

**Global CLI (if installed with pip):**
```bash
antigravity-bridge
```

---

## 📱 Telegram Command Reference

Send these commands directly to your bot in Telegram:

| Command | Description | Example |
| :--- | :--- | :--- |
| `/start` or `/help` | Displays interactive control center & help menu | `/start` |
| `/status` | Connection health, target workspace title & port | `/status` |
| `/projects` or `/targets` | Lists all detected Antigravity IDE project windows | `/projects` |
| `/telemetry` | Spawns live updating agent thought & action hub | `/telemetry` |
| `/steer <text>` | Steer all connected IDE workspaces | `/steer run unit tests first` |
| `/steer <target> <text>` | Steer a specific project by index or name | `/steer 1 focus on auth module` |
| `/exec <cmd>` | Execute remote terminal command on workspaces | `/exec pytest tests/` |
| `/exec <target> <cmd>` | Execute command on a specific project | `/exec Suno git status` |
| `/pause` | Pauses active AI agent execution | `/pause` |
| `/resume` | Resumes paused AI agent execution | `/resume` |
| `/cancel` | Halts and cancels current agent operation | `/cancel` |
| `/test` | Sends a simulated high-risk prompt to verify UI buttons | `/test` |
| `/clear` | Clears stale pending approval prompts | `/clear` |

---

## ⚙️ Configuration Reference

| Environment Variable | Default | Description |
| :--- | :--- | :--- |
| `TELEGRAM_BOT_TOKEN` | *(Required)* | API token issued by `@BotFather`. |
| `TELEGRAM_CHAT_ID` | *(Required)* | Authorized Telegram numeric user ID. Blocks all other senders. |
| `CDP_HOST` | `localhost` | Host where Antigravity IDE remote debugging is exposed. |
| `CDP_PORT` | `9333` | Primary CDP debugging port. Auto-discovery scans 9333–9499. |
| `APPROVAL_TTL_SECONDS` | `0` | Prompt expiration in seconds (`0` = never expire, `1800` = 30 min). |

---

## 🛡️ Security & Privacy Architecture

- **Strict User Whitelisting**: Only messages and callback clicks from the configured `TELEGRAM_CHAT_ID` are processed. All unauthorized interactions are immediately rejected with alert dialogs.
- **Local Process Isolation**: All communication occurs directly over local WebSocket loops (`localhost`) and Telegram HTTPS APIs. No third-party servers or telemetry proxies are used.
- **Automatic Secret Masking**: Commands containing API keys, private tokens, passwords, or cloud credentials are redacted before ever leaving your local machine.

See [`SECURITY.md`](SECURITY.md) for full vulnerability policies and architecture details.

---

## 🧪 Running the Automated Test Suite

The project includes an extensive test suite covering all security redactors, multi-project CDP dispatchers, risk engines, and Telegram callback handlers:

```bash
pytest -v
```

---

## 🤝 Contributing

Contributions, bug reports, and feature suggestions are warmly welcomed!
Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) for details on code style and the PR submission process.

---

## 📄 License

This project is licensed under the **MIT License** - see the [`LICENSE`](LICENSE) file for details.
