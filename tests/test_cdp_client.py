import os
import json
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from src.cdp_client import AntigravityCDPClient, TargetConnection
from src.security import SecretRedactor
from src.risk_engine import RiskEngine, RiskLevel
from src.telemetry import TelemetryStreamer


class TestCDPClient(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.redactor = SecretRedactor()
        self.risk_engine = RiskEngine()
        self.telemetry_streamer = TelemetryStreamer(chat_id="123456")
        self.client = AntigravityCDPClient(
            host="localhost",
            port=9333,
            redactor=self.redactor,
            risk_engine=self.risk_engine,
            telemetry_streamer=self.telemetry_streamer,
        )

    # APPROVAL PROMPT DETECTION
    def test_is_approval_prompt_event_methods(self):
        approval_methods = [
            "Antigravity.requestPermission",
            "Antigravity.approvalPrompt",
            "Antigravity.authorizationRequired",
            "Antigravity.run_command",
            "Antigravity.write_file",
            "Antigravity.replace_file",
        ]
        for method in approval_methods:
            msg = {"method": method}
            self.assertTrue(self.client.is_approval_prompt_event(msg), f"Failed for {method}")

        non_approval_methods = [
            "Page.loadEventFired",
            "DOM.documentUpdated",
            "Network.requestWillBeSent",
        ]
        for method in non_approval_methods:
            msg = {"method": method}
            self.assertFalse(self.client.is_approval_prompt_event(msg), f"False positive for {method}")

    def test_is_approval_prompt_event_console(self):
        msg_required = {
            "method": "Runtime.consoleAPICalled",
            "params": {"args": [{"value": "APPROVAL_REQUIRED for run_command"}]}
        }
        self.assertTrue(self.client.is_approval_prompt_event(msg_required))

        msg_pending = {
            "method": "Runtime.consoleAPICalled",
            "params": {"args": [{"value": "PENDING_APPROVAL: write_file"}]}
        }
        self.assertTrue(self.client.is_approval_prompt_event(msg_pending))

        msg_normal = {
            "method": "Runtime.consoleAPICalled",
            "params": {"args": [{"value": "Regular info log message"}]}
        }
        self.assertFalse(self.client.is_approval_prompt_event(msg_normal))

    def test_is_approval_prompt_event_result(self):
        msg_req = {"id": 1, "result": {"requiresApproval": True}}
        self.assertTrue(self.client.is_approval_prompt_event(msg_req))

        msg_pend = {"id": 2, "result": {"pendingApproval": True}}
        self.assertTrue(self.client.is_approval_prompt_event(msg_pend))

        msg_none = {"id": 3, "result": {"value": 123}}
        self.assertFalse(self.client.is_approval_prompt_event(msg_none))

    # EVENT DETAILS PARSING & SECRET REDACTION
    def test_parse_event_details_terminal_command(self):
        msg = {
            "method": "Antigravity.run_command",
            "params": {
                "command": "rm -rf /data --token=sk-1234567890abcdef1234567890",
                "cwd": "C:/Projects/App"
            }
        }
        conn = TargetConnection("ws://localhost:9333", "Main Workspace", 9333, "http://localhost:9333")
        details = self.client.parse_event_details(msg, conn)

        self.assertIn("💻 Terminal Command Execution", details["event_type"])
        self.assertEqual(details["risk_level"], RiskLevel.HIGH.value)
        self.assertIn("🔴 <b>HIGH RISK ACTION</b>", details["risk_badge"])
        self.assertNotIn("sk-1234567890abcdef1234567890", details["context_details"])
        self.assertIn("[REDACTED_API_KEY:", details["context_details"])
        self.assertEqual(details["instance_title"], "Main Workspace")
        self.assertEqual(details["instance_port"], 9333)

    def test_parse_event_details_commandline_param(self):
        msg = {
            "method": "Antigravity.run_command",
            "params": {
                "CommandLine": "pip install fastapi",
                "Cwd": "C:/Backend"
            }
        }
        details = self.client.parse_event_details(msg)
        self.assertIn("💻 Terminal Command Execution", details["event_type"])
        self.assertEqual(details["risk_level"], RiskLevel.MEDIUM.value)
        self.assertIn("pip install fastapi", details["context_details"])

    def test_parse_event_details_file_modification(self):
        msg = {
            "method": "Antigravity.replace_file_content",
            "params": {
                "TargetFile": "C:/App/config.json",
                "action": "Modify database credentials"
            }
        }
        details = self.client.parse_event_details(msg)
        self.assertIn("📝 File Modification Request", details["event_type"])
        self.assertIn("C:/App/config.json", details["context_details"])

    def test_parse_event_details_generic_tool(self):
        msg = {
            "method": "Antigravity.custom_tool",
            "params": {"query": "SELECT * FROM items"}
        }
        details = self.client.parse_event_details(msg)
        self.assertIn("⚙️ Tool Call (Antigravity.custom_tool)", details["event_type"])

    def test_parse_event_details_ask_question_four_options(self):
        msg = {
            "method": "Antigravity.ask_question",
            "params": {
                "questions": [
                    {
                        "question": "Which architecture pattern should we use?",
                        "options": [
                            "Microservices with Event Bus",
                            "Modular Monolith",
                            "Serverless Functions",
                            "Skip / Ask later"
                        ]
                    }
                ]
            }
        }
        details = self.client.parse_event_details(msg)
        self.assertIn("options", details)
        options = details["options"]
        self.assertEqual(len(options), 4)
        self.assertEqual(options[0]["text"], "Microservices with Event Bus")
        self.assertEqual(options[1]["text"], "Modular Monolith")
        self.assertEqual(options[2]["text"], "Serverless Functions")
        self.assertEqual(options[3]["text"], "Skip / Ask later")
        self.assertEqual(options[0]["index"], 1)
        self.assertEqual(options[3]["index"], 4)

    # REMOTE DISPATCH METHODS
    async def test_send_approval_response(self):
        mock_ws = AsyncMock()
        conn = TargetConnection("ws://localhost:9333", "Workspace", 9333, "http://localhost:9333")
        conn.ws = mock_ws
        conn.connected = True
        self.client.connections[conn.ws_url] = conn

        # Test Approved
        dispatched = await self.client.send_approval_response(cdp_id=42, approved=True, feedback=None)
        self.assertTrue(dispatched)
        self.assertEqual(mock_ws.send.call_count, 1)
        sent_payload = json.loads(mock_ws.send.call_args[0][0])
        self.assertEqual(sent_payload["id"], 42)
        self.assertTrue(sent_payload["result"]["approved"])
        self.assertEqual(sent_payload["result"]["action"], "allow")

        # Test Denied with Feedback
        dispatched_denied = await self.client.send_approval_response(cdp_id=42, approved=False, feedback="Do not run this")
        self.assertTrue(dispatched_denied)
        sent_denied_payload = json.loads(mock_ws.send.call_args[0][0])
        self.assertFalse(sent_denied_payload["result"]["approved"])
        self.assertEqual(sent_denied_payload["result"]["action"], "deny")
        self.assertEqual(sent_denied_payload["result"]["user_feedback"], "Do not run this")

    async def test_send_steering_prompt(self):
        mock_ws = AsyncMock()
        conn = TargetConnection("ws://localhost:9333", "Workspace", 9333, "http://localhost:9333")
        conn.ws = mock_ws
        conn.connected = True
        self.client.connections[conn.ws_url] = conn

        success = await self.client.send_steering_prompt("Focus on optimizing SQL query with key sk-1234567890abcdef1234567890")
        self.assertTrue(success)
        self.assertEqual(mock_ws.send.call_count, 1)
        sent_payload = json.loads(mock_ws.send.call_args[0][0])
        self.assertEqual(sent_payload["method"], "Runtime.evaluate")
        self.assertIn("window.antigravityAgent.injectInstruction", sent_payload["params"]["expression"])
        self.assertNotIn("sk-1234567890abcdef1234567890", sent_payload["params"]["expression"])

    async def test_send_remote_command(self):
        mock_ws = AsyncMock()
        conn = TargetConnection("ws://localhost:9333", "Workspace", 9333, "http://localhost:9333")
        conn.ws = mock_ws
        conn.connected = True
        self.client.connections[conn.ws_url] = conn

        success = await self.client.send_remote_command("git status")
        self.assertTrue(success)
        sent_payload = json.loads(mock_ws.send.call_args[0][0])
        self.assertEqual(sent_payload["method"], "Runtime.evaluate")
        self.assertIn("window.antigravityAgent.executeCommand", sent_payload["params"]["expression"])
        self.assertIn("git status", sent_payload["params"]["expression"])

    async def test_send_agent_control(self):
        mock_ws = AsyncMock()
        conn = TargetConnection("ws://localhost:9333", "Workspace", 9333, "http://localhost:9333")
        conn.ws = mock_ws
        conn.connected = True
        self.client.connections[conn.ws_url] = conn

        for action in ["pause", "resume", "cancel"]:
            success = await self.client.send_agent_control(action)
            self.assertTrue(success)
            sent_payload = json.loads(mock_ws.send.call_args[0][0])
            self.assertIn(f'window.antigravityAgent.setExecutionState("{action}")', sent_payload["params"]["expression"])

    async def test_click_remote_element(self):
        mock_ws = AsyncMock()
        conn = TargetConnection("ws://localhost:9333", "Workspace", 9333, "http://localhost:9333")
        conn.ws = mock_ws
        conn.connected = True
        self.client.connections[conn.ws_url] = conn

        success = await self.client.click_remote_element("allow_123456")
        self.assertTrue(success)
        sent_payload = json.loads(mock_ws.send.call_args[0][0])
        self.assertIn('"allow_123456"', sent_payload["params"]["expression"])

    # RAW MESSAGE PROCESSING & TELEMETRY STREAMING
    async def test_process_raw_message_telemetry_and_callback(self):
        received_approvals = []
        async def approval_cb(msg, details):
            received_approvals.append(details)

        self.client.register_approval_handler(approval_cb)

        conn = TargetConnection("ws://localhost:9333", "TestIDE", 9333, "http://localhost:9333")

        # 1. Approval prompt / tool execution message
        approval_msg = {
            "method": "Antigravity.run_command",
            "params": {"command": "npm test", "cwd": "/app"}
        }
        await self.client._process_raw_message(json.dumps(approval_msg), conn)
        # 2. Console API agent thought stream
        thought_msg = {
            "method": "Runtime.consoleAPICalled",
            "params": {"args": [{"value": "[Thought] Analyzing copyright export schemas"}]}
        }
        await self.client._process_raw_message(json.dumps(thought_msg), conn)
        self.assertIn("[TestIDE] [Thought] Analyzing copyright export schemas", self.telemetry_streamer.thought_history)

        # 3. DOM prompt poller evaluation result
        dom_eval_msg = {
            "id": 999,
            "result": {
                "result": {
                    "type": "object",
                    "value": {
                        "found": True,
                        "allowId": "allow_abc123",
                        "denyId": "deny_abc123",
                        "contextText": "Proceed with database migration?",
                        "title": "Database Schema Manager"
                    }
                }
            }
        }
        await self.client._process_raw_message(json.dumps(dom_eval_msg), conn)
        self.assertEqual(len(received_approvals), 2)
        self.assertEqual(received_approvals[1]["allow_id"], "allow_abc123")
        self.assertEqual(received_approvals[1]["deny_id"], "deny_abc123")
        self.assertIn("🛡️ UI Action Approval", received_approvals[1]["event_type"])
        self.assertIn("allow_abc123", conn.notified_dom_ids)

        # 4. Duplicate DOM prompt should be ignored
        await self.client._process_raw_message(json.dumps(dom_eval_msg), conn)
        self.assertEqual(len(received_approvals), 2)

        # 5. Invalid JSON message
        await self.client._process_raw_message("INVALID_NOT_JSON", conn)

    # PROJECT INFO & CONNECTION PROPERTIES
    def test_get_all_projects_info_and_properties(self):
        self.assertFalse(self.client.connected)
        self.assertEqual(self.client.active_target_title, "")
        self.assertEqual(self.client.get_all_projects_info(), [])

        conn1 = TargetConnection("ws://localhost:9333", "App Alpha", 9333, "http://localhost:9333")
        conn1.connected = True
        conn2 = TargetConnection("ws://localhost:9334", "App Beta", 9334, "http://localhost:9334")
        conn2.connected = False

        self.client.connections[conn1.ws_url] = conn1
        self.client.connections[conn2.ws_url] = conn2

        self.assertTrue(self.client.connected)
        self.assertEqual(self.client.active_target_title, "App Alpha (Port 9333)")

        projects = self.client.get_all_projects_info()
        self.assertEqual(len(projects), 2)
        self.assertEqual(projects[0]["title"], "App Alpha")
        self.assertTrue(projects[0]["connected"])
        self.assertEqual(projects[1]["title"], "App Beta")
        self.assertFalse(projects[1]["connected"])

    def test_parse_and_clean_title(self):
        from src.cdp_client import parse_and_clean_title

        # Standard window title with view
        p, v, d = parse_and_clean_title("Suno_Copyright_Export - Antigravity IDE - Implementation Plan", 9333)
        self.assertEqual(p, "Suno_Copyright_Export")
        self.assertEqual(v, "Implementation Plan")
        self.assertEqual(d, "Suno_Copyright_Export (Implementation Plan)")

        # Window title without view
        p, v, d = parse_and_clean_title("antigravity-telegram-bridge - Antigravity IDE", 9333)
        self.assertEqual(p, "antigravity-telegram-bridge")
        self.assertEqual(v, "")
        self.assertEqual(d, "antigravity-telegram-bridge")

        # Empty or raw URL title
        p, v, d = parse_and_clean_title("", 9333)
        self.assertIn("Antigravity Workspace", p)

        # Plain simple title
        p, v, d = parse_and_clean_title("Custom Workspace", 9333)
        self.assertEqual(p, "Custom Workspace")

    def test_is_antigravity_target(self):
        # 1. Antigravity workbench page
        antigravity_page = {
            "type": "page",
            "title": "Suno_Copyright_Export - Antigravity IDE",
            "url": "vscode-file://vscode-app/workbench.html"
        }
        self.assertTrue(self.client.is_antigravity_target(antigravity_page, 9333))

        # 2. Worker / blob (non-page)
        worker_target = {
            "type": "worker",
            "title": "TextMateWorker",
            "url": "blob:vscode-file://vscode-app/1234"
        }
        self.assertFalse(self.client.is_antigravity_target(worker_target, 9333))

        # 3. Regular Chrome browser tab on random port
        chrome_page = {
            "type": "page",
            "title": "Suno | AI Music",
            "url": "https://suno.com/create"
        }
        self.assertFalse(self.client.is_antigravity_target(chrome_page, 9222))

        # 4. Chrome Extension
        ext_page = {
            "type": "page",
            "title": "Acrobat Extension",
            "url": "chrome-extension://efaidnbmnnnibpcajpcglclefindmkaj/page.html"
        }
        self.assertFalse(self.client.is_antigravity_target(ext_page, 9222))

    def test_is_meaningful_agent_thought_filters_noise(self):
        from src.cdp_client import is_meaningful_agent_thought

        # Must reject internal error / stack traces / extension host / generic VS Code logs
        noisy_samples = [
            "%c[Extension Host] %cNo active document for supercomplete feedback",
            "%c  ERR",
            "[Extension Host] Error acknowledging Cascade edit:",
            "ConnectError: [unknown] no unacknowledged steps for file file:///c:/Users/developer/...",
            " at d (file:///c:/Users/developer/AppData/Local/Programs/Antigravity%20IDE/resources/app/extensions/antigravity/dist/extension.js:2:1774448)",
            " at process.processTicksAndRejections (node:internal/process/task_queues:105:5)",
            "[DEBUG bootstrap-window] cssModules:",
            "[DEBUG bootstrap-window] baseUrl:",
            "vs/workbench/workbench.desktop.main",
            "Failed to polyfill process.env.NODE_ENV:",
            "Via 'product.json#extensionEnabledApiProposals' extension 'ms-vscode.vscode-selfhost-test-provider' wants API proposal 'attributableCoverage'",
            "color: #333; font-size: 12px",
            "",
            "   ",
            "{}",
            "const x = () => {}",
            "Just some random log from console without agent prefix"
        ]
        for sample in noisy_samples:
            self.assertFalse(is_meaningful_agent_thought(sample), f"Should have rejected: {sample}")

        # Must accept valid agent thoughts with explicit prefix
        valid_samples = [
            "[Agent] Analyzing codebase schema integrity for export modules",
            "[Thought] Evaluating the best refactoring strategy",
            "[Plan] Step 1: Fix ranking calculation in fix_christmas_rank.py",
            "[Action] Executing unit test suite",
            "🧠 Reflecting on error and planning recovery step",
            "🎯 Targeting copyright export bug in ranking module",
            "agent thought: inspecting table schema"
        ]
        for sample in valid_samples:
            self.assertTrue(is_meaningful_agent_thought(sample), f"Should have accepted: {sample}")

    async def test_execute_shell_command(self):
        # Test echo command execution in current workspace
        success, output, p_name, cwd, port = await self.client.execute_shell_command("echo hello_antigravity")
        self.assertTrue(success)
        self.assertIn("hello_antigravity", output)
        self.assertTrue(os.path.isdir(cwd))

    async def test_execute_shell_command_empty(self):
        success, output, p_name, cwd, port = await self.client.execute_shell_command("")
        self.assertFalse(success)
        self.assertIn("Empty command", output)

    def test_resolve_workspace_path_fallbacks(self):
        # Resolving path with port registry or directory lookup
        path = self.client.resolve_workspace_path("antigravity-telegram-bridge", 8060)
        if path:
            self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()

