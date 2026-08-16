import time
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

from src.telemetry import TelemetryStreamer


class TestTelemetryStreamer(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.streamer = TelemetryStreamer(chat_id="123456", max_history=3, min_edit_interval=1.0)

    def test_add_thought_line(self):
        self.streamer.add_thought_line("Thought 1")
        self.streamer.add_thought_line("Thought 2")
        self.streamer.add_thought_line("Thought 3")
        self.streamer.add_thought_line("Thought 4")  # Should push out Thought 1

        self.assertEqual(len(self.streamer.thought_history), 3)
        self.assertEqual(list(self.streamer.thought_history), ["Thought 2", "Thought 3", "Thought 4"])

    def test_add_thought_line_empty_and_whitespace(self):
        self.streamer.add_thought_line("")
        self.streamer.add_thought_line("   ")
        self.streamer.add_thought_line(None)  # type: ignore
        self.assertEqual(len(self.streamer.thought_history), 0)

    def test_render_telemetry_card_with_and_without_thoughts(self):
        # Empty state
        card_empty = self.streamer.render_telemetry_card()
        self.assertIn("Listening for agent operations & thoughts...", card_empty)
        self.assertIn("Idle / Standing by", card_empty)
        self.assertIn("🟢 Active", card_empty)

        # Populated state
        self.streamer.add_thought_line("Step 1: Reading configuration")
        self.streamer.set_activity("Executing test suite")
        self.streamer.set_agent_state("🚨 Awaiting Approval")

        card_pop = self.streamer.render_telemetry_card()
        self.assertIn("ANTIGRAVITY TELEMETRY HUB", card_pop)
        self.assertIn("Executing test suite", card_pop)
        self.assertIn("Step 1: Reading configuration", card_pop)
        self.assertIn("🚨 Awaiting Approval", card_pop)

    async def test_update_live_message_without_bot_or_chat_id(self):
        streamer = TelemetryStreamer(bot_app=None, chat_id=None)
        # Should cleanly return without exception
        await streamer.update_live_message()

    async def test_update_live_message_send_and_edit(self):
        mock_bot = AsyncMock()
        mock_sent_msg = MagicMock()
        mock_sent_msg.message_id = 999
        mock_bot.send_message.return_value = mock_sent_msg

        mock_app = MagicMock()
        mock_app.bot = mock_bot

        self.streamer.bot_app = mock_app

        # First call: sends new message
        await self.streamer.update_live_message(force=True)
        self.assertEqual(mock_bot.send_message.call_count, 1)
        self.assertEqual(self.streamer.live_message_id, 999)

        # Second call with force=False immediately: should be throttled
        await self.streamer.update_live_message(force=False)
        self.assertEqual(mock_bot.edit_message_text.call_count, 0)

        # Third call with force=True: should edit existing message
        await self.streamer.update_live_message(force=True)
        self.assertEqual(mock_bot.edit_message_text.call_count, 1)
        mock_bot.edit_message_text.assert_called_with(
            chat_id="123456",
            message_id=999,
            text=self.streamer.render_telemetry_card(),
            parse_mode="HTML"
        )

    async def test_update_live_message_handles_exceptions(self):
        mock_bot = AsyncMock()
        mock_bot.send_message.side_effect = Exception("Message is not modified: specified new message content is identical")

        mock_app = MagicMock()
        mock_app.bot = mock_bot
        self.streamer.bot_app = mock_app

        # Should not raise exception
        await self.streamer.update_live_message(force=True)


if __name__ == "__main__":
    unittest.main()
