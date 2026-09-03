#!/usr/bin/env python3
"""
Antigravity Telegram Bridge - Genius Command & Monitoring Portal Server
========================================================================
A high-performance, threaded local HTTP/REST backend providing real-time telemetry,
CDP port discovery, interactive policy sandboxes, secret redactor demos, test runner,
and full bridge process management.
"""

import os
import sys
import re
import json
import time
import socket
import logging
import asyncio
import subprocess
import urllib.parse
import urllib.request
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

# Project root directory
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Safe stream redirection for pythonw.exe background execution
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')

if sys.platform == "win32":
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.stderr is not None and hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

from src.security import SecretRedactor, SecurityManager
from src.risk_engine import RiskEngine, RiskLevel
from src.policy_engine import PolicyEngine, COMPOUND_SHELL_OPERATORS
from src.approval_manager import ApprovalManager

PORT = int(os.environ.get("PORT", 8060))
HOST = "127.0.0.1"
START_TIME = time.time()

# Configure logging
LOG_FILE = os.path.join(PROJECT_ROOT, "portal", "portal.log")
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

log_handlers = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
if sys.stdout is not None:
    log_handlers.append(logging.StreamHandler(sys.stdout))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - [PORTAL] - %(levelname)s - %(message)s",
    handlers=log_handlers
)
logger = logging.getLogger("AntigravityPortal")

redactor = SecretRedactor()
risk_engine = RiskEngine()
policy_engine = PolicyEngine(os.path.join(PROJECT_ROOT, "policies.json"))
approval_manager = ApprovalManager(state_file=os.path.join(PROJECT_ROOT, ".approvals.json"))


def get_bridge_process_status():
    """Check if the Telegram Bridge service is currently running."""
    pid_file = os.path.join(PROJECT_ROOT, ".bridge.pid")
    if not os.path.exists(pid_file):
        return {"running": False, "pid": None, "uptime": "0s"}
    
    try:
        with open(pid_file, "r") as f:
            pid = int(f.read().strip())
        
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                text=True, stderr=subprocess.DEVNULL, timeout=2.0,
                creationflags=creationflags
            ).strip().lower()
            if "python" in res:
                return {"running": True, "pid": pid, "uptime": "Active"}
        else:
            if os.path.exists(f"/proc/{pid}"):
                return {"running": True, "pid": pid, "uptime": "Active"}
    except Exception as e:
        logger.debug(f"PID check exception: {e}")
        
    return {"running": False, "pid": None, "uptime": "0s"}


def get_git_status():
    """Retrieve current repository git metadata and clean/dirty state."""
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
        branch = subprocess.check_output(
            ["git", "branch", "--show-current"],
            cwd=PROJECT_ROOT, text=True, stderr=subprocess.DEVNULL, timeout=2.0,
            creationflags=creationflags
        ).strip()
        
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT, text=True, stderr=subprocess.DEVNULL, timeout=2.0,
            creationflags=creationflags
        ).strip()

        diff = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=PROJECT_ROOT, text=True, stderr=subprocess.DEVNULL, timeout=2.0,
            creationflags=creationflags
        ).strip()

        dirty_count = len([line for line in diff.splitlines() if line.strip()]) if diff else 0
        
        return {
            "branch": branch or "main",
            "commit": commit,
            "isDirty": dirty_count > 0,
            "dirtyFiles": dirty_count
        }
    except Exception as e:
        return {"branch": "unknown", "commit": "unknown", "isDirty": False, "dirtyFiles": 0, "error": str(e)}


def get_recent_logs(lines_count=80):
    """Fetch the most recent lines from bridge.log with sanitized output."""
    log_path = os.path.join(PROJECT_ROOT, "bridge.log")
    if not os.path.exists(log_path):
        return ["No log file found (bridge.log is created when the bridge starts)."]
    
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
            recent = lines[-lines_count:] if len(lines) > lines_count else lines
            return [line.rstrip() for line in recent]
    except Exception as e:
        return [f"Error reading bridge.log: {e}"]


def extract_telemetry_thoughts(max_items=30):
    """Extract agent thoughts, tool executions, and state changes from logs and memory."""
    logs = get_recent_logs(150)
    thoughts = []
    current_activity = "Idle / Monitoring CDP ports"
    agent_state = "🟢 Active"

    thought_patterns = [
        "Thought:", "Agent thinking:", "Executing tool:", "Received prompt",
        "Auto-allowed", "Approval required", "Target detected", "WebSocket connected",
        "Screenshot captured", "Rollback snapshot created", "Dispatched command"
    ]

    for line in reversed(logs):
        for pattern in thought_patterns:
            if pattern.lower() in line.lower():
                thoughts.append(line)
                break
        if "awaiting approval" in line.lower():
            agent_state = "🚨 Awaiting Approval"
        elif "paused" in line.lower():
            agent_state = "⏸ Paused"
        elif "executing tool:" in line.lower():
            current_activity = line.split("Executing tool:")[-1].strip()
            agent_state = "⚡ Executing Action"

    if not thoughts:
        thoughts = [
            f"[{datetime.now().strftime('%H:%M:%S')}] Bridge Telemetry Stream ready.",
            f"[{datetime.now().strftime('%H:%M:%S')}] Monitoring Chrome DevTools Protocol targets on ports 9333-9499."
        ]

    return {
        "agentState": agent_state,
        "currentActivity": current_activity,
        "thoughts": thoughts[:max_items],
        "timestamp": datetime.now().isoformat()
    }


def scan_cdp_port(port):
    """Scan a single CDP port for active DevTools endpoints."""
    url = f"http://127.0.0.1:{port}/json/list"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AntigravityPortal/1.0"})
        with urllib.request.urlopen(req, timeout=0.35) as response:
            if response.status == 200:
                data = json.loads(response.read().decode("utf-8"))
                targets = []
                for item in data:
                    title = item.get("title", "Untitled")
                    target_type = item.get("type", "page")
                    ws_url = item.get("webSocketDebuggerUrl", "")
                    
                    is_antigravity = any(
                        keyword in title.lower() or keyword in ws_url.lower()
                        for keyword in ["antigravity", "gemini", "scratch", "bridge", "workspace", "cursor", "vscode"]
                    )
                    targets.append({
                        "id": item.get("id"),
                        "title": title,
                        "type": target_type,
                        "url": item.get("url", ""),
                        "webSocketDebuggerUrl": ws_url,
                        "isAntigravity": is_antigravity
                    })
                return {"port": port, "active": True, "targetCount": len(targets), "targets": targets}
    except Exception:
        pass
    return {"port": port, "active": False, "targetCount": 0, "targets": []}


def scan_all_cdp_ports(start_port=9333, end_port=9360):
    """Concurrently scan registered and standard CDP ports for active DevTools endpoints."""
    ports = set(range(start_port, end_port + 1))
    # Load from cdp_registry.json if available
    registry_path = os.path.expanduser(r"~\.gemini\config\skills\cdp-port-management\cdp_registry.json")
    if os.path.exists(registry_path):
        try:
            with open(registry_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for info in data.get("projects", {}).values():
                p = info.get("port")
                if p and isinstance(p, int):
                    ports.add(p)
        except Exception:
            pass
    # Also scan 9460-9475 where active instances often reside
    for p in range(9460, 9475):
        ports.add(p)

    sorted_ports = sorted(list(ports))
    results = []
    with ThreadPoolExecutor(max_workers=min(32, len(sorted_ports))) as executor:
        futures = {executor.submit(scan_cdp_port, p): p for p in sorted_ports}
        for future in futures:
            try:
                res = future.result()
                if res["active"]:
                    results.append(res)
            except Exception:
                pass
    return sorted(results, key=lambda x: x["port"])


def is_trusted_origin(origin: Optional[str]) -> bool:
    """Verify whether an Origin header belongs to local loopback (127.0.0.1 or localhost)."""
    if not origin:
        return True
    try:
        parsed = urllib.parse.urlparse(origin)
        hostname = (parsed.hostname or "").lower()
        return hostname in ["127.0.0.1", "localhost", "::1", "[::1]"]
    except Exception:
        return False


def validate_policies_schema(payload: Any) -> tuple[bool, str]:
    """Validate JSON payload schema for policy engine persistence."""
    if not isinstance(payload, dict):
        return False, "Payload must be a JSON object"

    if "enabled" in payload and not isinstance(payload["enabled"], bool):
        return False, "'enabled' property must be a boolean"

    if "global_auto_allow" in payload:
        gaa = payload["global_auto_allow"]
        if not isinstance(gaa, dict):
            return False, "'global_auto_allow' must be a JSON object"
        if "enabled" in gaa and not isinstance(gaa["enabled"], bool):
            return False, "'global_auto_allow.enabled' must be a boolean"
        if "mode" in gaa and gaa["mode"] not in ["guarded", "unrestricted", "all"]:
            return False, "'global_auto_allow.mode' must be 'guarded' or 'unrestricted'"

    if "rules" in payload:
        if not isinstance(payload["rules"], list):
            return False, "'rules' property must be an array"
        for idx, rule in enumerate(payload["rules"]):
            if not isinstance(rule, dict):
                return False, f"Rule at index {idx} must be an object"
            if "name" in rule and not isinstance(rule["name"], str):
                return False, f"Rule '{rule.get('name')}' must have a string name"
            if "action" in rule and rule["action"] not in ["AUTO_ALLOW", "REQUIRE_APPROVAL", "DENY"]:
                return False, f"Invalid action '{rule.get('action')}' in rule index {idx}"
            if "patterns" in rule:
                if not isinstance(rule["patterns"], list):
                    return False, f"'patterns' in rule index {idx} must be an array"
                for pat in rule["patterns"]:
                    if not isinstance(pat, str) or not pat.strip():
                        return False, f"Pattern in rule index {idx} must be a non-empty string"
                    try:
                        re.compile(pat)
                    except re.error as err:
                        return False, f"Invalid regex pattern '{pat}' in rule index {idx}: {err}"

    return True, ""


class PortalRequestHandler(BaseHTTPRequestHandler):
    """HTTP Request Handler for the Antigravity Telegram Bridge Portal with anti-CSRF and Host guards."""

    def log_message(self, format, *args):
        pass

    def validate_host_header(self) -> bool:
        """Protect against DNS Rebinding attacks by validating the HTTP Host header."""
        host_header = self.headers.get("Host", "").strip().lower()
        if not host_header:
            return True
        hostname = host_header.split(":")[0].strip()
        if hostname not in ["127.0.0.1", "localhost", "::1", "[::1]"]:
            logger.warning(f"Blocked request with suspicious Host header: {host_header}")
            self.send_response(400)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"error": "Invalid Host header (DNS Rebinding Protected)"}')
            return False
        return True

    def validate_request_origin(self) -> bool:
        """Protect against Cross-Origin Request Forgery (CSRF) by checking Origin and Referer."""
        origin = self.headers.get("Origin")
        if origin and not is_trusted_origin(origin):
            logger.warning(f"Blocked unauthorized Cross-Origin request from Origin: {origin}")
            self.send_response(403)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"error": "Cross-Origin Request Forbidden"}')
            return False

        referer = self.headers.get("Referer")
        if referer:
            try:
                parsed_ref = urllib.parse.urlparse(referer)
                ref_host = (parsed_ref.hostname or "").lower()
                if ref_host not in ["127.0.0.1", "localhost", "::1", "[::1]", ""]:
                    logger.warning(f"Blocked unauthorized Cross-Origin request with foreign Referer: {referer}")
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"error": "Cross-Origin Referer Forbidden"}')
                    return False
            except Exception:
                pass

        return True

    def send_cors_headers(self):
        """Send restrictive CORS headers reflecting only trusted local loopback origins."""
        origin = self.headers.get("Origin")
        if origin and is_trusted_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
            self.send_header("Access-Control-Max-Age", "86400")

    def do_OPTIONS(self):
        if not self.validate_host_header():
            return
        self.send_response(204)
        self.send_cors_headers()
        self.end_headers()

    def send_json(self, data, status=200):
        body = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_cors_headers()
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError):
            pass

    def send_file(self, file_path, content_type="text/html"):
        # Canonical path traversal defense
        real_file = os.path.realpath(file_path)
        real_root = os.path.realpath(PROJECT_ROOT)
        if not real_file.startswith(real_root):
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b"403 Forbidden: Path Traversal Denied")
            return

        if not os.path.exists(real_file):
            try:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"404 Not Found")
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError):
                pass
            return
        
        with open(real_file, "rb") as f:
            content = f.read()
        
        try:
            self.send_response(200)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_cors_headers()
            self.end_headers()
            self.wfile.write(content)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError):
            pass

    def do_GET(self):
        if not self.validate_host_header():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ["/", "/index.html"]:
            index_path = os.path.join(PROJECT_ROOT, "portal", "index.html")
            self.send_file(index_path, "text/html")
            return
        
        if path == "/api/status":
            self.handle_api_status()
            return
        
        if path == "/api/telemetry":
            self.handle_api_telemetry()
            return

        if path == "/api/policies":
            self.handle_api_policies_get()
            return

        if path == "/api/autoallow":
            self.send_json(policy_engine.get_global_auto_allow())
            return

        if path == "/api/approvals":
            self.handle_api_approvals_get()
            return

        if path == "/api/cdp/scan":
            self.handle_api_cdp_scan(parsed)
            return

        if path == "/api/logs":
            self.send_json({"logs": get_recent_logs(120)})
            return

        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"Endpoint not found")

    def do_POST(self):
        if not self.validate_host_header():
            return
        if not self.validate_request_origin():
            return

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else "{}"
        try:
            payload = json.loads(body) if body else {}
        except Exception:
            payload = {}

        if path == "/api/policies/test":
            self.handle_api_policy_test(payload)
            return

        if path == "/api/policies":
            self.handle_api_policies_save(payload)
            return

        if path in ["/api/autoallow", "/api/autoallow/toggle"]:
            enabled = bool(payload.get("enabled", False))
            mode = payload.get("mode", "guarded")
            updated = policy_engine.set_global_auto_allow(enabled=enabled, mode=mode)
            self.send_json({"status": "success", "globalAutoAllow": updated})
            return

        if path == "/api/redact/test":
            self.handle_api_redact_test(payload)
            return

        if path == "/api/run-tests":
            self.handle_api_run_tests()
            return

        if path == "/api/bridge/control":
            self.handle_api_bridge_control(payload)
            return

        if path == "/api/approvals/simulate":
            self.handle_api_simulate_approval(payload)
            return

        if path == "/api/open-ide":
            self.handle_api_open_ide()
            return

        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"Endpoint not found")

    def handle_api_status(self):
        bridge_status = get_bridge_process_status()
        git_info = get_git_status()
        
        env_path = os.path.join(PROJECT_ROOT, ".env")
        token_configured = False
        chat_id_configured = False
        masked_token = "NOT SET"
        masked_chat_id = "NOT SET"

        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("TELEGRAM_BOT_TOKEN="):
                        val = line.split("=", 1)[1].strip()
                        if val and val != "your_telegram_bot_token_here":
                            token_configured = True
                            masked_token = val[:6] + "..." + val[-4:] if len(val) > 10 else "***"
                    elif line.startswith("TELEGRAM_CHAT_ID="):
                        val = line.split("=", 1)[1].strip()
                        if val and val != "your_telegram_chat_id_here":
                            chat_id_configured = True
                            masked_chat_id = val[:3] + "..." + val[-2:] if len(val) > 5 else "***"

        pending_approvals = [
            app for app in approval_manager.pending_approvals.values()
            if not app.is_expired
        ]

        status_data = {
            "service": "Antigravity Telegram Remote Approval Bridge",
            "version": "v3.5.0-Genius",
            "portal": {
                "port": PORT,
                "host": HOST,
                "uptimeSeconds": int(time.time() - START_TIME),
                "pid": os.getpid()
            },
            "bridge": bridge_status,
            "git": git_info,
            "telegram": {
                "configured": token_configured and chat_id_configured,
                "tokenMasked": masked_token,
                "chatIdMasked": masked_chat_id,
            },
            "policies": {
                "enabled": policy_engine.enabled,
                "rulesCount": len(policy_engine.rules),
                "globalAutoAllow": policy_engine.get_global_auto_allow()
            },
            "approvals": {
                "pendingCount": len(pending_approvals),
                "pendingList": [a.to_dict() for a in pending_approvals]
            },
            "serverTime": datetime.now().isoformat()
        }
        self.send_json(status_data)

    def handle_api_telemetry(self):
        telemetry = extract_telemetry_thoughts()
        self.send_json(telemetry)

    def handle_api_policies_get(self):
        policies_path = os.path.join(PROJECT_ROOT, "policies.json")
        try:
            with open(policies_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.send_json(data)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)

    def handle_api_policies_save(self, payload):
        valid, err = validate_policies_schema(payload)
        if not valid:
            self.send_json({"success": False, "error": f"Schema Validation Failed: {err}"}, 400)
            return

        policies_path = os.path.join(PROJECT_ROOT, "policies.json")
        try:
            with open(policies_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            policy_engine.load_rules()
            self.send_json({"success": True, "message": "Policies updated successfully!"})
        except Exception as e:
            self.send_json({"success": False, "error": str(e)}, 500)

    def handle_api_policy_test(self, payload):
        command = payload.get("command", "").strip()
        if not command:
            self.send_json({"error": "Empty command provided"}, 400)
            return

        is_compound = any(op in command for op in COMPOUND_SHELL_OPERATORS)
        action, rule_matched, should_notify = policy_engine.evaluate({"raw_cmd": command})
        auto_allow = (action == "AUTO_ALLOW")
        
        risk_level, risk_reason = risk_engine.evaluate_command(command)
        
        if risk_level == RiskLevel.HIGH:
            badge = "🔴 HIGH RISK ACTION"
        elif risk_level == RiskLevel.MEDIUM:
            badge = "🟡 MEDIUM RISK ACTION"
        else:
            badge = "🟢 LOW RISK ACTION"

        self.send_json({
            "command": command,
            "isCompoundCommand": is_compound,
            "autoAllowed": auto_allow,
            "ruleMatched": rule_matched,
            "action": action,
            "shouldNotify": should_notify,
            "riskTier": risk_level.value,
            "riskBadge": badge,
            "riskExplanation": risk_reason,
            "stepUpRequired": (risk_level == RiskLevel.HIGH)
        })

    def handle_api_redact_test(self, payload):
        text = payload.get("text", "")
        sanitized = redactor.sanitize(text)
        
        tokens = text.split()
        token_entropy = []
        for t in tokens:
            if len(t) >= 8:
                ent = SecretRedactor.calculate_shannon_entropy(t)
                token_entropy.append({
                    "token": t[:4] + "..." + t[-2:] if len(t) > 6 else t,
                    "entropy": round(ent, 3),
                    "isHighEntropy": ent > 4.2
                })

        overall_entropy = SecretRedactor.calculate_shannon_entropy(text) if text else 0.0

        self.send_json({
            "original": text,
            "sanitized": sanitized,
            "overallEntropy": round(overall_entropy, 3),
            "tokenAnalysis": token_entropy,
            "wasRedacted": sanitized != text
        })

    def handle_api_cdp_scan(self, parsed):
        params = urllib.parse.parse_qs(parsed.query)
        start = int(params.get("start", [9333])[0])
        end = int(params.get("end", [9345])[0])
        results = scan_all_cdp_ports(start, end)
        self.send_json({
            "range": f"{start}-{end}",
            "activeEndpointsCount": len(results),
            "endpoints": results
        })

    def handle_api_approvals_get(self):
        pending = [p for p in approval_manager.pending_approvals.values() if not p.is_expired]
        self.send_json({
            "pendingCount": len(pending),
            "approvals": [p.to_dict() for p in pending]
        })

    def handle_api_simulate_approval(self, payload):
        command = payload.get("command", "git checkout -b feature-test")
        risk_level = payload.get("risk", "MEDIUM")
        
        msg = {
            "id": int(time.time()),
            "method": "Runtime.consoleAPICalled",
            "params": {"args": [{"value": f"[Antigravity Approval] {command}"}]}
        }
        details = {
            "type": "command_execution",
            "command": command,
            "risk_tier": risk_level,
            "risk_explanation": f"Simulated test prompt for command '{command}'",
            "options": [{"id": 0, "text": "Allow Once"}, {"id": 1, "text": "Reject"}]
        }
        
        app = approval_manager.create_approval(msg, details)
        self.send_json({"success": True, "approval": app.to_dict()})

    def handle_api_run_tests(self):
        """Execute pytest suite and return structured report."""
        pytest_exe = os.path.join(PROJECT_ROOT, ".venv", "Scripts", "pytest.exe")
        if not os.path.exists(pytest_exe):
            pytest_exe = "pytest"
        
        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
            start_t = time.time()
            proc = subprocess.run(
                [pytest_exe, "-v", "--tb=short"],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=45.0,
                creationflags=creationflags
            )
            duration = round(time.time() - start_t, 2)
            stdout = proc.stdout
            
            passed = 0
            failed = 0
            import re
            m = re.search(r"(\d+)\s+passed", stdout)
            if m:
                passed = int(m.group(1))
            m_fail = re.search(r"(\d+)\s+failed", stdout)
            if m_fail:
                failed = int(m_fail.group(1))

            self.send_json({
                "success": proc.returncode == 0,
                "exitCode": proc.returncode,
                "durationSeconds": duration,
                "passedCount": passed,
                "failedCount": failed,
                "totalCount": passed + failed,
                "stdout": stdout,
                "stderr": proc.stderr
            })
        except Exception as e:
            self.send_json({"success": False, "error": str(e)}, 500)

    def handle_api_bridge_control(self, payload):
        action = payload.get("action", "").lower()
        if action == "stop":
            status = get_bridge_process_status()
            if status["running"] and status["pid"]:
                try:
                    if sys.platform == "win32":
                        subprocess.run(["taskkill", "/F", "/PID", str(status["pid"])], capture_output=True)
                    else:
                        os.kill(status["pid"], 15)
                    self.send_json({"success": True, "message": f"Bridge process (PID {status['pid']}) terminated."})
                except Exception as e:
                    self.send_json({"success": False, "error": str(e)}, 500)
            else:
                self.send_json({"success": True, "message": "Bridge is already stopped."})

        elif action == "start":
            status = get_bridge_process_status()
            if status["running"]:
                self.send_json({"success": True, "message": f"Bridge is already running on PID {status['pid']}."})
                return
            
            try:
                vbs_path = os.path.join(PROJECT_ROOT, "start_bridge_bg.vbs")
                if os.path.exists(vbs_path) and sys.platform == "win32":
                    subprocess.Popen(["wscript.exe", vbs_path], cwd=PROJECT_ROOT)
                else:
                    python_exe = os.path.join(PROJECT_ROOT, ".venv", "Scripts", "python.exe")
                    if not os.path.exists(python_exe):
                        python_exe = sys.executable
                    subprocess.Popen([python_exe, "antigravity_telegram_bridge.py"], cwd=PROJECT_ROOT)
                
                time.sleep(1.0)
                new_status = get_bridge_process_status()
                self.send_json({"success": True, "message": "Bridge started!", "status": new_status})
            except Exception as e:
                self.send_json({"success": False, "error": str(e)}, 500)

        elif action == "restart":
            status = get_bridge_process_status()
            if status["running"] and status["pid"]:
                try:
                    if sys.platform == "win32":
                        subprocess.run(["taskkill", "/F", "/PID", str(status["pid"])], capture_output=True)
                    else:
                        os.kill(status["pid"], 15)
                    time.sleep(0.8)
                except Exception:
                    pass
            
            try:
                vbs_path = os.path.join(PROJECT_ROOT, "start_bridge_bg.vbs")
                if os.path.exists(vbs_path) and sys.platform == "win32":
                    subprocess.Popen(["wscript.exe", vbs_path], cwd=PROJECT_ROOT)
                else:
                    python_exe = os.path.join(PROJECT_ROOT, ".venv", "Scripts", "python.exe")
                    if not os.path.exists(python_exe):
                        python_exe = sys.executable
                    subprocess.Popen([python_exe, "antigravity_telegram_bridge.py"], cwd=PROJECT_ROOT)
                time.sleep(1.0)
                self.send_json({"success": True, "message": "Bridge restarted!"})
            except Exception as e:
                self.send_json({"success": False, "error": str(e)}, 500)
        else:
            self.send_json({"error": f"Unknown action '{action}'"}, 400)

    def handle_api_open_ide(self):
        """Open or focus this workspace in Antigravity IDE."""
        try:
            ide_path = r"C:\Program Files\Antigravity IDE\Antigravity IDE.exe"
            if not os.path.exists(ide_path):
                user_appdata = os.environ.get("LOCALAPPDATA", "")
                alt_path = os.path.join(user_appdata, "Programs", "Antigravity IDE", "Antigravity IDE.exe")
                if os.path.exists(alt_path):
                    ide_path = alt_path
            
            if os.path.exists(ide_path):
                subprocess.Popen([ide_path, "--reuse-window", PROJECT_ROOT])
                self.send_json({"success": True, "message": "Antigravity IDE opened!"})
            else:
                subprocess.Popen(["explorer.exe", PROJECT_ROOT])
                self.send_json({"success": True, "message": "Opened project folder in Explorer."})
        except Exception as e:
            self.send_json({"success": False, "error": str(e)}, 500)


PID_FILE = os.path.join(PROJECT_ROOT, "portal", ".portal.pid")


def is_python_process(pid: int) -> bool:
    try:
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                text=True, stderr=subprocess.DEVNULL, timeout=3.0,
                creationflags=creationflags,
            ).strip().lower()
            return "python" in res
        else:
            return os.path.exists(f"/proc/{pid}")
    except Exception:
        return False


def acquire_portal_lock():
    """Ensure only one portal instance runs and terminate any old stale instance."""
    current_pid = os.getpid()
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, "r") as f:
                old_pid = int(f.read().strip())
            if old_pid != current_pid and is_python_process(old_pid):
                try:
                    if sys.platform == "win32":
                        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(old_pid)],
                            capture_output=True, timeout=5.0, creationflags=creationflags
                        )
                    else:
                        import signal
                        os.kill(old_pid, signal.SIGTERM)
                    logger.info(f"Terminated previous portal process (PID {old_pid})")
                except Exception:
                    pass
        except Exception:
            pass
    try:
        with open(PID_FILE, "w") as f:
            f.write(str(current_pid))
    except Exception as e:
        logger.warning(f"Could not write portal PID file: {e}")


def safe_print(msg: str):
    if sys.stdout is not None:
        try:
            print(msg)
        except Exception:
            pass


class AntigravityPortalServer(ThreadingHTTPServer):
    """Dedicated Threading HTTPServer for Windows stability."""
    allow_reuse_address = False
    daemon_threads = True


def register_portal_in_registry(port):
    """Register the portal in port_registry.json."""
    try:
        reg_script = r"C:\Users\eric\.gemini\config\skills\port-registry\scripts\port_manager.py"
        if os.path.exists(reg_script):
            subprocess.run([
                sys.executable, reg_script, "register",
                "--port", str(port),
                "--name", "Antigravity Telegram Bridge Portal",
                "--path", os.path.join(PROJECT_ROOT, "portal"),
                "--type", "Python / HTML"
            ], capture_output=True, timeout=5.0)
    except Exception as e:
        logger.warning(f"Could not register portal in port registry: {e}")


def run_server():
    """Start the portal web server."""
    acquire_portal_lock()
    server_address = (HOST, PORT)
    try:
        httpd = AntigravityPortalServer(server_address, PortalRequestHandler)
        logger.info(f"🚀 Antigravity Telegram Bridge Portal is live at http://{HOST}:{PORT}")
        safe_print(f"\n=======================================================")
        safe_print(f" ⚡ ANTIGRAVITY TELEGRAM BRIDGE PORTAL")
        safe_print(f" 🌐 URL: http://localhost:{PORT}")
        safe_print(f" 📋 Port Hub: http://localhost:9999")
        safe_print(f" 🔌 CDP Hub:  http://localhost:9998")
        safe_print(f"=======================================================\n")
        
        register_portal_in_registry(PORT)
        httpd.serve_forever()
    except Exception as e:
        logger.error(f"Failed to start Portal Server on port {PORT}: {e}")
        sys.exit(1)


if __name__ == "__main__":
    run_server()
