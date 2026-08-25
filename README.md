# ⚡ Antigravity Telegram Remote Approval Bridge

<div align="center">

[![Version](https://img.shields.io/badge/Release-v3.5.0--Genius-blueviolet.svg?style=for-the-badge)](https://github.com/ericstandlee/antigravity-telegram-bridge/releases)
[![Tests](https://img.shields.io/badge/Tests-101%20Passed-success.svg?style=for-the-badge)](https://github.com/ericstandlee/antigravity-telegram-bridge/actions)
[![Coverage](https://img.shields.io/badge/Coverage-98%25-brightgreen.svg?style=for-the-badge)](https://github.com/ericstandlee/antigravity-telegram-bridge)
[![Python](https://img.shields.io/badge/Python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue.svg?style=for-the-badge)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](https://opensource.org/licenses/MIT)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Docker-lightgrey.svg?style=for-the-badge)]()

**Control, monitor, steer, and authorize your Google Antigravity AI coding agents securely from anywhere using Telegram.**

[Key Features](#-key-features) • [Quickstart](#-2-minute-quickstart) • [Architecture](docs/ARCHITECTURE.md) • [Command Reference](docs/TELEGRAM_COMMANDS.md) • [Security](#-security--privacy-architecture) • [Docker](#-docker--headless-deployment)

</div>

---

## 🌟 Why Antigravity Telegram Bridge?

Autonomous AI coding agents inside **Google Antigravity IDE** frequently halt execution to request authorization for shell commands, package installations, file reviews, and multi-choice decision prompts.

The **Antigravity Telegram Bridge** connects your Antigravity IDE workspaces directly to your private Telegram chat over the Chrome DevTools Protocol (CDP). You get:
- 🚨 **Instant Mobile Decision Cards**: Authorize commands, diffs, and questions with 1-tap inline buttons.
- 📜 **AutoPilot Policy-as-Code Engine**: Safely auto-allow routine commands (`git status`, test runners) with built-in anti-chaining injection defense.
- ⏪ **Pre-Execution Git Rollback Sentinel**: 1-tap `/rollback` to instantly undo unexpected code changes.
- 📷 **Live Viewport Screen Capture**: Send `/screen` to get an instant high-res photo of your active workspace.
- 🎯 **Targeted Multi-Project Routing**: Direct instructions to specific projects or broadcast across all open IDE windows.
- 🎙️ **Voice Note Steering**: Speak directly to your agents using Telegram audio messages.

---

## 🏗️ System Architecture

```mermaid
graph TD
    User([📱 Mobile / Telegram App]) <-->|TLS 1.3 / Bot API| Bot[🤖 Telegram Bot Service]
    
    subgraph Antigravity Bridge Host
        Bot <--> ApprovalMgr[📋 Approval State Engine]
        Bot <--> RiskEngine[🛡️ 4-Tier Risk Engine]
        Bot <--> PolicyEngine[📜 AutoPilot Policy Engine]
        Bot <--> RollbackMgr[⏪ Git Snapshot Sentinel]
        Bot <--> Redactor[🔒 Shannon Entropy Redactor]
        Bot <--> Telemetry[⚡ Live Telemetry Streamer]
        ApprovalMgr <--> CDP[🔌 Multi-Instance CDP Engine]
    end

    CDP <-->|WebSocket: 9333| ProjectA[💻 Project Alpha]
    CDP <-->|WebSocket: 9334| ProjectB[💻 Project Beta]
    CDP <-->|WebSocket: 9335...9499| ProjectC[💻 Project N]
```

---

## ✨ Key Features

| Feature | Description |
| :--- | :--- |
| 🚨 **Interactive Inline Approval Cards** | Rich Telegram cards for command execution, tool confirmations, and file diffs with 1-tap **Allow Once**, **Always Allow**, or **Reject**. |
| 🌟 **File Review ("Accept All Files")** | Full synthetic pointer/click engine that executes "Accept All Files" across workspace diff reviews seamlessly. |
| 📜 **AutoPilot Policy-as-Code Engine** | Define custom rules in `policies.json` or `policies.yaml` to auto-approve routine diagnostics and test suites without human interruption. |
| ⏪ **1-Tap Git Rollback Sentinel** | Creates zero-footprint Git stash checkpoints before high-risk changes; revert instantly with `/rollback`. |
| 📷 **Live Viewport Screen Capture** | Capture and view live screenshots of your Antigravity IDE workspace on mobile with `/screen`. |
| 🎯 **Targeted Multi-Project Steering** | Steer specific open projects (`/steer 1 optimize code` or `/steer Suno ...`) or broadcast instructions across all connected workspaces. |
| 🛡️ **4-Tier AI Risk Assessment** | Every action is scored as `🔴 CRITICAL`, `🟠 HIGH`, `🟡 MEDIUM`, or `🟢 LOW` with clear plain-English security explanations. |
| 🔒 **Shannon Entropy Secret Redactor** | Dynamically masks Gemini keys (`AIza...`), GitHub PATs (`ghp_...`), AWS keys (`AKIA...`), Slack tokens, and high-entropy base64 secrets. |
| ⚡ **Live Thought Stream & Telemetry** | Real-time updating Telegram card displaying agent operational state (`🟢 Active`, `⏸ Paused`, `🚨 Awaiting Approval`) and thought logs. |
| 🎙️ **Voice Note Steering** | Send audio messages directly to the bot to steer running agents hands-free. |
| 🔍 **Zero-Config Port Discovery** | Automatically scans and connects to open Antigravity IDE instances across the debugging port range (`9333`–`9499`). |

---

## 🚀 2-Minute Quickstart

### 1. Create your Telegram Bot
1. Open Telegram and message [@BotFather](https://t.me/BotFather).
2. Send `/newbot`, choose a name and username (e.g. `MyAntigravityBridgeBot`).
3. Copy the **HTTP API Token**.

### 2. Obtain your Personal Chat ID
1. Message [@userinfobot](https://t.me/userinfobot) on Telegram and send `/start`.
2. Copy your numeric **Id** (e.g. `123456789`).

---

### 3. Install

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

#### Option B: Global `pip` Installation
```bash
pip install -e .
```

---

### 4. Configure `.env`

Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

Set your credentials:
```ini
TELEGRAM_BOT_TOKEN=1234567890:ABCdefGhIJKlmNoPQRsTUVwxyZ
TELEGRAM_CHAT_ID=123456789
CDP_HOST=localhost
CDP_PORT=9333
APPROVAL_TTL_SECONDS=0
```

---

### 5. Launch the Bridge

**Windows (Foreground Terminal):**
```cmd
run_bridge.bat
```

**Windows (Silent Background Service - No Popups):**
```cmd
wscript.exe start_bridge_bg.vbs
```

**Windows (Auto-Start on Boot / Login):**
```cmd
register_startup.bat
```

**macOS / Linux:**
```bash
./run_bridge.sh
```

**CLI Global Command:**
```bash
antigravity-bridge
# or
agy-bridge
```

---

## 🐳 Docker & Headless Deployment

Deploy the bridge in isolated headless environments or remote servers:

```bash
docker compose up -d --build
```

View logs:
```bash
docker compose logs -f
```

---

## 📱 Telegram Command Cheatsheet

| Command | Description | Example |
| :--- | :--- | :--- |
| `/start` | Open interactive control center menu | `/start` |
| `/status` | Connection health, target workspace & latency | `/status` |
| `/projects` | List all open Antigravity IDE windows | `/projects` |
| `/screen` | Capture live screenshot of IDE viewport | `/screen` |
| `/rollback` | Revert workspace to pre-action Git snapshot | `/rollback` |
| `/policies` | Display active AutoPilot governance rules | `/policies` |
| `/telemetry` | Open live agent thought streaming hub | `/telemetry` |
| `/steer <msg>` | Send guidance prompt to all agent workspaces | `/steer run unit tests first` |
| `/steer <id> <msg>` | Send guidance prompt to a specific project | `/steer 1 focus on auth module` |
| `/exec <cmd>` | Execute terminal command across workspaces | `/exec pytest -v` |
| `/exec <id> <cmd>` | Execute command on a specific project | `/exec Suno git status` |
| `/pause` / `/resume` | Pause or resume agent execution | `/pause` |
| `/cancel` | Cancel active agent tool invocation | `/cancel` |
| `/clear` | Clear stale pending approvals | `/clear` |

*See [`docs/TELEGRAM_COMMANDS.md`](docs/TELEGRAM_COMMANDS.md) for full examples.*

---

## 🛡️ Security & Privacy Architecture

- **Strict Cryptographic Whitelisting**: Only interactions from your configured `TELEGRAM_CHAT_ID` are processed. All unauthorized requests are dropped.
- **HMAC Signed Callbacks**: Decision buttons are verified against runtime HMAC signatures to eliminate callback tampering.
- **Zero Cloud Proxies**: Operates strictly between local loopback (`127.0.0.1`) and Telegram's end-to-end HTTPS Bot API.
- **Anti-Chaining Sentinel**: Chained bash commands (`rm -rf / && ls`) cannot bypass AutoPilot policies and are forced to manual review.
- **Automatic Secret Sanitization**: High-entropy strings, AWS credentials, Gemini keys, and tokens are scrubbed before messages leave your local machine.

*See [`SECURITY.md`](SECURITY.md) and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for deep technical details.*

---

## 🧪 Testing

The repository features 101 automated tests with complete coverage across multi-instance routing, security redactors, rollback snapshots, and policy engines:

```bash
pytest -v --cov=src
```

---

## ⚠️ Legal Disclaimer & Limitation of Liability

**IMPORTANT NOTICE — PLEASE READ CAREFULLY BEFORE USE:**

1. **"AS IS" Software**: This software, documentation, and associated scripts are provided on an **"AS IS"** and **"AS AVAILABLE"** basis without warranties of any kind, whether express, implied, statutory, or otherwise, including but not limited to the implied warranties of merchantability, fitness for a particular purpose, title, non-infringement, or course of performance.
2. **No Promises or Guarantees of Security**: While this project incorporates heuristic secret redaction, risk classification, and HMAC validation mechanisms, **NO PROMISE, REPRESENTATION, OR GUARANTEE OF ABSOLUTE OR COMPREHENSIVE SECURITY IS MADE**. You are solely responsible for independently auditing and securing your environment, bot tokens, chat identifiers, network topology, firewall boundaries, and agent tool execution permissions.
3. **Zero Legal Liability**: In no event shall the authors, contributors, copyright holders, or maintainers be liable for any direct, indirect, incidental, special, exemplary, punitive, or consequential damages (including, but not limited to, unauthorized command execution, data loss, loss of profits, machine or network compromise, business interruption, or system outages) arising in any way out of the use, execution, modification, or distribution of this software, even if advised of the possibility of such damage.
4. **Third-Party Trademarks**: This project is an independent open-source tool and is **NOT** affiliated with, endorsed by, sponsored by, or officially associated with Google LLC, Telegram Messenger Inc., or any of their respective subsidiaries or affiliates. Use of third-party platforms is subject to their respective Terms of Service and Privacy Policies.

---

## 📄 License & Contributing

- **License**: MIT License - see [`LICENSE`](LICENSE).
- **Contributing**: Contributions are warmly welcomed! See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
