# 📱 Telegram Mobile Command Reference & User Guide

This guide details all interactive commands and mobile workflows supported by the **Antigravity Telegram Remote Approval Bridge**.

---

## 📋 Command Matrix

| Command | Aliases | Description | Example Usage |
| :--- | :--- | :--- | :--- |
| `/start` | `/help` | Shows interactive control center with action buttons. | `/start` |
| `/status` | — | Connection status, connected projects, and latency. | `/status` |
| `/projects` | `/targets` | Lists all active Antigravity IDE workspace windows. | `/projects` |
| `/screen` | `/screenshot` | Captures high-res screenshot of IDE viewport. | `/screen` or `/screen 1` |
| `/rollback` | `/undo` | Restores workspace to pre-action Git snapshot. | `/rollback` |
| `/policies` | `/autopilot` | Shows active AutoPilot rules and auto-approvals. | `/policies` |
| `/telemetry` | — | Spawns live updating thought stream card. | `/telemetry` |
| `/steer <text>` | — | Sends instruction to all open agent sessions. | `/steer fix styling on button` |
| `/steer <id> <text>` | — | Sends instruction to a specific project window. | `/steer 1 add unit tests` |
| `/exec <cmd>` | — | Runs shell command in workspace terminal. | `/exec pytest` |
| `/exec <id> <cmd>` | — | Runs command in a specific workspace terminal. | `/exec Suno git status` |
| `/pause` | — | Pauses active AI agent execution. | `/pause` |
| `/resume` | — | Resumes paused AI agent execution. | `/resume` |
| `/cancel` | — | Cancels current agent tool run. | `/cancel` |
| `/test` | — | Dispatches simulated high-risk test prompt. | `/test` |
| `/clear` | — | Purges stale pending approval cards. | `/clear` |

---

## 🎯 Targeted Steering & Command Execution

When working across multiple Antigravity IDE projects simultaneously, you can target specific workspaces using **Target Index** or **Project Name Fuzzy Match**:

### Steering Specific Projects
```text
/steer 1 Refactor the database connection pool
/steer Suno Update metadata tag generator
```

### Remote Terminal Execution
```text
/exec 1 git diff HEAD~1
/exec Portal npm run build
```

---

## 📷 Viewport Screen Capture (`/screen`)

Send `/screen` to capture a live, high-resolution viewport image of the active Antigravity IDE workspace.

- **Use Case**: Check agent progress visually without walking to your workstation or opening remote desktop tools.
- **Multi-Project Support**: Pass a target number (`/screen 2`) to capture alternate workspace windows.

---

## ⏪ 1-Tap Undo & Rollback (`/rollback`)

Every time an approval card or file review is accepted, the bridge automatically creates an isolated Git stash snapshot.

- If an agent generates unexpected file edits or a command causes unwanted state changes:
  1. Send `/rollback` in Telegram.
  2. The bridge issues an instant `git checkout` to the exact pre-execution stash.
  3. You receive a confirmation: `✅ Successfully restored workspace to pre-action snapshot`.

---

## 🛡️ Step-Up High-Risk Confirmation

Commands identified as `🔴 CRITICAL` (e.g. `rm -rf /`, `DROP TABLE`) trigger a 2-step verification challenge in Telegram:
1. Tap **[🔴 Confirm Dangerous Execution]**.
2. A secondary confirmation inline keyboard appears.
3. Tap **[⚠️ YES, PROCEED]** to authorize.
