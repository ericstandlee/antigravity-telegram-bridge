"""
Telegram Bot Interface for Antigravity Remote Approval Bridge v3.0
==================================================================
Provides interactive inline notifications, risk badges, telemetry streaming,
and remote agent steering & command execution controls.
"""

import os
import html
import time
import asyncio
import logging
from datetime import datetime
from typing import Optional, Dict, Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from src.security import SecurityManager
from src.approval_manager import ApprovalManager, ApprovalStatus, PendingApproval
from src.cdp_client import AntigravityCDPClient
from src.telemetry import TelemetryStreamer
from src.risk_engine import RiskEngine

logger = logging.getLogger("AntigravityBridge.TelegramBot")


def safe_truncate_html(text: str, max_length: int = 4000) -> str:
    """Ensure HTML message stays strictly within Telegram's character limit while balancing common tags."""
    if not text or len(text) <= max_length:
        return text

    truncated = text[: max_length - 80]
    for tag in ["code", "b", "i", "pre", "span"]:
        open_count = truncated.count(f"<{tag}>") + truncated.count(f"<{tag} ")
        close_count = truncated.count(f"</{tag}>")
        if open_count > close_count:
            truncated += f"</{tag}>"

    truncated += "\n\n<i>[... Text truncated for Telegram message length ...]</i>"
    return truncated


class AntigravityTelegramBot:
    """Telegram Bot wrapper orchestrating mobile approval notifications, risk badges, and remote actions."""

    def __init__(
        self,
        token: str,
        chat_id: str,
        cdp_client: AntigravityCDPClient,
        approval_manager: Optional[ApprovalManager] = None,
        security_manager: Optional[SecurityManager] = None,
        telemetry_streamer: Optional[TelemetryStreamer] = None,
        risk_engine: Optional[RiskEngine] = None,
    ):
        self.token = token
        self.chat_id = chat_id.strip()
        self.cdp_client = cdp_client
        self.approval_manager = approval_manager or ApprovalManager()
        self.security_manager = security_manager or SecurityManager(self.chat_id)
        self.telemetry_streamer = telemetry_streamer or TelemetryStreamer(chat_id=self.chat_id)
        self.risk_engine = risk_engine or RiskEngine()
        self.app: Optional[Application] = None
        self.awaiting_feedback_event_id: Optional[str] = None
        self._sweeper_task: Optional[asyncio.Task] = None
        self._running: bool = False

        # Link telemetry streamer back to cdp_client
        self.cdp_client.telemetry_streamer = self.telemetry_streamer

    async def initialize(self):
        """Build and configure telegram Application and handlers."""
        self.app = Application.builder().token(self.token).build()
        self.telemetry_streamer.bot_app = self.app

        self.app.bot_data["bridge_bot"] = self

        # Command Handlers
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("help", self.cmd_start))
        self.app.add_handler(CommandHandler("status", self.cmd_status))
        self.app.add_handler(CommandHandler("projects", self.cmd_projects))
        self.app.add_handler(CommandHandler("targets", self.cmd_projects))
        self.app.add_handler(CommandHandler("test", self.cmd_test))
        self.app.add_handler(CommandHandler("verify", self.cmd_verify))
        self.app.add_handler(CommandHandler("clear", self.cmd_clear))
        self.app.add_handler(CommandHandler("telemetry", self.cmd_telemetry))
        self.app.add_handler(CommandHandler("steer", self.cmd_steer))
        self.app.add_handler(CommandHandler("exec", self.cmd_exec))
        self.app.add_handler(CommandHandler("pause", self.cmd_pause))
        self.app.add_handler(CommandHandler("resume", self.cmd_resume))
        self.app.add_handler(CommandHandler("cancel", self.cmd_cancel))


        self.app.add_handler(CallbackQueryHandler(self.handle_callback))
        self.app.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), self.handle_reply_text))
        self.app.add_error_handler(self.error_handler)

        # Register CDP approval listener
        self.cdp_client.register_approval_handler(self.send_approval_prompt)

    async def start(self):
        """Start Telegram bot updater polling and background expiration sweeper."""
        if not self.app:
            await self.initialize()
        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling(drop_pending_updates=True)
        self._running = True
        self._sweeper_task = asyncio.create_task(self._expiration_sweeper_loop())
        logger.info("✅ Telegram Bot polling initialized successfully!")

    async def stop(self):
        """Gracefully stop Telegram bot and background tasks."""
        self._running = False
        if self._sweeper_task:
            self._sweeper_task.cancel()
        if self.app:
            await self.app.updater.stop()
            await self.app.stop()
            await self.app.shutdown()
            logger.info("Telegram Bot shut down.")

    async def _expiration_sweeper_loop(self):
        """Background sweeper revoking expired prompt cards on Telegram."""
        while self._running:
            try:
                expired = self.approval_manager.clean_expired()
                for app in expired:
                    if app.telegram_message_id and self.app and self.chat_id:
                        try:
                            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            await self.app.bot.edit_message_text(
                                chat_id=self.chat_id,
                                message_id=app.telegram_message_id,
                                text=(
                                    f"⏱ <b>PROMPT EXPIRED</b>\n\n"
                                    f"<b>Event ID:</b> <code>{app.event_id}</code>\n"
                                    f"<b>Status:</b> <code>[⏱ EXPIRED]</code> at <code>{now_str}</code>\n\n"
                                    f"<i>No action was taken within {app.ttl_seconds}s. Prompt has been revoked.</i>"
                                ),
                                parse_mode="HTML",
                                reply_markup=None,
                            )
                            app.telegram_message_id = None
                        except Exception:
                            pass
            except Exception as e:
                logger.debug(f"Sweeper iteration error: {e}")
            await asyncio.sleep(10)

    async def send_approval_prompt(self, msg: Dict[str, Any], details: Dict[str, Any]):
        """Push an inline authorization prompt to Telegram with Risk Badge."""
        if not self.chat_id:
            logger.warning("TELEGRAM_CHAT_ID is not configured. Cannot dispatch alert message.")
            return

        approval = self.approval_manager.create_approval(msg, details)
        timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        risk_badge = details.get("risk_badge", "🟢 <b>LOW RISK ACTION</b>")
        risk_reason = html.escape(str(details.get("risk_reason", "Standard request.")))
        event_type = html.escape(str(details.get("event_type", "Action Request")))

        options = details.get("options", [])
        options_text = ""
        if options:
            opt_lines = ["\n<b>Available Choices:</b>"]
            for opt in options:
                idx = opt.get("index", 1)
                txt = opt.get("text", "")
                is_all = opt.get("isAcceptAll", False)
                star = "🌟 " if is_all else ""
                opt_lines.append(f"  {idx}️⃣ {star}<code>{html.escape(txt)}</code>")
            options_text = "\n".join(opt_lines) + "\n"

        expires_info = f"<b>Expires in:</b> <code>{approval.ttl_seconds}s</code>\n\n" if (approval.ttl_seconds and approval.ttl_seconds > 0) else ""

        alert_text = (
            f"🚨 <b>ANTIGRAVITY APPROVAL REQUIRED</b>\n"
            f"{risk_badge}\n\n"
            f"<b>Event Type:</b> {event_type}\n"
            f"<b>Assessment:</b> <i>{risk_reason}</i>\n"
            f"<b>Time:</b> <code>{timestamp_str}</code>\n"
            f"{expires_info}"
            f"{details.get('context_details', '')}\n"
            f"{options_text}\n"
            f"<i>Tap an option below to confirm authorization:</i>"
        )
        alert_text = safe_truncate_html(alert_text, 4000)

        keyboard = []
        if options:
            for opt in options:
                idx = opt.get("index", 1)
                txt = opt.get("text", "")
                tele_id = opt.get("teleId", "")
                is_all = opt.get("isAcceptAll", False)

                if is_all or "always" in txt.lower() or "accept all" in txt.lower() or "in this conversation" in txt.lower():
                    if "conversation" in txt.lower():
                        btn_label = f"🌟 {idx}. In Conversation"
                    elif "accept all" in txt.lower() or "all files" in txt.lower():
                        btn_label = f"🌟 {idx}. Accept All Files"
                    else:
                        btn_label = f"🌟 {idx}. Always Allow"
                elif "yes" in txt.lower() or "allow" in txt.lower() or "accept" in txt.lower():
                    btn_label = f"✅ {idx}. Allow Once"
                elif "no" in txt.lower() or "reject" in txt.lower() or "deny" in txt.lower() or "skip" in txt.lower():
                    btn_label = f"❌ {idx}. Reject"
                else:
                    short_txt = txt if len(txt) <= 24 else txt[:22] + "..."
                    btn_label = f"🔹 {idx}. {short_txt}"

                keyboard.append([
                    InlineKeyboardButton(btn_label, callback_data=f"opt:{approval.event_id}:{tele_id}:{idx}")
                ])

            keyboard.append([
                InlineKeyboardButton("💬 Deny with Feedback", callback_data=f"feedback:{approval.event_id}")
            ])
        else:
            keyboard = [
                [
                    InlineKeyboardButton("✅ Allow", callback_data=f"approve:{approval.event_id}"),
                    InlineKeyboardButton("🌟 Accept All", callback_data=f"accept_all:{approval.event_id}"),
                ],
                [
                    InlineKeyboardButton("❌ Deny", callback_data=f"deny:{approval.event_id}"),
                    InlineKeyboardButton("💬 Feedback", callback_data=f"feedback:{approval.event_id}"),
                ],
            ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        try:
            sent_msg = await self.app.bot.send_message(
                chat_id=self.chat_id,
                text=alert_text,
                parse_mode="HTML",
                reply_markup=reply_markup,
            )
            approval.telegram_message_id = sent_msg.message_id
            self.telemetry_streamer.set_agent_state("🚨 Awaiting Authorization")
            asyncio.create_task(self.telemetry_streamer.update_live_message())
            logger.info(f"Dispatched approval prompt [ID: {approval.event_id}] to Chat ID {self.chat_id}")
        except Exception as e:
            logger.error(f"Failed to send Telegram prompt message: {e}")

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Process mobile inline button interactions."""
        query = update.callback_query
        if not query:
            return

        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            await query.answer("❌ Unauthorized user or chat.", show_alert=True)
            return

        await query.answer()
        data = query.data or ""
        if ":" not in data:
            return

        action, event_id = data.split(":", 1)

        if action == "verify_demo":
            approved = (event_id == "approve")
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if approved:
                proof_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "VERIFICATION_PROOF.txt")
                try:
                    with open(proof_file, "w", encoding="utf-8") as f:
                        f.write(f"=== ANTIGRAVITY TELEGRAM BRIDGE VERIFICATION PROOF ===\n")
                        f.write(f"Status: AUTHORIZED & EXECUTED VIA TELEGRAM\n")
                        f.write(f"Timestamp: {now_str}\n")
                        f.write(f"Chat ID: {chat_id}\n")
                        f.write(f"Port: {self.cdp_client.port}\n")
                        f.write(f"=====================================================\n")
                except Exception as e:
                    logger.error(f"Error writing verification proof: {e}")

                if query.message:
                    await query.edit_message_text(
                        f"✅ <b>APPROVED & AUTHORIZED</b>\n\n"
                        f"🎉 <b>LIVE ACTION VERIFIED & EXECUTED!</b>\n\n"
                        f"📄 <b>File Created:</b> <code>VERIFICATION_PROOF.txt</code>\n"
                        f"⏱ <b>Authorized at:</b> <code>{now_str}</code>\n"
                        f"💻 <b>Instance:</b> Antigravity IDE (Port {self.cdp_client.port})\n\n"
                        f"<b>Decision Status:</b> <code>[✅ ALLOWED]</code>",
                        parse_mode="HTML"
                    )
            else:
                if query.message:
                    await query.edit_message_text(
                        f"❌ <b>DENIED & REJECTED</b>\n\n"
                        f"<b>Decision Status:</b> <code>[❌ DENIED]</code> at <code>{now_str}</code>",
                        parse_mode="HTML"
                    )
            return

        if action == "opt":
            parts = event_id.split(":")
            actual_event_id = parts[0]
            opt_tele_id = parts[1] if len(parts) > 1 else ""
            opt_idx = parts[2] if len(parts) > 2 else "1"

            approval = self.approval_manager.get_approval(actual_event_id)
            if not approval or approval.status != ApprovalStatus.PENDING:
                if query.message:
                    await query.edit_message_text("⏱ <b>Prompt Expired / Already Resolved</b>", parse_mode="HTML")
                return

            options = approval.details.get("options", [])
            selected_opt = next((o for o in options if str(o.get("index")) == str(opt_idx) or o.get("teleId") == opt_tele_id), None)
            opt_desc = selected_opt.get("text", f"Option {opt_idx}") if selected_opt else f"Option {opt_idx}"

            is_deny_opt = "no" in opt_desc.lower() or "reject" in opt_desc.lower()
            approved = not is_deny_opt

            self.approval_manager.resolve_approval(actual_event_id, approved=approved, selected_option={"index": opt_idx, "text": opt_desc})

            target_ws_url = approval.details.get("target_ws_url") or approval.details.get("ws_url")

            # Click option and then Submit via CDP on target project instance
            allow_id = approval.details.get("allow_id")
            await self.cdp_client.click_remote_option(opt_tele_id, submit_id=allow_id, target_ws_url=target_ws_url)

            await self.cdp_client.send_approval_response(
                cdp_id=approval.cdp_id,
                approved=approved,
                feedback=f"Selected Option {opt_idx}: {opt_desc}",
                target_ws_url=target_ws_url
            )

            self.telemetry_streamer.set_agent_state("🟢 Active" if approved else "⏸ Denied")
            asyncio.create_task(self.telemetry_streamer.update_live_message())
            await self._update_message_resolution(query, approval)
            return

        if action == "accept_all":
            approval = self.approval_manager.get_approval(event_id)
            if not approval or approval.status != ApprovalStatus.PENDING:
                if query.message:
                    await query.edit_message_text("⏱ <b>Prompt Expired / Already Resolved</b>", parse_mode="HTML")
                return

            options = approval.details.get("options", [])
            accept_all_opt = next((o for o in options if o.get("isAcceptAll")), None)

            self.approval_manager.resolve_approval(event_id, approved=True, selected_option={"index": "All", "text": "Accept All / Always Allow"})

            target_ws_url = approval.details.get("target_ws_url") or approval.details.get("ws_url")

            if accept_all_opt:
                await self.cdp_client.click_remote_option(accept_all_opt.get("teleId"), submit_id=approval.details.get("allow_id"), target_ws_url=target_ws_url)
            else:
                allow_id = approval.details.get("allow_id")
                if allow_id:
                    await self.cdp_client.click_remote_element(allow_id, target_ws_url=target_ws_url)

            await self.cdp_client.send_approval_response(
                cdp_id=approval.cdp_id,
                approved=True,
                feedback="Accept All / Always Allow",
                target_ws_url=target_ws_url
            )

            self.telemetry_streamer.set_agent_state("🟢 Active")
            asyncio.create_task(self.telemetry_streamer.update_live_message())
            await self._update_message_resolution(query, approval)
            return

        approval = self.approval_manager.get_approval(event_id)

        if not approval:
            if query.message:
                await query.edit_message_text("⚠️ <b>Request Not Found or Expired</b>", parse_mode="HTML")
            return

        if approval.status != ApprovalStatus.PENDING or approval.is_expired:
            status_str = approval.status.value
            if query.message:
                await query.edit_message_text(f"⏱ <b>Prompt Expired / Already Resolved [{status_str}]</b>", parse_mode="HTML")
            return

        if action == "feedback":
            self.awaiting_feedback_event_id = event_id
            if query.message:
                await query.message.reply_text(
                    f"💬 <b>Feedback Mode Activated for Event [{event_id}]</b>\n\n"
                    f"Please type your response / custom instructions below to send back to Antigravity IDE:",
                    parse_mode="HTML"
                )
            return

        approved = (action == "approve")
        self.approval_manager.resolve_approval(event_id, approved)

        target_ws_url = approval.details.get("target_ws_url") or approval.details.get("ws_url")

        # If DOM element ID is associated, click the corresponding remote button on target project
        allow_id = approval.details.get("allow_id")
        deny_id = approval.details.get("deny_id")
        if approved and allow_id:
            await self.cdp_client.click_remote_element(allow_id, target_ws_url=target_ws_url)
        elif not approved and deny_id:
            await self.cdp_client.click_remote_element(deny_id, target_ws_url=target_ws_url)

        # Handle live verification test execution
        if approved and approval.details.get("is_verification_test"):
            try:
                proof_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "VERIFICATION_PROOF.txt")
                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                with open(proof_file, "w", encoding="utf-8") as f:
                    f.write(f"=== ANTIGRAVITY TELEGRAM BRIDGE VERIFICATION PROOF ===\n")
                    f.write(f"Status: AUTHORIZED & EXECUTED VIA TELEGRAM\n")
                    f.write(f"Timestamp: {now_str}\n")
                    f.write(f"Event ID: {event_id}\n")
                    f.write(f"Chat ID: {chat_id}\n")
                    f.write(f"Port: {self.cdp_client.port}\n")
                    f.write(f"=====================================================\n")

                if query.message:
                    await query.message.reply_text(
                        f"🎉 <b>LIVE ACTION VERIFIED & EXECUTED!</b>\n\n"
                        f"📄 <b>File Created:</b> <code>VERIFICATION_PROOF.txt</code>\n"
                        f"⏱ <b>Authorized at:</b> <code>{now_str}</code>\n"
                        f"💻 <b>Instance:</b> Antigravity IDE (Port {self.cdp_client.port})\n\n"
                        f"<i>Check your workspace folder—the file has been generated!</i>",
                        parse_mode="HTML"
                    )
            except Exception as e:
                logger.error(f"Failed to write verification proof file: {e}")

        await self.cdp_client.send_approval_response(
            cdp_id=approval.cdp_id,
            approved=approved,
            feedback=approval.feedback,
            target_ws_url=target_ws_url
        )

        self.telemetry_streamer.set_agent_state("🟢 Active")
        asyncio.create_task(self.telemetry_streamer.update_live_message())
        await self._update_message_resolution(query, approval)

    async def handle_reply_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Process incoming text reply when user is in feedback mode."""
        if not update.message or not update.message.text:
            return

        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        if self.awaiting_feedback_event_id:
            event_id = self.awaiting_feedback_event_id
            self.awaiting_feedback_event_id = None
            feedback_text = update.message.text.strip()

            approval = self.approval_manager.resolve_approval(event_id, approved=False, feedback=feedback_text)
            if approval:
                target_ws_url = approval.details.get("target_ws_url") or approval.details.get("ws_url")
                deny_id = approval.details.get("deny_id")
                if deny_id:
                    await self.cdp_client.click_remote_element(deny_id, target_ws_url=target_ws_url)

                await self.cdp_client.send_approval_response(
                    cdp_id=approval.cdp_id,
                    approved=False,
                    feedback=feedback_text,
                    target_ws_url=target_ws_url
                )
                await self.cdp_client.send_steering_prompt(feedback_text, target_filter=approval.details.get("project_name"))

                await update.message.reply_text(
                    f"❌ <b>Denied with User Feedback</b>\n\n"
                    f"<b>Event ID:</b> <code>{event_id}</code>\n"
                    f"<b>Feedback Sent:</b> <code>{feedback_text}</code>",
                    parse_mode="HTML"
                )
                self.telemetry_streamer.set_agent_state("🟢 Active")
                asyncio.create_task(self.telemetry_streamer.update_live_message())

    async def _update_message_resolution(self, query, approval: PendingApproval):
        """Update inline prompt message text showing final decision badge."""
        timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        is_approved = (approval.status == ApprovalStatus.APPROVED)

        header = "✅ <b>APPROVED & AUTHORIZED</b>" if is_approved else "❌ <b>DENIED & REJECTED</b>"
        badge = "[✅ ALLOWED]" if is_approved else "[❌ DENIED]"

        orig_text = query.message.text_html if query.message else ""
        lines = orig_text.splitlines()
        filtered_lines = [l for l in lines if "Tap an option below" not in l]
        cleaned_orig = "\n".join(filtered_lines)

        feedback_info = f"\n<b>User Feedback:</b> <code>{approval.feedback}</code>" if approval.feedback else ""
        option_info = f"\n<b>Selected Option:</b> <code>{approval.selected_option.get('text', '')}</code>" if approval.selected_option else ""

        new_text = (
            f"<b>{header}</b>\n\n"
            f"{cleaned_orig}\n\n"
            f"<b>Decision Status:</b> <code>{badge}</code> at <code>{timestamp_str}</code>"
            f"{option_info}"
            f"{feedback_info}"
        )

        try:
            await query.edit_message_text(text=new_text, parse_mode="HTML", reply_markup=None)
        except Exception as e:
            logger.error(f"Error editing Telegram message text: {e}")

    # Command Handlers
    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else "Unknown"
        if not self.security_manager.is_authorized(chat_id):
            return

        text = (
            f"🤖 <b>Antigravity Telegram Remote Control Bridge v3.1</b>\n\n"
            f"<b>Your Chat ID:</b> <code>{chat_id}</code>\n\n"
            f"<b>Remote Agent Commands:</b>\n"
            f"• /projects - List all connected IDE projects & targets\n"
            f"• /steer &lt;prompt&gt; - Inject mid-task instruction\n"
            f"• /exec &lt;cmd&gt; - Execute shell command remotely\n"
            f"• /pause - Pause active agent execution\n"
            f"• /resume - Resume paused agent execution\n"
            f"• /cancel - Cancel active agent task\n"
            f"• /telemetry - Display live telemetry card\n"
            f"• /status - Check bridge status & CDP connection\n"
            f"• /verify - Run live interactive approval & file creation test\n"
            f"• /test - Trigger simulated approval with Risk Badge\n"
            f"• /clear - Clear pending prompts\n"
        )
        if update.message:
            await update.message.reply_text(text, parse_mode="HTML")

    async def cmd_projects(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        projects = self.cdp_client.get_all_projects_info()
        if not projects:
            text = (
                "📁 <b>Antigravity IDE Projects</b>\n\n"
                "⚠️ No connected IDE projects found right now.\n"
                "Ensure Antigravity IDE is open with remote debugging enabled."
            )
        else:
            lines = [f"📁 <b>Available Antigravity IDE Projects ({len(projects)} Found)</b>\n"]
            for idx, p in enumerate(projects, 1):
                status_icon = "🟢 Connected" if p["connected"] else "🔴 Disconnected"
                proj_name = p.get("project_name") or p.get("title") or "Antigravity Workspace"

                card_lines = [
                    f"<b>{idx}. {proj_name}</b>",
                    f"   • <b>Port:</b> <code>{p['port']}</code>",
                    f"   • <b>Status:</b> {status_icon}",
                ]
                if p.get("active_view"):
                    card_lines.append(f"   • <b>Active View:</b> {p['active_view']}")
                if p.get("workspace_path"):
                    card_lines.append(f"   • <b>Workspace:</b> <code>{p['workspace_path']}</code>")
                elif p.get("target_url") and not str(p.get("target_url", "")).startswith("vscode-file:"):
                    card_lines.append(f"   • <b>URL:</b> <code>{p['target_url'][:60]}</code>")

                lines.append("\n".join(card_lines) + "\n")
            text = "\n".join(lines).strip()

        if update.message:
            await update.message.reply_text(text, parse_mode="HTML")


    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        cdp_status = "✅ Connected to Antigravity IDE" if self.cdp_client.connected else "⚠️ Disconnected (Searching...)"
        pending_cnt = self.approval_manager.active_pending_count()

        status_text = (
            f"📊 <b>Antigravity Bridge v3.0 Status</b>\n\n"
            f"<b>CDP Target:</b> <code>{self.cdp_client.host}:{self.cdp_client.port}</code>\n"
            f"<b>Connection:</b> {cdp_status}\n"
            f"<b>Active Target:</b> <code>{self.cdp_client.active_target_title or 'N/A'}</code>\n"
            f"<b>Pending Prompts:</b> <code>{pending_cnt}</code>\n"
        )
        if update.message:
            await update.message.reply_text(status_text, parse_mode="HTML")

    async def cmd_telemetry(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        card_text = self.telemetry_streamer.render_telemetry_card()
        if update.message:
            sent = await update.message.reply_text(card_text, parse_mode="HTML")
            self.telemetry_streamer.live_message_id = sent.message_id
            self.telemetry_streamer.last_edit_time = time.time()

    async def cmd_steer(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        args = context.args or []
        if not args:
            if update.message:
                await update.message.reply_text(
                    "⚠️ <b>Usage:</b>\n"
                    "• <code>/steer &lt;instruction text&gt;</code> (Broadcast to all projects)\n"
                    "• <code>/steer &lt;project_name_or_index&gt; &lt;instruction text&gt;</code> (Target specific project)",
                    parse_mode="HTML"
                )
            return

        projects = self.cdp_client.get_all_projects_info()
        target_filter = None
        prompt_words = args

        first_arg = args[0].strip()
        if len(args) > 1:
            if first_arg.isdigit():
                idx = int(first_arg)
                if 1 <= idx <= len(projects):
                    target_filter = projects[idx - 1].get("project_name") or projects[idx - 1].get("title")
                    prompt_words = args[1:]
            else:
                match = next((p for p in projects if first_arg.lower() in (p.get("project_name", "").lower())), None)
                if match:
                    target_filter = match.get("project_name")
                    prompt_words = args[1:]

        prompt = " ".join(prompt_words)
        success = await self.cdp_client.send_steering_prompt(prompt, target_filter=target_filter)
        if update.message:
            if success:
                target_str = f" to <b>{target_filter}</b>" if target_filter else " (Broadcast to all)"
                await update.message.reply_text(f"🎯 <b>Steering Instruction Dispatched{target_str}:</b> <code>{html.escape(prompt)}</code>", parse_mode="HTML")
            else:
                await update.message.reply_text(
                    "⚠️ <b>CDP Disconnected</b>\n\n"
                    "No active Antigravity IDE instance is connected on remote debugging ports.\n"
                    "Please ensure Antigravity IDE is running with remote debugging enabled.",
                    parse_mode="HTML"
                )

    async def cmd_exec(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        args = context.args or []
        if not args:
            if update.message:
                await update.message.reply_text(
                    "⚠️ <b>Usage:</b>\n"
                    "• <code>/exec &lt;command line&gt;</code> (Broadcast to all)\n"
                    "• <code>/exec &lt;project_name_or_index&gt; &lt;command line&gt;</code> (Target specific project)",
                    parse_mode="HTML"
                )
            return

        projects = self.cdp_client.get_all_projects_info()
        target_filter = None
        cmd_words = args

        first_arg = args[0].strip()
        if len(args) > 1:
            if first_arg.isdigit():
                idx = int(first_arg)
                if 1 <= idx <= len(projects):
                    target_filter = projects[idx - 1].get("project_name") or projects[idx - 1].get("title")
                    cmd_words = args[1:]
            else:
                match = next((p for p in projects if first_arg.lower() in (p.get("project_name", "").lower())), None)
                if match:
                    target_filter = match.get("project_name")
                    cmd_words = args[1:]

        cmd = " ".join(cmd_words)
        risk_level, badge, reason = self.risk_engine.evaluate_event({
            "event_type": "💻 Terminal Command Execution",
            "raw_cmd": cmd,
        })
        success = await self.cdp_client.send_remote_command(cmd, target_filter=target_filter)
        if update.message:
            if success:
                target_str = f"\n<b>Target:</b> <code>{target_filter}</code>" if target_filter else ""
                await update.message.reply_text(
                    f"💻 <b>Remote Command Executed</b>\n"
                    f"{badge}{target_str}\n"
                    f"<b>Command:</b> <code>{html.escape(cmd)}</code>\n"
                    f"<b>Assessment:</b> <i>{html.escape(reason)}</i>",
                    parse_mode="HTML"
                )
            else:
                await update.message.reply_text(
                    f"⚠️ <b>Remote Command Broadcast Failed</b>\n\n"
                    f"No active Antigravity IDE debugger connected.\n"
                    f"Command was: <code>{html.escape(cmd)}</code>",
                    parse_mode="HTML"
                )

    async def cmd_pause(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        await self.cdp_client.send_agent_control("pause")
        self.telemetry_streamer.set_agent_state("⏸ Paused")
        await self.telemetry_streamer.update_live_message(force=True)
        if update.message:
            await update.message.reply_text("⏸ <b>Agent Paused Remotely</b>", parse_mode="HTML")

    async def cmd_resume(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        await self.cdp_client.send_agent_control("resume")
        self.telemetry_streamer.set_agent_state("🟢 Active")
        await self.telemetry_streamer.update_live_message(force=True)
        if update.message:
            await update.message.reply_text("▶️ <b>Agent Resumed Remotely</b>", parse_mode="HTML")

    async def cmd_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        await self.cdp_client.send_agent_control("cancel")
        self.telemetry_streamer.set_agent_state("🛑 Cancelled")
        await self.telemetry_streamer.update_live_message(force=True)
        if update.message:
            await update.message.reply_text("🛑 <b>Agent Execution Cancelled Remotely</b>", parse_mode="HTML")

    async def cmd_test(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        simulated_msg = {
            "id": 9999,
            "method": "Antigravity.run_command",
            "params": {
                "command": "rm -rf /var/db/data --password='SuperSecretPassword123'",
                "cwd": "C:/AntigravityWorkspace/project",
            }
        }
        details = self.cdp_client.parse_event_details(simulated_msg)
        await self.send_approval_prompt(simulated_msg, details)

        if update.message:
            await update.message.reply_text("🧪 <b>Test approval prompt with HIGH RISK badge sent!</b>", parse_mode="HTML")

    async def cmd_verify(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        verify_msg = {
            "id": 8888,
            "method": "Antigravity.verify_action",
            "params": {
                "action": "Generate VERIFICATION_PROOF.txt certificate",
                "target": f"Antigravity IDE (Port {self.cdp_client.port})",
                "command": "create_file VERIFICATION_PROOF.txt",
                "cwd": os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            }
        }
        details = self.cdp_client.parse_event_details(verify_msg)
        details["is_verification_test"] = True
        details["event_type"] = "🧪 Live Action Verification Test"
        details["context_details"] = (
            f"<b>IDE Instance:</b> <code>Antigravity IDE</code> (Port {self.cdp_client.port})\n"
            f"<b>Action:</b> <code>Generate VERIFICATION_PROOF.txt</code>\n"
            f"<b>Notice:</b> Tapping <b>'Allow'</b> will instantly create this verification file in your workspace."
        )
        await self.send_approval_prompt(verify_msg, details)

        if update.message:
            await update.message.reply_text("🧪 <b>Live verification prompt dispatched! Tap 'Allow' to execute.</b>", parse_mode="HTML")

    async def cmd_clear(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        self.approval_manager.clear_all()
        if update.message:
            await update.message.reply_text("🧹 <b>Cleared all pending approval entries.</b>", parse_mode="HTML")

    async def error_handler(self, update: object, context: ContextTypes.DEFAULT_TYPE):
        """Global error handler for all Telegram updates."""
        logger.error(f"Telegram Bot Exception while handling update {update}: {context.error}", exc_info=context.error)
