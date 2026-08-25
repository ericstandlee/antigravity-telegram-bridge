# 🏛️ Architecture & System Design Specification

The **Antigravity Telegram Remote Approval Bridge** bridges local **Google Antigravity IDE** developer workspaces with a secure mobile **Telegram Bot** interface via the **Chrome DevTools Protocol (CDP)**.

---

## 1. High-Level System Architecture

```mermaid
graph TB
    subgraph Mobile Interface
        User([📱 Developer on Telegram])
    end

    subgraph Telegram Cloud API
        BotAPI[🤖 Telegram Bot API Gateway]
    end

    subgraph Bridge Host Service
        BotService[⚡ AntigravityTelegramBot]
        SecMgr[🔒 SecurityManager & HMAC Redactor]
        RiskEng[🛡️ 4-Tier RiskEngine]
        PolicyEng[📜 AutoPilot PolicyEngine]
        RollbackMgr[⏪ Pre-Execution RollbackManager]
        ApprovalMgr[📋 ApprovalManager Store]
        TelemetryHub[📊 TelemetryStreamer Hub]
        CDPEngine[🔌 AntigravityCDPClient]
    end

    subgraph Local Developer Workspaces
        IDE1[💻 Project 1 - Port 9333]
        IDE2[💻 Project 2 - Port 9334]
        IDEN[💻 Project N - Port 9335...9499]
    end

    User <-->|Encrypted Chat| BotAPI
    BotAPI <-->|Long-Polling TLS 1.3| BotService
    
    BotService --> SecMgr
    BotService --> RiskEng
    BotService --> PolicyEng
    BotService --> RollbackMgr
    BotService --> ApprovalMgr
    BotService --> TelemetryHub
    BotService <--> CDPEngine
    
    CDPEngine <-->|WebSocket JSON-RPC| IDE1
    CDPEngine <-->|WebSocket JSON-RPC| IDE2
    CDPEngine <-->|WebSocket JSON-RPC| IDEN
```

---

## 2. Core Subsystems

### 2.1 Multi-Instance CDP Client (`src/cdp_client.py`)
- **Port Discovery**: Automatically queries `http://127.0.0.1:<PORT>/json/list` across debugging ports `9333`–`9499`.
- **Target Filtering**: Isolates active Antigravity IDE frontend windows by filtering page targets (`page` or `webview`) with `type == "page"` and valid workspace titles.
- **Bi-Directional JSON-RPC**:
  - `Runtime.enable`, `Console.enable`, `Page.enable`, `DOM.enable`.
  - Event listeners capture live `Console.messageAdded`, `Runtime.consoleAPICalled`, and DOM mutation events representing interactive decision prompts.
- **Synthetic Pointer & DOM Automation**:
  - Executes evaluated JavaScript inside target frames to locate and click approval buttons (`Allow Once`, `Always Allow`, `Reject`, `Accept All Files`).
  - Stamps DOM nodes with unique `data-tele-id` attributes to prevent event deduplication or cross-window click bleeding.

---

### 2.2 AutoPilot Policy-as-Code Engine (`src/policy_engine.py`)
- **Declarative Rulebook**: Loads rules from `policies.json` or `policies.yaml`.
- **Auto-Allow Matching**: Evaluates command regexes against pre-authorized patterns (e.g. `^git status`, `^pytest`, `^ls`).
- **Anti-Chaining Sentinel**: Detects and intercepts compound shell operators (`;`, `&&`, `||`, `|`, `&`, `$()`, backticks) and denies autonomous execution, forcing manual user review.

---

### 2.3 Pre-Execution Rollback Sentinel (`src/rollback_manager.py`)
- **Zero-Footprint Git Stashing**:
  - Executes `git stash create` before approving file reviews or high-risk bash scripts without altering the developer's working tree.
  - Stores lightweight SHA-1 checkpoint hash in memory.
- **1-Tap Rollback**:
  - The `/rollback` or `/undo` command issues `git checkout <HASH> -- .` and `git clean -fd` to restore the exact pre-execution workspace state instantly.

---

### 2.4 Security Manager & Secret Redaction (`src/security.py`)
- **HMAC Callback Signatures**: Every inline Telegram button embeds a cryptographic signature `hmac_sha256(event_id, secret_key)` to prevent callback forgery.
- **Strict User Whitelisting**: Messages from any Telegram `user_id != TELEGRAM_CHAT_ID` are rejected with HTTP 403 equivalents.
- **Shannon Entropy Sanitization**: Scans tool parameters and terminal commands for high-entropy strings, automatically masking:
  - Google / Gemini API keys (`AIza...`)
  - GitHub Personal Access Tokens (`ghp_...`, `github_pat_...`)
  - AWS Access Key IDs (`AKIA...`)
  - Slack Tokens (`xoxb-...`, `xoxp-...`)
  - Private SSH/RSA Keys and database connection strings.

---

### 2.5 4-Tier Risk Assessment Engine (`src/risk_engine.py`)

| Tier | Badge | Criteria & Action |
| :--- | :--- | :--- |
| **CRITICAL** | `🔴 CRITICAL` | Destructive disk operations (`rm -rf /`, `mkfs`, `dd`, `DROP DATABASE`). Requires 2-step step-up confirmation. |
| **HIGH** | `🟠 HIGH` | Privilege escalation (`sudo`, `chmod 777`), secret reading (`cat .env`, `id_rsa`), force git resets (`git push --force`). |
| **MEDIUM** | `🟡 MEDIUM` | Package installations (`npm i`, `pip install`), git state mutations (`git checkout`, `git stash drop`). |
| **LOW** | `🟢 LOW` | Safe read-only diagnostics (`git status`, `ls`, `pytest`). Eligible for AutoPilot. |

---

## 3. Data Flow: Decision Approval Lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant IDE as 💻 Antigravity IDE
    participant CDP as 🔌 CDP Engine
    participant Policy as 📜 Policy Engine
    participant Rollback as ⏪ Rollback Manager
    participant Bot as 🤖 Telegram Bot
    participant User as 📱 Developer

    IDE->>CDP: Event: Tool / Terminal Approval Prompt
    CDP->>Policy: Evaluate Event Details
    alt Policy Matches Auto-Allow
        Policy-->>CDP: Action: AUTO_ALLOW
        CDP->>IDE: Synthetic Click "Allow Once"
        CDP->>Bot: Send Info Notification (Auto-Approved)
    else Requires Manual Confirmation
        CDP->>Rollback: Create Git Snapshot Stash
        Rollback-->>CDP: Stash Hash Created
        CDP->>Bot: Dispatch Inline Approval Card
        Bot->>User: Display Risk Badge, Command, Diffs & Inline Buttons
        User->>Bot: Tap [✅ Allow Once]
        Bot->>Bot: Verify HMAC Signature
        Bot->>CDP: Dispatch Synthetic DOM Click to Target Project
        CDP->>IDE: Click Button (ID stamped)
        IDE-->>CDP: Confirmation Executed
        Bot->>User: Update Card: "✅ Approved by Operator"
    end
```

---

## 4. Security Boundary & Limitation of Liability

- **Experimental Automation Notice**: The integration between Telegram Bot APIs and Chrome DevTools Protocol represents an advanced remote telemetry and approval pipeline. 
- **No Warranty or Guarantees of Security**: All components, sentinels, and redaction filters are provided **"AS IS"** without warranty of any kind. No promise of absolute security or unbreachable protection is made.
- **Operator Due Diligence**: Operators maintain sole responsibility for verifying all commands, file modifications, and agent operations before granting approval. The authors and maintainers assume zero legal liability for any damages, unauthorized execution, or data exposure resulting from the use of this architecture.
