# 🛡️ Security Policy & Architecture

The **Antigravity Telegram Remote Approval Bridge** is engineered with security, privacy, and secret defense as foundational requirements. Because the bridge manages execution authorization for local AI agents, strict safeguards are enforced.

---

## 🔒 Security Architecture

### 1. Zero-Trust Chat ID Whitelisting
- Every incoming Telegram message, slash command, and inline button callback is authenticated against `TELEGRAM_CHAT_ID`.
- Any message or interaction originating from an unauthorized user or chat is rejected without execution.
- Feedback mode and command executions verify chat ownership before every dispatch.

### 2. Multi-Layer Secret Redaction
Before any command line, file path, or event context is rendered or transmitted over the Telegram Bot API, it passes through the **Secret Redactor Engine** ([`src/security.py`](src/security.py)), which automatically sanitizes:
- **Google Cloud & Gemini API Keys**: `AIza[0-9A-Za-z-_]{35}`
- **GitHub Personal Access Tokens**: `ghp_[0-9a-zA-Z]{36}`, `github_pat_[0-9a-zA-Z_]{82}`
- **AWS Access Key IDs & Secrets**: `AKIA[0-9A-Z]{16}`, AWS secret tokens
- **Slack Bot & User Tokens**: `xoxb-[0-9]{11,13}-[0-9]{11,13}-[a-zA-Z0-9]{24}`
- **Generic Bearer / Auth Headers**: `bearer\s+[A-Za-z0-9\-\._~\+\/]+=*`
- **Private Keys & Password assignments**: RSA private keys, `password=...`, `secret=...`

### 3. Localhost CDP Communication
- All CDP (Chrome DevTools Protocol) communication happens exclusively on local loopback sockets (`127.0.0.1` / `localhost`).
- No external proxy servers, remote cloud bridges, or intermediary analytics servers are used.

### 4. Process Isolation & Target Project Tagging
- Approvals are tagged with the specific originating WebSocket endpoint (`target_ws_url`).
- Synthetic clicks are executed exclusively inside the targeted project instance to prevent cross-project execution leakage.

---

## 🚨 Reporting a Vulnerability

If you discover a security vulnerability in this project, please follow these steps:

1. **Do NOT disclose the issue publicly** in GitHub Issues or public forums.
2. Email the maintainers with:
   - Description of the vulnerability
   - Steps to reproduce
   - Potential impact
3. We will acknowledge receipt within **48 hours** and provide a patch timeline.

---

## ⚠️ Security Disclaimer & Use At Your Own Risk

- **No Absolute Security Warranty**: The heuristic secret redaction engine, Shannon entropy calculations, anti-chaining sentinels, HMAC validation, and risk scoring systems provided in this repository are defense-in-depth utility tools. They do **NOT** constitute an impenetrable security boundary or guarantee against sophisticated prompt injection, novel credential formats, zero-day vulnerabilities, or malicious command execution.
- **Developer Responsibility**: Users and operators are solely responsible for securing their Telegram bot credentials, keeping their `TELEGRAM_CHAT_ID` confidential, maintaining local network/firewall boundaries, and carefully inspecting agent actions prior to granting execution approval.
- **Zero Liability & No Promises**: The authors, contributors, and maintainers make **NO PROMISES, REPRESENTATIONS, OR WARRANTIES OF SECURITY** and disclaim all liability for any security incidents, credential exposures, data loss, machine compromises, or unintended operations resulting from the use of this software.

---

## 📦 Supported Versions

| Version | Supported |
| :--- | :--- |
| `3.5.x` | ✅ Yes (Current Release) |
| `3.1.x` | ⚠️ Critical fixes only |
| `< 3.1` | ❌ Unsupported |
