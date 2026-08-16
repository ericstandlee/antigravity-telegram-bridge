"""
Live Telemetry & Thought Streaming Engine for Antigravity Telegram Bridge v3.0
================================================================================
Streams agent thoughts, activity logs, and status state into an auto-updating
Telegram message buffer with rate-limit throttling.
"""

import html
import time
import asyncio
import logging
from collections import deque
from datetime import datetime
from typing import Optional, List, Dict, Any

from telegram.ext import Application

logger = logging.getLogger("AntigravityBridge.Telemetry")


class TelemetryStreamer:
    """Manages live updating telemetry status message in Telegram with throttling."""

    def __init__(self, bot_app: Optional[Application] = None, chat_id: Optional[str] = None, max_history: int = 8, min_edit_interval: float = 2.0):
        self.bot_app = bot_app
        self.chat_id = chat_id
        self.max_history = max_history
        self.min_edit_interval = min_edit_interval
        self.thought_history: deque = deque(maxlen=max_history)
        self.current_activity: str = "Idle / Standing by"
        self.agent_state: str = "🟢 Active"
        self.live_message_id: Optional[int] = None
        self.last_edit_time: float = 0.0
        self._lock = asyncio.Lock()

    def add_thought_line(self, line: str):
        """Append a thought or log line to the telemetry buffer."""
        if line and line.strip():
            clean_line = line.strip()
            self.thought_history.append(clean_line)
            logger.debug(f"Telemetry log line added: {clean_line[:50]}")

    def set_activity(self, activity: str):
        """Update current active tool or action description."""
        self.current_activity = activity

    def set_agent_state(self, state: str):
        """Set agent operational state (e.g. 🟢 Active, ⏸ Paused, 🚨 Awaiting Approval)."""
        self.agent_state = state

    def render_telemetry_card(self) -> str:
        """Render formatted HTML telemetry card for Telegram message."""
        timestamp_str = datetime.now().strftime("%H:%M:%S")
        history_lines = list(self.thought_history)

        if history_lines:
            formatted_logs = "\n".join(f"• <i>{html.escape(line[:140])}</i>" for line in history_lines[-5:])
        else:
            formatted_logs = "• <i>Listening for agent operations & thoughts...</i>"

        card = (
            f"⚡ <b>ANTIGRAVITY TELEMETRY HUB</b>\n\n"
            f"<b>State:</b> {self.agent_state}\n"
            f"<b>Current Activity:</b> <code>{html.escape(self.current_activity)}</code>\n"
            f"<b>Updated:</b> <code>{timestamp_str}</code>\n\n"
            f"<b>Thought & Action Stream:</b>\n"
            f"{formatted_logs}\n"
        )
        return card

    async def update_live_message(self, force: bool = False):
        """Dispatch message update or edit existing live message on Telegram with rate limit throttle."""
        if not self.bot_app or not self.chat_id:
            return

        async with self._lock:
            now = time.time()
            if not force and (now - self.last_edit_time) < self.min_edit_interval:
                return

            text = self.render_telemetry_card()

            try:
                if self.live_message_id:
                    await self.bot_app.bot.edit_message_text(
                        chat_id=self.chat_id,
                        message_id=self.live_message_id,
                        text=text,
                        parse_mode="HTML",
                    )
                else:
                    sent = await self.bot_app.bot.send_message(
                        chat_id=self.chat_id,
                        text=text,
                        parse_mode="HTML",
                    )
                    self.live_message_id = sent.message_id
                
                self.last_edit_time = now
            except Exception as e:
                # Ignore message not modified or rate limit errors silently
                if "Message is not modified" not in str(e):
                    logger.debug(f"Telemetry edit exception: {e}")
