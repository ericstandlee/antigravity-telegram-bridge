# 📋 Changelog

All notable changes to the **Antigravity Telegram Remote Approval Bridge** project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
