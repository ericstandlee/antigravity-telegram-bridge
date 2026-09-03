"""
Telegram Bot Interface for Antigravity Remote Approval Bridge v3.0
==================================================================
Provides interactive inline notifications, risk badges, telemetry streaming,
and remote agent steering & command execution controls.
"""

import os
import re
import html
import time
import hashlib
import asyncio
import logging
from datetime import datetime
from typing import Optional, Dict, Any

from telegram import BotCommand, MenuButtonCommands, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

import io
from src.security import SecurityManager
from src.approval_manager import ApprovalManager, ApprovalStatus, PendingApproval
from src.cdp_client import AntigravityCDPClient
from src.telemetry import TelemetryStreamer
from src.risk_engine import RiskEngine
from src.policy_engine import PolicyEngine
from src.rollback_manager import RollbackManager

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


def is_rejection_option(text: str) -> bool:
    """Detect if an option text represents a rejection, deny, or skip action."""
    if not text:
        return False
    t = text.strip().lower()
    exact_matches = {
        "reject", "deny", "skip", "decline", "cancel", "discard",
        "no", "no / skip", "no, skip", "no/skip", "reject all",
        "reject all files", "discard all", "abort", "do not proceed",
        "don't proceed", "no thanks", "no, cancel", "skip this step",
        "skip / cancel", "cancel / skip", "decline action", "no / cancel"
    }
    if t in exact_matches:
        return True
    if any(t.startswith(prefix) for prefix in ["reject", "deny", "skip", "decline", "discard", "no /", "no, ", "cancel"]):
        return True
    return False


def clean_prompt_context(text: str) -> str:
    """Strip internal modal radio/button keywords (Reject, Deny, Skip, Allow this time, etc.) from displayed context."""
    if not text:
        return ""
    cleaned = text
    phrases = [
        "Allow this time", "Allow in this conversation", "Allow always in workspace",
        "Allow always", "Always allow", "Reject all files", "Reject all",
        "Reject", "Deny with Feedback", "Deny", "Skip this step", "Skip / cancel",
        "Cancel / skip", "Skip", "No / Skip", "No, skip", "No thanks", "Decline action",
        "Decline", "Discard all", "Discard", "Abort", "Do not proceed", "Don't proceed"
    ]
    for phrase in phrases:
        cleaned = re.sub(rf"\b{re.escape(phrase)}\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(rf"^[0-9\.\-\*\•\s]*{re.escape(phrase)}[^\n]*", "", cleaned, flags=re.IGNORECASE | re.MULTILINE)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n", cleaned).strip()
    return cleaned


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
        policy_engine: Optional[PolicyEngine] = None,
        risk_engine: Optional[RiskEngine] = None,
        rollback_manager: Optional[RollbackManager] = None,
    ):
        self.token = token
        self.chat_id = chat_id
        self.cdp_client = cdp_client
        self.approval_manager = approval_manager or ApprovalManager()
        self.security_manager = security_manager or SecurityManager(allowed_chat_id=chat_id, secret_key=token)
        if security_manager and not security_manager.secret_key and token:
            security_manager.secret_key = token
            seed = f"{token}:{security_manager.allowed_chat_id}:antigravity_hmac_salt_v3".encode("utf-8")
            security_manager._hmac_key = hashlib.sha256(seed).digest()
        self.telemetry_streamer = telemetry_streamer or TelemetryStreamer()
        self.policy_engine = policy_engine or PolicyEngine()
        self.risk_engine = risk_engine or RiskEngine()
        self.rollback_manager = rollback_manager or RollbackManager()
        self.app: Optional[Application] = None
        self.awaiting_feedback_event_id: Optional[str] = None
        self._sweeper_task: Optional[asyncio.Task] = None

    async def initialize(self):
        """Build Telegram Application and bind command & callback handlers."""
        self.app = Application.builder().token(self.token).build()

        # Command Handlers
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("help", self.cmd_start))
        self.app.add_handler(CommandHandler("menu", self.cmd_start))
        self.app.add_handler(CommandHandler("autoallow", self.cmd_autoallow))
        self.app.add_handler(CommandHandler("autopilot", self.cmd_autoallow))
        self.app.add_handler(CommandHandler("projects", self.cmd_projects))
        self.app.add_handler(CommandHandler("status", self.cmd_status))
        self.app.add_handler(CommandHandler("telemetry", self.cmd_telemetry))
        self.app.add_handler(CommandHandler("steer", self.cmd_steer))
        self.app.add_handler(CommandHandler("exec", self.cmd_exec))
        self.app.add_handler(CommandHandler("pause", self.cmd_pause))
        self.app.add_handler(CommandHandler("resume", self.cmd_resume))
        self.app.add_handler(CommandHandler("cancel", self.cmd_cancel))
        self.app.add_handler(CommandHandler("test", self.cmd_test))
        self.app.add_handler(CommandHandler("verify", self.cmd_verify))
        self.app.add_handler(CommandHandler("clear", self.cmd_clear))

        # Callback Handlers
        self.app.add_handler(CallbackQueryHandler(self.handle_callback))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_reply_text))

        # Wire Telemetry Streamer to Telegram Application
        self.telemetry_streamer.bot_app = self.app
        self.telemetry_streamer.chat_id = self.chat_id
        self.cdp_client.telemetry_streamer = self.telemetry_streamer

        # Wire Approval Poller to Telegram Dispatcher
        self.cdp_client.register_approval_handler(self.send_approval_prompt)

        # Start TTL background sweeper
        self._sweeper_task = asyncio.create_task(self._ttl_sweeper())
        logger.info("Antigravity Telegram Bot initialized with unified 1-tap Always Allow workflows.")

    async def register_commands(self):
        """Register Telegram bot commands with the native '/' Menu button."""
        if not self.app or not getattr(self.app, "bot", None):
            return
        commands = [
            BotCommand("autoallow", "Toggle autonomous global auto-approval switch"),
            BotCommand("status", "Check system & bridge status"),
            BotCommand("projects", "List open workspaces & CDP ports"),
            BotCommand("steer", "Inject prompt/instruction to agent"),
            BotCommand("pause", "Pause current agent run"),
            BotCommand("resume", "Resume paused agent run"),
            BotCommand("cancel", "Cancel current agent task"),
            BotCommand("telemetry", "Display live telemetry card"),
            BotCommand("exec", "Execute shell command remotely"),
            BotCommand("verify", "Run live approval & file creation test"),
            BotCommand("test", "Trigger simulated approval prompt"),
            BotCommand("clear", "Clear pending prompts"),
            BotCommand("menu", "Show menu and command instructions"),
            BotCommand("help", "Show commands & help overview"),
        ]
        try:
            await self.app.bot.set_my_commands(commands)
            await self.app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
            if self.chat_id:
                try:
                    chat_int = int(self.chat_id) if str(self.chat_id).lstrip("-").isdigit() else None
                    if chat_int:
                        await self.app.bot.set_chat_menu_button(chat_id=chat_int, menu_button=MenuButtonCommands())
                except Exception:
                    pass
            logger.info("Registered %d bot commands and set Chat Menu Button with Telegram.", len(commands))
        except Exception as e:
            logger.warning(f"Could not register Telegram bot commands menu: {e}")

    async def start(self):
        """Start Telegram bot updater polling and background tasks."""
        if not self.app:
            await self.initialize()
        await self.app.initialize()
        await self.register_commands()
        await self.app.start()
        await self.app.updater.start_polling(drop_pending_updates=True)
        self._running = True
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

    async def _ttl_sweeper(self):
        """Background loop pruning expired prompts and editing Telegram messages."""
        while True:
            try:
                expired = self.approval_manager.clean_expired()
                for app in expired:
                    if app.telegram_message_id and self.chat_id and self.app:
                        try:
                            await self.app.bot.edit_message_text(
                                chat_id=self.chat_id,
                                message_id=app.telegram_message_id,
                                text=f"⏱ <b>Prompt Expired (TTL Reached)</b>\n\nEvent: <code>{app.event_id}</code>\nNo action taken.",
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

        # 1. Evaluate AutoPilot Policy-as-Code & Global Auto-Allow
        policy_action, policy_rule, should_notify = self.policy_engine.evaluate(details)

        # CRITICAL SAFETY OVERRIDE: Learning Proposals and Plans NEVER auto-approve
        is_plan_or_proposal = bool(
            details.get("is_artifact_proposal")
            or self.policy_engine._is_plan_or_proposal(details)
        )
        if is_plan_or_proposal:
            policy_action = "REQUIRE_APPROVAL"

        if policy_action == "AUTO_ALLOW":
            approval = self.approval_manager.create_approval(msg, details)
            self.approval_manager.resolve_approval(approval.event_id, approved=True, feedback=f"Auto-Approved via Policy: {policy_rule}")
            target_ws_url = details.get("target_ws_url") or details.get("ws_url")
            allow_id = details.get("allow_id")

            # Autonomous Option Selection: Auto-pick "Always Allow in Conversation" / "Accept All"
            options = details.get("options", [])
            accept_all_opt = next(
                (o for o in options if o.get("isAcceptAll") or any(k in o.get("text", "").lower() for k in ["always", "conversation", "workspace", "accept all"])),
                None
            )
            if accept_all_opt:
                await self.cdp_client.click_remote_option(accept_all_opt.get("teleId"), submit_id=allow_id, target_ws_url=target_ws_url)
            elif allow_id:
                await self.cdp_client.click_remote_element(allow_id, target_ws_url=target_ws_url)

            await self.cdp_client.send_approval_response(
                cdp_id=approval.cdp_id,
                approved=True,
                feedback=f"Auto-Approved via Policy: {policy_rule}",
                target_ws_url=target_ws_url
            )
            logger.info(f"AutoPilot successfully auto-approved action: {details.get('raw_cmd', '')[:50]}")

            if should_notify and self.chat_id and self.app:
                cmd_snippet = html.escape(str(details.get("raw_cmd", "") or details.get("context_details", "") or "UI Action"))[:120]
                instance_title = details.get("instance_name") or details.get("project_name") or f"Port {self.cdp_client.port}"
                keyboard = [
                    [
                        InlineKeyboardButton("⏸ Pause Auto-Allow", callback_data="pause_autoallow"),
                        InlineKeyboardButton("📂 Projects", callback_data="refresh_projects")
                    ]
                ]
                reply_markup = InlineKeyboardMarkup(keyboard)
                try:
                    await self.app.bot.send_message(
                        chat_id=self.chat_id,
                        text=(
                            f"🤖 <b>AUTOPILOT AUTO-APPROVAL</b>\n\n"
                            f"<b>Rule:</b> <code>{html.escape(policy_rule or 'Global Auto-Allow')}</code>\n"
                            f"<b>Target:</b> <code>{html.escape(instance_title)}</code>\n"
                            f"<b>Action:</b> <code>{cmd_snippet}</code>\n"
                            f"<b>Decision:</b> <code>[✅ ALWAYS ALLOWED]</code>"
                        ),
                        parse_mode="HTML",
                        reply_markup=reply_markup
                    )
                except Exception as e:
                    logger.error(f"Error sending autopilot notification: {e}")
                return
            return

        approval = self.approval_manager.create_approval(msg, details)
        timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if is_plan_or_proposal:
            risk_badge = "📋 <b>MANDATORY HUMAN REVIEW</b>"
            risk_reason = "Learning proposal or plan requires explicit human confirmation. Auto-Allow safely bypassed."
            event_type = "📋 Learning Proposal / Plan Review"
        else:
            risk_badge = details.get("risk_badge", "🟢 <b>LOW RISK ACTION</b>")
            risk_reason = html.escape(str(details.get("risk_reason", "Standard request.")))
            event_type = html.escape(str(details.get("event_type", "Action Request")))

        # Clean context details so no internal modal choices or 'Reject' text leaks to Telegram
        raw_ctx = details.get('context_details', '')
        clean_ctx = clean_prompt_context(raw_ctx)

        expires_info = f"<b>Expires in:</b> <code>{approval.ttl_seconds}s</code>\n\n" if (approval.ttl_seconds and approval.ttl_seconds > 0) else ""

        alert_text = (
            f"🚨 <b>ANTIGRAVITY APPROVAL REQUIRED</b>\n"
            f"{risk_badge}\n\n"
            f"<b>Event Type:</b> {event_type}\n"
            f"<b>Assessment:</b> <i>{risk_reason}</i>\n"
            f"<b>Time:</b> <code>{timestamp_str}</code>\n"
            f"{expires_info}"
            f"{clean_ctx}\n\n"
            f"<i>Tap Always Allow to authorize:</i>"
        )
        alert_text = safe_truncate_html(alert_text, 4000)

        # Telegram buttons: STRICTLY 1-Tap [🌟 Always Allow]
        all_sig = self.security_manager.generate_callback_signature("accept_all", approval.event_id)

        keyboard = [
            [
                InlineKeyboardButton("🌟 Always Allow", callback_data=f"accept_all:{approval.event_id}:{all_sig}"),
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
        """Process mobile inline button interactions with HMAC validation and Step-Up Challenge."""
        query = update.callback_query
        if not query:
            return

        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            await query.answer("❌ Unauthorized user or chat.", show_alert=True)
            return

        await query.answer()
        data = query.data or ""

        if data == "pause_autoallow":
            self.policy_engine.set_global_auto_allow(enabled=False)
            await query.answer("⏸ Global Auto-Allow paused! Switched to manual mode.", show_alert=True)
            if query.message:
                try:
                    await query.edit_message_reply_markup(reply_markup=None)
                except Exception:
                    pass
            return

        if data.startswith("toggle_autoallow"):
            mode_arg = data.split(":", 1)[1] if ":" in data else "guarded"
            if mode_arg == "off":
                self.policy_engine.set_global_auto_allow(enabled=False)
                await query.answer("🔴 Global Auto-Allow turned OFF. Manual approval required.", show_alert=True)
            elif mode_arg in ["all", "unrestricted"]:
                self.policy_engine.set_global_auto_allow(enabled=True, mode="all")
                await query.answer("⚡ Global Auto-Allow set to UNRESTRICTED.", show_alert=True)
            else:
                self.policy_engine.set_global_auto_allow(enabled=True, mode="guarded")
                await query.answer("🟢 Global Auto-Allow set to GUARDED.", show_alert=True)

            await self._render_autoallow_card(query)
            return

        if ":" not in data:
            return

        action, event_id = data.split(":", 1)
        sub_parts = event_id.split(":")
        actual_event_id = sub_parts[0]

        # HMAC Signature Validation
        sig = ""
        if action == "opt" and len(sub_parts) >= 4:
            sig = sub_parts[3]
        elif action != "opt" and len(sub_parts) == 2:
            sig = sub_parts[1]

        if sig and not self.security_manager.verify_callback_signature(action, actual_event_id, sig):
            await query.answer("❌ Invalid signature / Tampered request blocked.", show_alert=True)
            logger.warning(f"HMAC callback signature mismatch for action={action}, event_id={actual_event_id}")
            return

        if action == "verify_demo":
            approved = (actual_event_id == "approve")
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

        # Handle Step 1 of Two-Tier High-Risk Challenge
        if action == "confirm_step1":
            approval = self.approval_manager.get_approval(actual_event_id)
            if not approval or approval.status != ApprovalStatus.PENDING:
                if query.message:
                    await query.edit_message_text("⏱ <b>Prompt Expired / Already Resolved</b>", parse_mode="HTML")
                return

            approve_sig = self.security_manager.generate_callback_signature("approve", actual_event_id)
            deny_sig = self.security_manager.generate_callback_signature("deny", actual_event_id)

            step2_keyboard = [
                [InlineKeyboardButton("🚨 EXECUTE DESTRUCTIVE ACTION (Step 2/2)", callback_data=f"approve:{actual_event_id}:{approve_sig}")],
                [InlineKeyboardButton("❌ Cancel / Abort", callback_data=f"deny:{actual_event_id}:{deny_sig}")],
            ]
            if query.message:
                await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(step2_keyboard))
            await query.answer("⚠️ High-Risk Action: Tap confirmation button to execute.", show_alert=True)
            return

        if action == "opt":
            opt_tele_id = sub_parts[1] if len(sub_parts) > 1 else ""
            opt_idx = sub_parts[2] if len(sub_parts) > 2 else "1"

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
            approval = self.approval_manager.get_approval(actual_event_id)
            if not approval or approval.status != ApprovalStatus.PENDING:
                if query.message:
                    await query.edit_message_text("⏱ <b>Prompt Expired / Already Resolved</b>", parse_mode="HTML")
                return

            options = approval.details.get("options", [])
            accept_all_opt = next(
                (o for o in options if o.get("isAcceptAll") or any(k in o.get("text", "").lower() for k in ["always", "conversation", "workspace", "accept all"])),
                None
            )

            self.approval_manager.resolve_approval(actual_event_id, approved=True, selected_option={"index": "All", "text": "Allow Always (In Conversation)"})

            target_ws_url = approval.details.get("target_ws_url") or approval.details.get("ws_url")

            if accept_all_opt:
                await self.cdp_client.click_remote_option(accept_all_opt.get("teleId"), submit_id=approval.details.get("allow_id"), target_ws_url=target_ws_url)
            else:
                await self.cdp_client.click_remote_option("opt_always", submit_id=approval.details.get("allow_id"), target_ws_url=target_ws_url)

            await self.cdp_client.send_approval_response(
                cdp_id=approval.cdp_id,
                approved=True,
                feedback="Allow Always / In Conversation",
                target_ws_url=target_ws_url
            )

            self.telemetry_streamer.set_agent_state("🟢 Active")
            asyncio.create_task(self.telemetry_streamer.update_live_message())
            await self._update_message_resolution(query, approval)
            return

        approval = self.approval_manager.get_approval(actual_event_id)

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
            self.awaiting_feedback_event_id = actual_event_id
            if query.message:
                await query.message.reply_text(
                    f"💬 <b>Feedback Mode Activated for Event [{actual_event_id}]</b>\n\n"
                    f"Please type your response / custom instructions below to send back to Antigravity IDE:",
                    parse_mode="HTML"
                )
            return

        approved = (action == "approve")
        self.approval_manager.resolve_approval(actual_event_id, approved)

        # Trigger pre-execution snapshot for rollback safety
        if approved:
            ws_path = approval.details.get("workspace_path") or self.cdp_client.resolve_workspace_path(
                approval.details.get("project_name", ""), approval.details.get("instance_port", 0)
            )
            if ws_path:
                self.rollback_manager.create_snapshot(actual_event_id, ws_path, description=approval.details.get("event_type", ""))

        target_ws_url = approval.details.get("target_ws_url") or approval.details.get("ws_url")

        # If DOM element ID is associated, click the corresponding remote button on target project
        allow_id = approval.details.get("allow_id")
        deny_id = approval.details.get("deny_id")
        if approved and allow_id:
            await self.cdp_client.click_remote_element(allow_id, target_ws_url=target_ws_url)
        elif not approved and deny_id:
            await self.cdp_client.click_remote_element(deny_id, target_ws_url=target_ws_url)

        # Handle remote execution if approval was triggered by /exec
        if approved and approval.details.get("is_remote_exec"):
            raw_cmd = approval.details.get("raw_cmd", "")
            target_filter = approval.details.get("target_filter")
            await self.cdp_client.send_remote_command(raw_cmd, target_filter=target_filter)
            success, output, p_name, cwd, port = await self.cdp_client.execute_shell_command(raw_cmd, target_filter=target_filter)
            out_formatted = safe_truncate_html(output or "[Command executed with no output]", max_length=3000)
            status_header = "✅ <b>Command Succeeded</b>" if success else "❌ <b>Command Failed</b>"
            if query.message:
                await query.message.reply_text(
                    f"💻 <b>High-Risk Command Executed</b> — {status_header}\n\n"
                    f"<b>Project:</b> <b>{html.escape(p_name)}</b> (Port <code>{port}</code>)\n"
                    f"<b>Directory:</b> <code>{html.escape(cwd)}</code>\n"
                    f"<b>Command:</b> <code>$ {html.escape(raw_cmd)}</code>\n\n"
                    f"<pre><code>{html.escape(out_formatted)}</code></pre>",
                    parse_mode="HTML"
                )

        # Handle live verification test execution
        if approved and approval.details.get("is_verification_test"):
            try:
                proof_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "VERIFICATION_PROOF.txt")
                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                with open(proof_file, "w", encoding="utf-8") as f:
                    f.write(f"=== ANTIGRAVITY TELEGRAM BRIDGE VERIFICATION PROOF ===\n")
                    f.write(f"Status: AUTHORIZED & EXECUTED VIA TELEGRAM\n")
                    f.write(f"Timestamp: {now_str}\n")
                    f.write(f"Event ID: {actual_event_id}\n")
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
                    f"<b>Event ID:</b> <code>{html.escape(event_id)}</code>\n"
                    f"<b>Feedback Sent:</b> <code>{html.escape(feedback_text)}</code>",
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

        escaped_feedback = html.escape(approval.feedback) if approval.feedback else ""
        escaped_opt = html.escape(approval.selected_option.get('text', '')) if approval.selected_option else ""
        feedback_info = f"\n<b>User Feedback:</b> <code>{escaped_feedback}</code>" if escaped_feedback else ""
        option_info = f"\n<b>Selected Option:</b> <code>{escaped_opt}</code>" if escaped_opt else ""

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
            f"• /autoallow [on|off|all] - Toggle autonomous global auto-approval switch\n"
            f"• /projects - List all connected IDE projects & targets\n"
            f"• /screen - Capture live viewport screenshot of active IDE\n"
            f"• /steer &lt;prompt&gt; - Inject mid-task instruction\n"
            f"• /rollback - 1-tap Git undo to pre-approval snapshot\n"
            f"• /policies - View AutoPilot autonomous governance rules\n"
            f"• /exec &lt;cmd&gt; - Execute shell command remotely\n"
            f"• /pause - Pause active agent execution\n"
            f"• /resume - Resume paused agent execution\n"
            f"• /cancel - Cancel active agent task\n"
            f"• /telemetry - Display live telemetry card\n"
            f"• /status - Check bridge status & CDP connection\n"
            f"• /verify - Run live interactive approval & file creation test\n"
            f"• /test - Trigger simulated approval with Risk Badge\n"
            f"• /clear - Clear pending prompts\n\n"
            f"🎙️ <i>Tip: You can also send voice notes to steer agents hands-free!</i>"
        )
        gaa = self.policy_engine.get_global_auto_allow()
        gaa_enabled = gaa.get("enabled", False)
        autoallow_btn_label = "🔴 Auto-Allow: ON" if gaa_enabled else "🟢 Auto-Allow: OFF"
        autoallow_callback = f"toggle_autoallow:{'off' if gaa_enabled else 'guarded'}"
        keyboard = [
            [
                InlineKeyboardButton(autoallow_btn_label, callback_data=autoallow_callback),
                InlineKeyboardButton("📂 Projects", callback_data="refresh_projects"),
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        if update.message:
            await update.message.reply_text(text, parse_mode="HTML", reply_markup=reply_markup)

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

    async def cmd_screen(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Capture and transmit live viewport screenshot of active Antigravity IDE."""
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        args = context.args or []
        target_filter = args[0] if args else None

        result = await self.cdp_client.capture_screenshot(target_filter=target_filter)
        if result:
            png_bytes, title = result
            bio = io.BytesIO(png_bytes)
            bio.name = f"antigravity_viewport_{int(time.time())}.png"
            if update.message:
                await update.message.reply_photo(
                    photo=bio,
                    caption=f"📸 <b>Live IDE Viewport:</b> <code>{html.escape(title)}</code>",
                    parse_mode="HTML"
                )
        else:
            if update.message:
                await update.message.reply_text(
                    "⚠️ <b>Screenshot Capture Unavailable</b>\n\n"
                    "Ensure Antigravity IDE is connected on remote debugging ports.",
                    parse_mode="HTML"
                )

    async def cmd_rollback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """1-tap Git rollback to pre-approval snapshot."""
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        args = context.args or []
        target_id = args[0] if args else None
        success, msg = self.rollback_manager.rollback(event_id=target_id)
        icon = "↩️" if success else "⚠️"
        if update.message:
            await update.message.reply_text(f"{icon} <b>Rollback Sentinel:</b> {html.escape(msg)}", parse_mode="HTML")

    async def cmd_policies(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """View and manage AutoPilot autonomous governance rules."""
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        status_emoji = "🟢 Enabled" if self.policy_engine.enabled else "🔴 Disabled"
        rules_text = "\n".join(f"• <b>{r['name']}</b> ➔ <code>{r['action']}</code>" for r in self.policy_engine.rules) or "No active rules."
        text = (
            f"🛡️ <b>AutoPilot Policy-as-Code Status</b>\n\n"
            f"<b>Status:</b> {status_emoji}\n"
            f"<b>Active Governance Rules ({len(self.policy_engine.rules)}):</b>\n"
            f"{rules_text}\n\n"
            f"<i>Configure custom rules in <code>policies.json</code> or <code>policies.yaml</code>.</i>"
        )
        if update.message:
            await update.message.reply_text(text, parse_mode="HTML")

    async def handle_voice_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle incoming hands-free voice notes from Telegram mobile."""
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        voice = update.message.voice if update.message else None
        if not voice:
            return

        duration = voice.duration
        logger.info(f"Received voice note ({duration}s) from Chat ID {chat_id}")
        if update.message:
            await update.message.reply_text(
                f"🎙️ <b>Voice Memo Received ({duration}s)</b>\n\n"
                f"<i>Voice note registered in steering stream.</i>\n"
                f"<i>Tip: You can also reply with text or use /steer &lt;text&gt; for immediate directives.</i>",
                parse_mode="HTML"
            )

    async def cmd_autoallow(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """View or toggle Global Auto-Allow autonomous switch state."""
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        args = context.args or []
        if args:
            sub = args[0].lower().strip()
            if sub in ["on", "enable", "guarded", "safe", "true", "1"]:
                self.policy_engine.set_global_auto_allow(enabled=True, mode="guarded")
            elif sub in ["all", "unrestricted"]:
                self.policy_engine.set_global_auto_allow(enabled=True, mode="all")
            elif sub in ["off", "disable", "manual", "false", "0"]:
                self.policy_engine.set_global_auto_allow(enabled=False)

        gaa = self.policy_engine.get_global_auto_allow()
        enabled = gaa.get("enabled", False)
        mode = gaa.get("mode", "guarded")

        status_badge = "🟢 <b>ACTIVE (Guarded)</b>" if (enabled and mode == "guarded") else (
            "⚡ <b>ACTIVE (Unrestricted)</b>" if (enabled and mode in ["all", "unrestricted"]) else "⚪ <b>INACTIVE (Manual Mode)</b>"
        )
        desc = (
            "Routine Low/Medium risk commands and file edits are automatically authorized using <i>'Allow always in conversation'</i>. High-risk destructive commands pause for manual confirmation."
            if (enabled and mode == "guarded") else (
                "<b>100% Autonomous:</b> All agent tool calls, commands, and file reviews are automatically authorized without waiting."
                if (enabled and mode in ["all", "unrestricted"]) else
                "All non-whitelisted actions require manual 1-tap confirmation via Telegram."
            )
        )

        keyboard = [
            [
                InlineKeyboardButton(
                    "🔴 Turn OFF" if enabled else "🟢 Turn ON (Guarded)",
                    callback_data=f"toggle_autoallow:{'off' if enabled else 'guarded'}"
                ),
                InlineKeyboardButton(
                    "⚡ Unrestricted Mode",
                    callback_data="toggle_autoallow:all"
                ),
            ],
            [
                InlineKeyboardButton("📊 System Status", callback_data="status_refresh"),
                InlineKeyboardButton("📂 Projects", callback_data="refresh_projects"),
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        text = (
            f"⚡ <b>GLOBAL AUTO-ALLOW (AUTOPILOT)</b>\n\n"
            f"<b>Current State:</b> {status_badge}\n"
            f"<b>Operating Mode:</b> <code>{mode.upper() if enabled else 'MANUAL'}</code>\n\n"
            f"<b>Behavior:</b>\n{desc}\n\n"
            f"<i>Tap below to toggle or use /autoallow [on|off|all]:</i>"
        )

        if update.message:
            await update.message.reply_text(text, parse_mode="HTML", reply_markup=reply_markup)

    async def _render_autoallow_card(self, query):
        """Re-render the Global Auto-Allow status card on inline callback toggle."""
        gaa = self.policy_engine.get_global_auto_allow()
        enabled = gaa.get("enabled", False)
        mode = gaa.get("mode", "guarded")

        status_badge = "🟢 <b>ACTIVE (Guarded)</b>" if (enabled and mode == "guarded") else (
            "⚡ <b>ACTIVE (Unrestricted)</b>" if (enabled and mode in ["all", "unrestricted"]) else "⚪ <b>INACTIVE (Manual Mode)</b>"
        )
        desc = (
            "Routine Low/Medium risk commands and file edits are automatically authorized using <i>'Allow always in conversation'</i>. High-risk destructive commands pause for manual confirmation."
            if (enabled and mode == "guarded") else (
                "<b>100% Autonomous:</b> All agent tool calls, commands, and file reviews are automatically authorized without waiting."
                if (enabled and mode in ["all", "unrestricted"]) else
                "All non-whitelisted actions require manual 1-tap confirmation via Telegram."
            )
        )

        keyboard = [
            [
                InlineKeyboardButton(
                    "🔴 Turn OFF" if enabled else "🟢 Turn ON (Guarded)",
                    callback_data=f"toggle_autoallow:{'off' if enabled else 'guarded'}"
                ),
                InlineKeyboardButton(
                    "⚡ Unrestricted Mode",
                    callback_data="toggle_autoallow:all"
                ),
            ],
            [
                InlineKeyboardButton("📊 System Status", callback_data="status_refresh"),
                InlineKeyboardButton("📂 Projects", callback_data="refresh_projects"),
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        text = (
            f"⚡ <b>GLOBAL AUTO-ALLOW (AUTOPILOT)</b>\n\n"
            f"<b>Current State:</b> {status_badge}\n"
            f"<b>Operating Mode:</b> <code>{mode.upper() if enabled else 'MANUAL'}</code>\n\n"
            f"<b>Behavior:</b>\n{desc}\n\n"
            f"<i>Tap below to toggle or use /autoallow [on|off|all]:</i>"
        )
        if query.message:
            try:
                await query.edit_message_text(text, parse_mode="HTML", reply_markup=reply_markup)
            except Exception:
                pass

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id if update.effective_chat else None
        if not self.security_manager.is_authorized(chat_id):
            return

        cdp_status = "✅ Connected to Antigravity IDE" if self.cdp_client.connected else "⚠️ Disconnected (Searching...)"
        pending_cnt = self.approval_manager.active_pending_count()

        gaa = self.policy_engine.get_global_auto_allow()
        gaa_enabled = gaa.get("enabled", False)
        gaa_mode = gaa.get("mode", "guarded")
        gaa_badge = (
            "🟢 ON (Guarded)" if (gaa_enabled and gaa_mode == "guarded") else (
                "⚡ ON (Unrestricted)" if (gaa_enabled and gaa_mode in ["all", "unrestricted"]) else "⚪ OFF (Manual)"
            )
        )

        status_text = (
            f"📊 <b>Antigravity Bridge v3.0 Status</b>\n\n"
            f"<b>CDP Target:</b> <code>{self.cdp_client.host}:{self.cdp_client.port}</code>\n"
            f"<b>Connection:</b> {cdp_status}\n"
            f"<b>Active Target:</b> <code>{self.cdp_client.active_target_title or 'N/A'}</code>\n"
            f"<b>Global Auto-Allow:</b> <code>{gaa_badge}</code>\n"
            f"<b>Pending Prompts:</b> <code>{pending_cnt}</code>\n"
        )
        keyboard = [
            [
                InlineKeyboardButton(
                    "🔴 Auto-Allow: Turn OFF" if gaa_enabled else "🟢 Auto-Allow: Turn ON",
                    callback_data=f"toggle_autoallow:{'off' if gaa_enabled else 'guarded'}"
                ),
                InlineKeyboardButton("📂 Projects", callback_data="refresh_projects"),
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        if update.message:
            await update.message.reply_text(status_text, parse_mode="HTML", reply_markup=reply_markup)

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
        projects = self.cdp_client.get_all_projects_info()

        if not args:
            if not projects:
                guide_text = (
                    "🎯 <b>Remote Agent Steering (/steer)</b>\n\n"
                    "⚠️ <i>No connected Antigravity IDE instances detected.</i>\n\n"
                    "<b>Usage:</b>\n"
                    "• <code>/steer &lt;instruction prompt&gt;</code>\n\n"
                    "<b>Examples:</b>\n"
                    "• <code>/steer optimize data loading function</code>\n"
                    "• <code>/steer add docstrings and run tests</code>"
                )
            else:
                lines = [
                    f"🎯 <b>Remote Agent Steering (/steer)</b>\n",
                    f"<b>Active Connected Projects ({len(projects)} Available):</b>"
                ]
                for idx, p in enumerate(projects, 1):
                    p_name = p.get("project_name") or p.get("title") or "Workspace"
                    port = p.get("port", 9333)
                    lines.append(f"\n<b>{idx}. {p_name}</b> (Port <code>{port}</code>)\n   👉 Target: <code>/steer {idx} &lt;prompt&gt;</code>")

                lines.append(
                    f"\n<b>How to Direct Instructions:</b>\n"
                    f"• <b>Target by Index:</b> <code>/steer 1 focus on frontend styles</code>\n"
                    f"• <b>Target by Name:</b> <code>/steer Suno run verification tests</code>\n"
                    f"• <b>Broadcast to All:</b> <code>/steer check test suite</code>"
                )
                guide_text = "\n".join(lines)

            if update.message:
                await update.message.reply_text(guide_text, parse_mode="HTML")
            return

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
        projects = self.cdp_client.get_all_projects_info()

        if not args:
            if not projects:
                guide_text = (
                    "💻 <b>Remote Terminal Command Dispatcher (/exec)</b>\n\n"
                    "⚠️ <i>No connected Antigravity IDE instances detected.</i>\n\n"
                    "Commands will execute in the default project workspace directory.\n\n"
                    "<b>Usage:</b>\n"
                    "• <code>/exec &lt;cmd&gt;</code>\n\n"
                    "<b>Examples:</b>\n"
                    "• <code>/exec git status</code>\n"
                    "• <code>/exec pytest -v</code>\n"
                    "• <code>/exec dir</code>"
                )
            else:
                lines = [
                    f"💻 <b>Remote Terminal Command Dispatcher (/exec)</b>\n",
                    f"<b>Active Connected Projects ({len(projects)} Available):</b>"
                ]
                for idx, p in enumerate(projects, 1):
                    p_name = p.get("project_name") or p.get("title") or "Workspace"
                    port = p.get("port", 9333)
                    p_path = p.get("workspace_path") or self.cdp_client.resolve_workspace_path(p_name, port) or "Active Workspace"
                    status = "🟢 Connected" if p.get("connected") else "🔴 Disconnected"

                    lines.append(
                        f"\n<b>{idx}. {p_name}</b> (Port <code>{port}</code>) {status}\n"
                        f"   📁 <code>{p_path}</code>\n"
                        f"   👉 Target: <code>/exec {idx} &lt;cmd&gt;</code>"
                    )

                lines.append(
                    f"\n<b>How to Direct Commands:</b>\n"
                    f"• <b>Target by Index:</b> <code>/exec 1 git status</code>\n"
                    f"• <b>Target by Name:</b> <code>/exec Suno git log -n 3</code>\n"
                    f"• <b>Target Active:</b> <code>/exec git status</code> (runs on project #1)"
                )
                guide_text = "\n".join(lines)

            if update.message:
                await update.message.reply_text(guide_text, parse_mode="HTML")
            return

        target_filter = None
        cmd_words = args

        first_arg = args[0].strip()
        if len(args) > 1:
            if first_arg.isdigit():
                idx = int(first_arg)
                if 1 <= idx <= len(projects):
                    target_filter = str(idx)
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

        # High-Risk Gating Sentinel: Gate destructive remote commands behind explicit interactive approval
        if risk_level.value == "HIGH":
            simulated_msg = {
                "id": int(time.time() * 1000) % 100000,
                "method": "Antigravity.RemoteExecutionApproval",
                "params": {
                    "command": cmd,
                    "cwd": "Remote Terminal",
                }
            }
            details = self.cdp_client.parse_event_details(simulated_msg)
            details["is_remote_exec"] = True
            details["raw_cmd"] = cmd
            details["target_filter"] = target_filter
            details["event_type"] = "🚨 High-Risk Remote Execution Request"
            details["context_details"] = (
                f"<b>Remote Command:</b> <code>{html.escape(cmd)}</code>\n"
                f"<b>Target:</b> <code>{html.escape(target_filter or 'All Projects')}</code>\n"
                f"<b>Warning:</b> This command was flagged as <b>HIGH RISK</b> and requires explicit confirmation."
            )
            await self.send_approval_prompt(simulated_msg, details)
            if update.message:
                await update.message.reply_text("🚨 <b>High-Risk Command Gated!</b>\nA confirmation challenge has been dispatched above.", parse_mode="HTML")
            return

        # Execute remote command via CDP & host OS shell in target workspace
        await self.cdp_client.send_remote_command(cmd, target_filter=target_filter)
        success, output, p_name, cwd, port = await self.cdp_client.execute_shell_command(cmd, target_filter=target_filter)

        if update.message:
            target_str = f" to <b>{html.escape(target_filter)}</b>" if target_filter else ""
            status_header = "✅ <b>Command Succeeded</b>" if success else "❌ <b>Command Failed</b>"
            out_clean = output if output else "[Command finished with no output]"
            out_formatted = safe_truncate_html(out_clean, max_length=3000)

            reply_msg = (
                f"💻 <b>Remote Command Executed</b>{target_str}\n"
                f"<b>Status:</b> {status_header}\n"
                f"<b>Project:</b> <b>{html.escape(p_name)}</b> (Port <code>{port}</code>)\n"
                f"<b>Directory:</b> <code>{html.escape(cwd)}</code>\n"
                f"<b>Command:</b> <code>$ {html.escape(cmd)}</code>\n"
                f"{badge}\n\n"
                f"<pre><code>{html.escape(out_formatted)}</code></pre>"
            )
            await update.message.reply_text(reply_msg, parse_mode="HTML")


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
