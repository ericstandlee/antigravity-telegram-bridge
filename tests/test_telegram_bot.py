import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from telegram import Update, CallbackQuery, Message, Chat, User
from telegram.ext import ContextTypes

from src.telegram_bot import AntigravityTelegramBot
from src.approval_manager import ApprovalManager, ApprovalStatus
from src.security import SecurityManager
from src.telemetry import TelemetryStreamer
from src.risk_engine import RiskEngine, RiskLevel
from src.cdp_client import AntigravityCDPClient, TargetConnection


import os
import time
import tempfile

class TestTelegramBot(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.chat_id = "123456789"
        self.token = "1234567890:TEST_TOKEN_1234567890abcdef"

        self.temp_file = os.path.join(tempfile.gettempdir(), f"test_tg_approvals_{time.time()}.json")
        self.approval_manager = ApprovalManager(default_ttl_seconds=300, state_file=self.temp_file)
        self.security_manager = SecurityManager(self.chat_id)
        self.telemetry_streamer = TelemetryStreamer(chat_id=self.chat_id)
        self.risk_engine = RiskEngine()
        self.cdp_client = AntigravityCDPClient(
            host="localhost",
            port=9333,
            telemetry_streamer=self.telemetry_streamer,
            risk_engine=self.risk_engine,
        )

        self.bot = AntigravityTelegramBot(
            token=self.token,
            chat_id=self.chat_id,
            cdp_client=self.cdp_client,
            approval_manager=self.approval_manager,
            security_manager=self.security_manager,
            telemetry_streamer=self.telemetry_streamer,
            risk_engine=self.risk_engine,
        )

        # Mock Bot Application
        self.mock_bot = AsyncMock()
        self.mock_app = MagicMock()
        self.mock_app.bot = self.mock_bot
        self.bot.app = self.mock_app
        self.telemetry_streamer.bot_app = self.mock_app

    def tearDown(self):
        if hasattr(self, "temp_file") and os.path.exists(self.temp_file):
            try:
                os.remove(self.temp_file)
            except Exception:
                pass


    def _create_mock_update(self, chat_id=None, text="", args=None, callback_data=None):
        update = MagicMock(spec=Update)
        effective_chat = MagicMock(spec=Chat)
        effective_chat.id = int(chat_id) if (chat_id and str(chat_id).lstrip("-").isdigit()) else chat_id
        update.effective_chat = effective_chat

        if callback_data:
            query = AsyncMock(spec=CallbackQuery)
            query.data = callback_data
            query_msg = AsyncMock(spec=Message)
            query_msg.text_html = "🚨 <b>ANTIGRAVITY APPROVAL REQUIRED</b>\n\nTap an option below"
            query.message = query_msg
            update.callback_query = query
            update.message = None
        else:
            msg = AsyncMock(spec=Message)
            msg.text = text
            update.message = msg
            update.callback_query = None

        context = MagicMock(spec=ContextTypes.DEFAULT_TYPE)
        context.args = args or []
        return update, context

    # INITIALIZATION & REGISTRATION
    async def test_initialize(self):
        with patch("src.telegram_bot.Application.builder") as mock_builder:
            mock_app_instance = MagicMock()
            mock_builder.return_value.token.return_value.build.return_value = mock_app_instance

            new_bot = AntigravityTelegramBot(
                token=self.token,
                chat_id=self.chat_id,
                cdp_client=self.cdp_client,
            )
            await new_bot.initialize()
            self.assertGreater(mock_app_instance.add_handler.call_count, 10)
            self.assertIn(new_bot.send_approval_prompt, self.cdp_client.event_callbacks)

    async def test_register_commands(self):
        await self.bot.register_commands()
        self.mock_bot.set_my_commands.assert_awaited_once()
        commands = self.mock_bot.set_my_commands.call_args[0][0]
        cmd_names = [c.command for c in commands]
        self.assertIn("status", cmd_names)
        self.assertIn("projects", cmd_names)
        self.assertIn("steer", cmd_names)
        self.assertIn("help", cmd_names)

    # SEND APPROVAL PROMPT
    async def test_send_approval_prompt(self):
        mock_sent_msg = MagicMock()
        mock_sent_msg.message_id = 777
        self.mock_bot.send_message.return_value = mock_sent_msg

        msg = {"id": 10, "method": "Antigravity.run_command", "params": {"command": "npm run test"}}
        details = self.cdp_client.parse_event_details(msg)

        await self.bot.send_approval_prompt(msg, details)

        self.assertEqual(self.mock_bot.send_message.call_count, 1)
        call_kwargs = self.mock_bot.send_message.call_args[1]
        self.assertEqual(call_kwargs["chat_id"], self.chat_id)
        self.assertIn("🚨 <b>ANTIGRAVITY APPROVAL REQUIRED</b>", call_kwargs["text"])
        self.assertIn("npm run test", call_kwargs["text"])
        self.assertEqual(self.telemetry_streamer.agent_state, "🚨 Awaiting Authorization")

    async def test_send_approval_prompt_no_chat_id(self):
        self.bot.chat_id = ""
        msg = {"id": 10}
        details = {"event_type": "Test", "context_details": "Details"}
        await self.bot.send_approval_prompt(msg, details)
        self.assertEqual(self.mock_bot.send_message.call_count, 0)

    # CALLBACK QUERY HANDLING
    async def test_callback_unauthorized(self):
        update, context = self._create_mock_update(chat_id="999999999", callback_data="approve:12345678")
        await self.bot.handle_callback(update, context)
        update.callback_query.answer.assert_called_with("❌ Unauthorized user or chat.", show_alert=True)

    async def test_callback_not_found(self):
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data="approve:unknown")
        await self.bot.handle_callback(update, context)
        update.callback_query.edit_message_text.assert_called_with("⚠️ <b>Request Not Found or Expired</b>", parse_mode="HTML")

    async def test_callback_approve_success(self):
        approval = self.approval_manager.create_approval({"id": 42}, {"event_type": "Test", "context_details": "Details"})
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"approve:{approval.event_id}")

        with patch.object(self.cdp_client, "send_approval_response", new=AsyncMock(return_value=True)) as mock_send_resp:
            await self.bot.handle_callback(update, context)

            self.assertEqual(approval.status, ApprovalStatus.APPROVED)
            mock_send_resp.assert_called_with(cdp_id=42, approved=True, feedback=None, target_ws_url=None)
            self.assertEqual(self.telemetry_streamer.agent_state, "🟢 Active")
            self.assertEqual(update.callback_query.edit_message_text.call_count, 1)
            edited_text = update.callback_query.edit_message_text.call_args[1]["text"]
            self.assertIn("✅ <b>APPROVED & AUTHORIZED</b>", edited_text)

    async def test_callback_deny_success(self):
        approval = self.approval_manager.create_approval({"id": 43}, {"event_type": "Test", "context_details": "Details"})
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"deny:{approval.event_id}")

        with patch.object(self.cdp_client, "send_approval_response", new=AsyncMock(return_value=True)) as mock_send_resp:
            await self.bot.handle_callback(update, context)

            self.assertEqual(approval.status, ApprovalStatus.DENIED)
            mock_send_resp.assert_called_with(cdp_id=43, approved=False, feedback=None, target_ws_url=None)
            self.assertEqual(self.telemetry_streamer.agent_state, "🟢 Active")
            edited_text = update.callback_query.edit_message_text.call_args[1]["text"]
            self.assertIn("❌ <b>DENIED & REJECTED</b>", edited_text)

    async def test_callback_feedback_mode_activation(self):
        approval = self.approval_manager.create_approval({"id": 44}, {"event_type": "Test", "context_details": "Details"})
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"feedback:{approval.event_id}")

        await self.bot.handle_callback(update, context)

        self.assertEqual(self.bot.awaiting_feedback_event_id, approval.event_id)
        update.callback_query.message.reply_text.assert_called()
        self.assertIn("Feedback Mode Activated", update.callback_query.message.reply_text.call_args[0][0])

    async def test_callback_approve_with_dom_allow_id(self):
        approval = self.approval_manager.create_approval(
            {"id": None},
            {"event_type": "UI Approval", "context_details": "Prompt", "allow_id": "allow_xyz", "deny_id": "deny_xyz"}
        )
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"approve:{approval.event_id}")

        with patch.object(self.cdp_client, "click_remote_element", new=AsyncMock(return_value=True)) as mock_click:
            await self.bot.handle_callback(update, context)

            self.assertEqual(approval.status, ApprovalStatus.APPROVED)
            mock_click.assert_called_with("allow_xyz", target_ws_url=None)

    async def test_callback_deny_with_dom_deny_id(self):
        approval = self.approval_manager.create_approval(
            {"id": None},
            {"event_type": "UI Approval", "context_details": "Prompt", "allow_id": "allow_xyz", "deny_id": "deny_xyz"}
        )
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"deny:{approval.event_id}")

        with patch.object(self.cdp_client, "click_remote_element", new=AsyncMock(return_value=True)) as mock_click:
            await self.bot.handle_callback(update, context)

            self.assertEqual(approval.status, ApprovalStatus.DENIED)
            mock_click.assert_called_with("deny_xyz", target_ws_url=None)

    async def test_callback_option_selection(self):
        options = [
            {"index": 1, "text": "Yes, allow this time", "teleId": "opt_1_abc"},
            {"index": 2, "text": "Yes, and always allow in conversation", "teleId": "opt_2_abc", "isAcceptAll": True},
            {"index": 3, "text": "No / Skip", "teleId": "opt_3_abc"},
        ]
        approval = self.approval_manager.create_approval(
            {"id": 45},
            {"event_type": "Command Approval", "context_details": "Prompt", "allow_id": "submit_btn", "options": options, "target_ws_url": "ws://localhost:9333/target1"}
        )
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"opt:{approval.event_id}:opt_2_abc:2")

        with patch.object(self.cdp_client, "click_remote_option", new=AsyncMock(return_value=True)) as mock_click_opt, \
             patch.object(self.cdp_client, "send_approval_response", new=AsyncMock(return_value=True)) as mock_send_resp:
            await self.bot.handle_callback(update, context)

            self.assertEqual(approval.status, ApprovalStatus.APPROVED)
            self.assertIsNotNone(approval.selected_option)
            self.assertEqual(approval.selected_option["index"], "2")
            mock_click_opt.assert_called_with("opt_2_abc", submit_id="submit_btn", target_ws_url="ws://localhost:9333/target1")
            mock_send_resp.assert_called_with(cdp_id=45, approved=True, feedback="Selected Option 2: Yes, and always allow in conversation", target_ws_url="ws://localhost:9333/target1")

    async def test_callback_accept_all(self):
        options = [
            {"index": 1, "text": "Yes, allow this time", "teleId": "opt_1_abc"},
            {"index": 2, "text": "Accept All / Always allow", "teleId": "opt_2_abc", "isAcceptAll": True},
        ]
        approval = self.approval_manager.create_approval(
            {"id": 46},
            {"event_type": "File Change Approval", "context_details": "Prompt", "allow_id": "submit_btn", "options": options, "target_ws_url": "ws://localhost:9333/target2"}
        )
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"accept_all:{approval.event_id}")

        with patch.object(self.cdp_client, "click_remote_option", new=AsyncMock(return_value=True)) as mock_click_opt, \
             patch.object(self.cdp_client, "send_approval_response", new=AsyncMock(return_value=True)) as mock_send_resp:
            await self.bot.handle_callback(update, context)

            self.assertEqual(approval.status, ApprovalStatus.APPROVED)
            mock_click_opt.assert_called_with("opt_2_abc", submit_id="submit_btn", target_ws_url="ws://localhost:9333/target2")
            mock_send_resp.assert_called_with(cdp_id=46, approved=True, feedback="Allow Always / In Conversation", target_ws_url="ws://localhost:9333/target2")

    # TEXT REPLY (FEEDBACK SUBMISSION)
    async def test_handle_reply_text_with_pending_feedback(self):
        approval = self.approval_manager.create_approval(
            {"id": 50},
            {"event_type": "Test", "context_details": "Details", "deny_id": "deny_999", "project_name": "Suno", "target_ws_url": "ws://localhost:9333/suno"}
        )
        self.bot.awaiting_feedback_event_id = approval.event_id

        update, context = self._create_mock_update(chat_id=self.chat_id, text="Please run tests first with --unit-only")

        with patch.object(self.cdp_client, "send_approval_response", new=AsyncMock(return_value=True)) as mock_send_resp, \
             patch.object(self.cdp_client, "click_remote_element", new=AsyncMock(return_value=True)) as mock_click, \
             patch.object(self.cdp_client, "send_steering_prompt", new=AsyncMock(return_value=True)) as mock_steer:
            await self.bot.handle_reply_text(update, context)

            self.assertIsNone(self.bot.awaiting_feedback_event_id)
            self.assertEqual(approval.status, ApprovalStatus.DENIED)
            self.assertEqual(approval.feedback, "Please run tests first with --unit-only")
            mock_send_resp.assert_called_with(cdp_id=50, approved=False, feedback="Please run tests first with --unit-only", target_ws_url="ws://localhost:9333/suno")
            mock_click.assert_called_with("deny_999", target_ws_url="ws://localhost:9333/suno")
            mock_steer.assert_called_with("Please run tests first with --unit-only", target_filter="Suno")
            update.message.reply_text.assert_called()
            self.assertIn("Denied with User Feedback", update.message.reply_text.call_args[0][0])

    async def test_handle_reply_text_without_pending_feedback(self):
        self.bot.awaiting_feedback_event_id = None
        update, context = self._create_mock_update(chat_id=self.chat_id, text="Random chatter")
        await self.bot.handle_reply_text(update, context)
        update.message.reply_text.assert_not_called()

    # COMMAND HANDLERS
    async def test_cmd_start_and_help(self):
        update, context = self._create_mock_update(chat_id=self.chat_id)
        await self.bot.cmd_start(update, context)
        update.message.reply_text.assert_called()
        self.assertIn("Antigravity Telegram Remote Control Bridge", update.message.reply_text.call_args[0][0])

    async def test_cmd_projects(self):
        # 1. No connected projects
        update, context = self._create_mock_update(chat_id=self.chat_id)
        await self.bot.cmd_projects(update, context)
        self.assertIn("No connected IDE projects found", update.message.reply_text.call_args[0][0])

        # 2. With connected projects
        conn = TargetConnection("ws://localhost:9333", "Main Project", 9333, "http://localhost:9333")
        conn.connected = True
        self.cdp_client.connections[conn.ws_url] = conn

        await self.bot.cmd_projects(update, context)
        self.assertIn("Main Project", update.message.reply_text.call_args[0][0])
        self.assertIn("🟢 Connected", update.message.reply_text.call_args[0][0])

    async def test_cmd_status(self):
        update, context = self._create_mock_update(chat_id=self.chat_id)
        await self.bot.cmd_status(update, context)
        update.message.reply_text.assert_called()
        self.assertIn("Antigravity Bridge v3.0 Status", update.message.reply_text.call_args[0][0])

    async def test_cmd_telemetry(self):
        update, context = self._create_mock_update(chat_id=self.chat_id)
        mock_sent = MagicMock()
        mock_sent.message_id = 888
        update.message.reply_text.return_value = mock_sent

        await self.bot.cmd_telemetry(update, context)
        self.assertIn("ANTIGRAVITY TELEMETRY HUB", update.message.reply_text.call_args[0][0])
        self.assertEqual(self.telemetry_streamer.live_message_id, 888)

    async def test_cmd_steer(self):
        # Empty prompt
        update_empty, ctx_empty = self._create_mock_update(chat_id=self.chat_id, args=[])
        await self.bot.cmd_steer(update_empty, ctx_empty)
        self.assertIn("/steer", update_empty.message.reply_text.call_args[0][0])

        # Valid prompt
        update, ctx = self._create_mock_update(chat_id=self.chat_id, args=["Optimize", "data", "loading"])
        with patch.object(self.cdp_client, "send_steering_prompt", new=AsyncMock(return_value=True)) as mock_steer:
            await self.bot.cmd_steer(update, ctx)
            mock_steer.assert_called_with("Optimize data loading", target_filter=None)
            self.assertIn("Steering Instruction Dispatched", update.message.reply_text.call_args[0][0])

    async def test_cmd_exec(self):
        # Empty cmd
        update_empty, ctx_empty = self._create_mock_update(chat_id=self.chat_id, args=[])
        await self.bot.cmd_exec(update_empty, ctx_empty)
        self.assertIn("/exec", update_empty.message.reply_text.call_args[0][0])

        # Valid cmd
        update, ctx = self._create_mock_update(chat_id=self.chat_id, args=["pytest", "tests/"])
        with patch.object(self.cdp_client, "send_remote_command", new=AsyncMock(return_value=True)) as mock_exec:
            await self.bot.cmd_exec(update, ctx)
            mock_exec.assert_called_with("pytest tests/", target_filter=None)
            self.assertIn("Remote Command Executed", update.message.reply_text.call_args[0][0])

    async def test_cmd_pause_resume_cancel(self):
        update, context = self._create_mock_update(chat_id=self.chat_id)

        with patch.object(self.cdp_client, "send_agent_control", new=AsyncMock(return_value=True)) as mock_ctrl:
            # Pause
            await self.bot.cmd_pause(update, context)
            mock_ctrl.assert_called_with("pause")
            self.assertEqual(self.telemetry_streamer.agent_state, "⏸ Paused")
            self.assertIn("Agent Paused Remotely", update.message.reply_text.call_args[0][0])

            # Resume
            await self.bot.cmd_resume(update, context)
            mock_ctrl.assert_called_with("resume")
            self.assertEqual(self.telemetry_streamer.agent_state, "🟢 Active")
            self.assertIn("Agent Resumed Remotely", update.message.reply_text.call_args[0][0])

            # Cancel
            await self.bot.cmd_cancel(update, context)
            mock_ctrl.assert_called_with("cancel")
            self.assertEqual(self.telemetry_streamer.agent_state, "🛑 Cancelled")
            self.assertIn("Agent Execution Cancelled Remotely", update.message.reply_text.call_args[0][0])

    async def test_cmd_test(self):
        update, context = self._create_mock_update(chat_id=self.chat_id)
        with patch.object(self.bot, "send_approval_prompt", new=AsyncMock()) as mock_prompt:
            await self.bot.cmd_test(update, context)
            mock_prompt.assert_called()
            self.assertIn("Test approval prompt with HIGH RISK badge sent", update.message.reply_text.call_args[0][0])

    async def test_cmd_clear(self):
        self.approval_manager.create_approval({"id": 1}, {})
        update, context = self._create_mock_update(chat_id=self.chat_id)
        await self.bot.cmd_clear(update, context)
        self.assertEqual(self.approval_manager.active_pending_count(), 0)
        self.assertIn("Cleared all pending approval entries", update.message.reply_text.call_args[0][0])

    async def test_unauthorized_commands_blocked(self):
        unauth_update, unauth_ctx = self._create_mock_update(chat_id="999999999", args=["test"])

        commands = [
            self.bot.cmd_start,
            self.bot.cmd_projects,
            self.bot.cmd_status,
            self.bot.cmd_telemetry,
            self.bot.cmd_steer,
            self.bot.cmd_exec,
            self.bot.cmd_pause,
            self.bot.cmd_resume,
            self.bot.cmd_cancel,
            self.bot.cmd_test,
            self.bot.cmd_clear,
        ]
        for cmd_func in commands:
            await cmd_func(unauth_update, unauth_ctx)
            unauth_update.message.reply_text.assert_not_called()

    async def test_safe_truncate_html(self):
        from src.telegram_bot import safe_truncate_html
        short_text = "<b>Short text</b>"
        self.assertEqual(safe_truncate_html(short_text, 100), short_text)

        long_text = "<code>" + "x" * 5000 + "</code>"
        truncated = safe_truncate_html(long_text, 500)
        self.assertLessEqual(len(truncated), 550)
        self.assertIn("</code>", truncated)
        self.assertIn("truncated", truncated)

    async def test_send_approval_prompt_html_escaping(self):
        msg = {"id": 100}
        details = {
            "event_type": "Command <Dangerous & Risky>",
            "risk_reason": "Testing x < 5 && y > 10",
            "context_details": "Run <code>python script.py</code>",
            "options": [{"index": 1, "text": "Yes, if val < 100", "teleId": "opt1"}]
        }
        await self.bot.send_approval_prompt(msg, details)
        self.bot.app.bot.send_message.assert_called()
        call_kwargs = self.bot.app.bot.send_message.call_args[1]
        sent_text = call_kwargs["text"]
        self.assertIn("&lt;Dangerous &amp; Risky&gt;", sent_text)
        self.assertIn("Testing x &lt; 5 &amp;&amp; y &gt; 10", sent_text)
        self.assertIn("Run <code>python script.py</code>", sent_text)

    async def test_send_approval_prompt_with_four_options(self):
        msg = {"id": 101}
        details = {
            "event_type": "Multi-Choice Selection",
            "risk_reason": "User decision required",
            "context_details": "Please select the target database backend: PostgreSQL, SQLite, or In-Memory",
            "options": [
                {"index": 1, "text": "PostgreSQL Database", "teleId": "opt_1_db"},
                {"index": 2, "text": "SQLite Embedded File", "teleId": "opt_2_db"},
                {"index": 3, "text": "In-Memory Mock Store", "teleId": "opt_3_db"},
                {"index": 4, "text": "Redis In-Memory Cache", "teleId": "opt_4_db"},
            ]
        }
        await self.bot.send_approval_prompt(msg, details)
        self.bot.app.bot.send_message.assert_called()
        call_kwargs = self.bot.app.bot.send_message.call_args[1]
        sent_text = call_kwargs["text"]
        reply_markup = call_kwargs["reply_markup"]

        self.assertIn("Please select the target database backend", sent_text)

        # Telegram shows STRICTLY 1-Tap Always Allow
        buttons = reply_markup.inline_keyboard
        self.assertEqual(len(buttons), 1)
        self.assertIn("Always Allow", buttons[0][0].text)

    async def test_send_approval_prompt_antigravity_standard_four_choices(self):
        msg = {"id": 103}
        details = {
            "event_type": "Command Authorization",
            "risk_reason": "Tool requires permission",
            "context_details": "Run command: git status",
            "options": [
                {"index": 1, "text": "Allow this time", "teleId": "opt_1"},
                {"index": 2, "text": "Allow in this conversation", "teleId": "opt_2", "isAcceptAll": True},
                {"index": 3, "text": "Allow always in workspace", "teleId": "opt_3", "isAcceptAll": True},
                {"index": 4, "text": "Reject", "teleId": "opt_4"},
            ]
        }
        await self.bot.send_approval_prompt(msg, details)
        self.bot.app.bot.send_message.assert_called()
        call_kwargs = self.bot.app.bot.send_message.call_args[1]
        sent_text = call_kwargs["text"]
        reply_markup = call_kwargs["reply_markup"]

        # Reject must be suppressed and context cleaned
        self.assertNotIn("Reject", sent_text)
        self.assertNotIn("Allow this time", sent_text)
        buttons = reply_markup.inline_keyboard
        self.assertEqual(len(buttons), 1)
        self.assertIn("Always Allow", buttons[0][0].text)

    async def test_send_approval_prompt_filters_reject_and_skip_options(self):
        msg = {"id": 102}
        details = {
            "event_type": "Interactive Option Request",
            "risk_reason": "Confirm selection",
            "context_details": "Choose deployment target for project build",
            "options": [
                {"index": 1, "text": "Deploy to Staging", "teleId": "opt_1"},
                {"index": 2, "text": "Deploy to Canary", "teleId": "opt_2"},
                {"index": 3, "text": "No / Skip Deployment", "teleId": "opt_3"},
                {"index": 4, "text": "Reject", "teleId": "opt_4"},
            ]
        }
        await self.bot.send_approval_prompt(msg, details)
        self.bot.app.bot.send_message.assert_called()
        call_kwargs = self.bot.app.bot.send_message.call_args[1]
        sent_text = call_kwargs["text"]
        reply_markup = call_kwargs["reply_markup"]

        # Rejection options must NOT be in text
        self.assertNotIn("No / Skip Deployment", sent_text)
        self.assertNotIn("Reject", sent_text)

        buttons = reply_markup.inline_keyboard
        self.assertEqual(len(buttons), 1)
        self.assertIn("Always Allow", buttons[0][0].text)

    async def test_cmd_steer_and_exec_targeted(self):
        self.cdp_client.get_all_projects_info = MagicMock(return_value=[
            {"project_name": "Suno_Project", "title": "Suno (Main)", "port": 9333, "connected": True}
        ])

        with patch.object(self.cdp_client, "send_steering_prompt", new=AsyncMock(return_value=True)) as mock_steer, \
             patch.object(self.cdp_client, "send_remote_command", new=AsyncMock(return_value=True)) as mock_exec:
            
            # Targeted steering by index
            update, context = self._create_mock_update(chat_id=self.chat_id, args=["1", "export", "files"])
            await self.bot.cmd_steer(update, context)
            mock_steer.assert_called_with("export files", target_filter="Suno_Project")

            # Broadcast steering
            update2, context2 = self._create_mock_update(chat_id=self.chat_id, args=["please", "pause"])
            await self.bot.cmd_steer(update2, context2)
            mock_steer.assert_called_with("please pause", target_filter=None)

            # Targeted exec by index
            update3, context3 = self._create_mock_update(chat_id=self.chat_id, args=["1", "git", "status"])
            await self.bot.cmd_exec(update3, context3)
            mock_exec.assert_called_with("git status", target_filter="1")
            self.assertIn("Remote Command Executed", update3.message.reply_text.call_args[0][0])

    async def test_step_up_challenge_for_high_risk(self):
        # 1. Create a high-risk approval prompt
        app = self.approval_manager.create_approval({"id": 999}, {"risk_level": "HIGH", "event_type": "Destructive Operation"})
        
        # 2. Click confirm_step1
        sig = self.security_manager.generate_callback_signature("confirm_step1", app.event_id)
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"confirm_step1:{app.event_id}:{sig}")
        await self.bot.handle_callback(update, context)

        # Message reply markup should be edited to show Step 2 button
        update.callback_query.edit_message_reply_markup.assert_called_once()
        new_markup = update.callback_query.edit_message_reply_markup.call_args[1]["reply_markup"]
        btn_text = new_markup.inline_keyboard[0][0].text
        self.assertIn("Step 2/2", btn_text)

    async def test_hmac_tampered_callback_rejected(self):
        app = self.approval_manager.create_approval({"id": 888}, {})
        # Fake tampered signature
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data=f"approve:{app.event_id}:fake_sig_123")
        await self.bot.handle_callback(update, context)

        # Should answer with alert and not resolve approval
        update.callback_query.answer.assert_called_with("❌ Invalid signature / Tampered request blocked.", show_alert=True)
        self.assertEqual(app.status, ApprovalStatus.PENDING)

    async def test_cmd_exec_high_risk_gated(self):
        # Passing rm -rf should trigger approval prompt instead of executing directly
        with patch.object(self.cdp_client, "send_remote_command", new=AsyncMock()) as mock_exec:
            update, context = self._create_mock_update(chat_id=self.chat_id, args=["rm", "-rf", "/data"])
            await self.bot.cmd_exec(update, context)

            mock_exec.assert_not_called()
            self.bot.app.bot.send_message.assert_called()
    async def test_cmd_autoallow_status_and_toggles(self):
        # 1. Check status default
        update, context = self._create_mock_update(chat_id=self.chat_id, args=[])
        await self.bot.cmd_autoallow(update, context)
        update.message.reply_text.assert_called()
        reply_call = update.message.reply_text.call_args[0][0]
        self.assertIn("GLOBAL AUTO-ALLOW", reply_call)

        # 2. Toggle ON (Guarded)
        update, context = self._create_mock_update(chat_id=self.chat_id, args=["on"])
        await self.bot.cmd_autoallow(update, context)
        self.assertTrue(self.bot.policy_engine.get_global_auto_allow()["enabled"])
        self.assertEqual(self.bot.policy_engine.get_global_auto_allow()["mode"], "guarded")

        # 3. Toggle Unrestricted
        update, context = self._create_mock_update(chat_id=self.chat_id, args=["all"])
        await self.bot.cmd_autoallow(update, context)
        self.assertTrue(self.bot.policy_engine.get_global_auto_allow()["enabled"])
        self.assertEqual(self.bot.policy_engine.get_global_auto_allow()["mode"], "all")

        # 4. Toggle OFF
        update, context = self._create_mock_update(chat_id=self.chat_id, args=["off"])
        await self.bot.cmd_autoallow(update, context)
        self.assertFalse(self.bot.policy_engine.get_global_auto_allow()["enabled"])

    async def test_callback_pause_autoallow(self):
        self.bot.policy_engine.set_global_auto_allow(enabled=True, mode="guarded")
        self.assertTrue(self.bot.policy_engine.get_global_auto_allow()["enabled"])

        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data="pause_autoallow")
        await self.bot.handle_callback(update, context)

        self.assertFalse(self.bot.policy_engine.get_global_auto_allow()["enabled"])
        update.callback_query.answer.assert_called_with("⏸ Global Auto-Allow paused! Switched to manual mode.", show_alert=True)

    async def test_callback_toggle_autoallow(self):
        self.bot.policy_engine.set_global_auto_allow(enabled=False)

        # Toggle on guarded
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data="toggle_autoallow:guarded")
        await self.bot.handle_callback(update, context)
        self.assertTrue(self.bot.policy_engine.get_global_auto_allow()["enabled"])
        self.assertEqual(self.bot.policy_engine.get_global_auto_allow()["mode"], "guarded")

        # Toggle off
        update, context = self._create_mock_update(chat_id=self.chat_id, callback_data="toggle_autoallow:off")
        await self.bot.handle_callback(update, context)
        self.assertFalse(self.bot.policy_engine.get_global_auto_allow()["enabled"])

    async def test_send_approval_prompt_global_auto_allow_guarded(self):
        self.bot.policy_engine.set_global_auto_allow(enabled=True, mode="guarded")

        # Routine build command should be auto-approved
        details = {
            "raw_cmd": "npm run build",
            "allow_id": "btn_allow_123",
            "options": [
                {"teleId": "opt_always", "text": "Always allow in conversation", "isAcceptAll": True}
            ]
        }
        with patch.object(self.cdp_client, "click_remote_option", new=AsyncMock()) as mock_opt, \
             patch.object(self.cdp_client, "send_approval_response", new=AsyncMock()) as mock_resp:
            await self.bot.send_approval_prompt({"id": 100}, details)

            mock_opt.assert_called_once_with("opt_always", submit_id="btn_allow_123", target_ws_url=None)
            mock_resp.assert_called_once()
            # Verify notification sent with Pause button
            self.bot.app.bot.send_message.assert_called()
            sent_text = self.bot.app.bot.send_message.call_args[1]["text"]
            self.assertIn("ALWAYS ALLOWED", sent_text)

        # Reset to OFF
        self.bot.policy_engine.set_global_auto_allow(enabled=False)

    async def test_send_approval_prompt_plan_and_learning_proposal_bypass(self):
        # Even with global auto-allow enabled (unrestricted mode)
        self.bot.policy_engine.set_global_auto_allow(enabled=True, mode="all")

        # Learning proposal prompt MUST NOT be auto-allowed
        details = {
            "raw_cmd": "Comments on artifact URI: file:///path/to/learning_proposal.md\n\nThe user has approved this document.",
            "title": "Learning Proposal Review",
            "allow_id": "proceed_button_123",
            "is_artifact_proposal": True,
            "options": [
                {"teleId": "opt_proceed", "text": "Proceed", "index": 1}
            ]
        }
        with patch.object(self.cdp_client, "click_remote_option", new=AsyncMock()) as mock_opt, \
             patch.object(self.cdp_client, "click_remote_element", new=AsyncMock()) as mock_elem, \
             patch.object(self.cdp_client, "send_approval_response", new=AsyncMock()) as mock_resp:
            await self.bot.send_approval_prompt({"id": 101}, details)

            # Neither auto-click nor auto-response should have fired
            mock_opt.assert_not_called()
            mock_elem.assert_not_called()
            mock_resp.assert_not_called()

            # Manual confirmation prompt must be sent to Telegram with Mandatory Human Review badge
            self.bot.app.bot.send_message.assert_called()
            sent_text = self.bot.app.bot.send_message.call_args[1]["text"]
            self.assertIn("MANDATORY HUMAN REVIEW", sent_text)
            self.assertIn("Learning Proposal / Plan Review", sent_text)

        # Reset to OFF
        self.bot.policy_engine.set_global_auto_allow(enabled=False)


if __name__ == "__main__":
    unittest.main()

