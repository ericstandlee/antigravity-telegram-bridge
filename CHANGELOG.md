# 📋 Changelog

All notable changes to the **Antigravity Telegram Remote Approval Bridge** project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [3.5.0] - 2026-08-25

### Added
- **AutoPilot Policy-as-Code Engine (`src/policy_engine.py`)**:
  - Declarative policy rules via `policies.json` or `policies.yaml` for autonomous auto-approval of safe, routine operations (e.g. `git status`, test runners, read-only diagnostic commands).
  - **Anti-Chaining Shell Sentinel**: Automatically catches compound operators (`;`, `&&`, `||`, `|`, `$()`, subshells) to prevent command injection from bypassing manual authorization.
  - Interactive Telegram policy management via `/policies` and `/autopilot`.
- **Pre-Execution Git Snapshot & Rollback Sentinel (`src/rollback_manager.py`)**:
  - Zero-footprint pre-execution git stash snapshots created before applying file modifications or executing high-risk commands.
  - 1-tap mobile `/rollback` and `/undo` command in Telegram to instantly revert workspace changes.
- **Live IDE Screen Capture (`/screen` / `/screenshot`)**:
  - Direct headless viewport screenshot capture via Chrome DevTools Protocol (`Page.captureScreenshot`) sent immediately to Telegram as high-resolution photo messages.
- **Bi-Directional Voice Note Steering**:
  - Seamless speech recognition handler allowing developers to send voice notes on mobile Telegram to steer running Antigravity IDE agents.
- **Shannon Entropy Secret Detection (`src/security.py`)**:
  - Dynamic high-entropy token and credential sanitizer detecting raw keys, base64 blobs, and bearer tokens across tool parameters.
- **Headless & Containerized Deployments**:
  - Added production `Dockerfile` and `docker-compose.yml` for isolated server and remote headless machine deployments.
- **Windows Zero-Window Service Daemon Management**:
  - Added `start_bridge_bg.vbs`, `stop_bridge.bat`, `register_startup.bat`, and `unregister_startup.bat` for background execution without console popups.

### Changed
- Refactored `AntigravityTelegramBot` to integrate `PolicyEngine` and `RollbackManager` into the core approval lifecycle.
- Expanded automated test suite to 101 comprehensive unit and integration tests across all security, CDP, and bot components.

---

## [3.1.0] - 2026-08-16

### Added
- **Multi-Instance Project Target Isolation**: Dedicated WebSocket routing ensures approvals and synthetic clicks execute strictly inside the specific project window without leaking to other open projects.
- **Configurable / Infinite TTL**: Support for `APPROVAL_TTL_SECONDS=0` in `.env` to prevent prompts from timing out during long unattended workflows.
- **Persistent DOM Attribute Stamping**: Ensured `allowEl.dataset.teleId` is permanently stamped onto nodes for reliable "Accept All Files" button resolution.
- **Expanded Secret Redactor**: Added pattern matchers for Gemini/Google Cloud keys (`AIza...`), GitHub PATs (`ghp_...`, `github_pat_...`), AWS Access Keys (`AKIA...`), and Slack tokens.
- **HTML Message Sanitizer & Length Capper**: Added `safe_truncate_html()` and HTML entity escaping to eliminate Telegram `400 Bad Request` exceptions.
- **Targeted Steering & Execution**: Extended `/steer` and `/exec` to accept project indices or name filters (e.g., `/steer 1 <prompt>`).
- **Comprehensive Packaging & CI/CD**: Added `pyproject.toml`, GitHub Actions workflows for multi-OS testing, and cross-platform installation scripts.

### Fixed
- Fixed bug where leaf node parsing split numerical identifiers from multi-choice radio labels.
- Fixed issue where "Accept All Files" buttons failed to click due to unstamped DOM attributes.
- Fixed cross-project broadcast clicks unintentionally approving active dialogs across multiple open IDE instances.

---

## [3.0.0] - 2026-08-16

### Added
- **Multi-Choice Synthetic Click Engine**: Support for multi-row options, "Always Allow", and synthetic pointer/mouse dispatch.
- **Multi-Instance CDP Auto-Discovery**: Automatic scanning across port range 9333–9499.
- **Live Thought Stream & Telemetry Hub**: Updating Telegram card showing real-time agent status and thought history.
- **4-Tier Risk Assessment Engine**: Classifying actions with CRITICAL, HIGH, MEDIUM, and LOW risk badges.

---

## [1.0.0] - 2026-08-16

### Added
- Initial release of Antigravity Telegram Remote Control Bridge.
- Basic command approval cards and Telegram bot commands.
