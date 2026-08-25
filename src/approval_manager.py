import os
import json
import time
import uuid
import logging
from enum import Enum
from typing import Dict, Any, Optional, List
from datetime import datetime

logger = logging.getLogger("AntigravityBridge.ApprovalManager")


class ApprovalStatus(Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"


class PendingApproval:
    def __init__(self, event_id: str, msg: Dict[str, Any], details: Dict[str, Any], ttl_seconds: int = 0):
        self.event_id = event_id
        self.msg = msg
        self.details = details
        self.cdp_id = msg.get("id")
        self.created_at = time.time()
        self.ttl_seconds = ttl_seconds
        self.status = ApprovalStatus.PENDING
        self.feedback: Optional[str] = None
        self.selected_option: Optional[Dict[str, Any]] = None
        self.telegram_message_id: Optional[int] = None

    @property
    def is_expired(self) -> bool:
        if self.status != ApprovalStatus.PENDING:
            return False
        # 0 or negative TTL means infinite (never times out)
        if not self.ttl_seconds or self.ttl_seconds <= 0:
            return False
        return (time.time() - self.created_at) > self.ttl_seconds

    @property
    def remaining_ttl(self) -> int:
        if not self.ttl_seconds or self.ttl_seconds <= 0:
            return 999999
        remaining = int(self.ttl_seconds - (time.time() - self.created_at))
        return max(0, remaining)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "msg": self.msg,
            "details": self.details,
            "cdp_id": self.cdp_id,
            "created_at": self.created_at,
            "ttl_seconds": self.ttl_seconds,
            "status": self.status.value,
            "feedback": self.feedback,
            "selected_option": self.selected_option,
            "telegram_message_id": self.telegram_message_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PendingApproval":
        app = cls(
            event_id=data.get("event_id", ""),
            msg=data.get("msg", {}),
            details=data.get("details", {}),
            ttl_seconds=data.get("ttl_seconds", 0),
        )
        app.cdp_id = data.get("cdp_id")
        app.created_at = data.get("created_at", time.time())
        status_val = data.get("status", "PENDING")
        try:
            app.status = ApprovalStatus(status_val)
        except ValueError:
            app.status = ApprovalStatus.PENDING
        app.feedback = data.get("feedback")
        app.selected_option = data.get("selected_option")
        app.telegram_message_id = data.get("telegram_message_id")
        return app


class ApprovalManager:
    """State engine for tracking and persisting approval requests across restarts with infinite TTL support."""

    def __init__(self, default_ttl_seconds: int = 0, state_file: Optional[str] = None):
        self.default_ttl = default_ttl_seconds
        self.state_file = state_file or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".approvals.json")
        self.pending_approvals: Dict[str, PendingApproval] = {}
        self._load_state()

    def _load_state(self):
        """Restore pending approvals from disk so prompts survive restarts and never time out unexpectedly."""
        if not self.state_file or not os.path.exists(self.state_file):
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for eid, item_data in data.items():
                    app = PendingApproval.from_dict(item_data)
                    # Keep pending items that have not expired
                    if not app.is_expired:
                        self.pending_approvals[eid] = app
                logger.info(f"Loaded {len(self.pending_approvals)} pending approvals from persistent state: {self.state_file}")
        except Exception as e:
            logger.warning(f"Could not load approvals state from {self.state_file}: {e}")

    def _save_state(self):
        """Save pending approvals to disk."""
        if not self.state_file:
            return
        try:
            # Keep active pending approvals and recently resolved ones
            data = {eid: app.to_dict() for eid, app in self.pending_approvals.items()}
            temp_file = f"{self.state_file}.tmp"
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(temp_file, self.state_file)
        except Exception as e:
            logger.warning(f"Could not save approvals state to {self.state_file}: {e}")

    def create_approval(self, msg: Dict[str, Any], details: Dict[str, Any], ttl_seconds: Optional[int] = None) -> PendingApproval:
        """Register a new pending approval event."""
        event_id = str(uuid.uuid4())[:8]
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        approval = PendingApproval(event_id=event_id, msg=msg, details=details, ttl_seconds=ttl)
        self.pending_approvals[event_id] = approval
        self._save_state()
        ttl_label = f"{ttl}s" if ttl > 0 else "Infinite (Never Expires)"
        logger.info(f"Registered pending approval [ID: {event_id}] (TTL: {ttl_label})")
        return approval

    def get_approval(self, event_id: str) -> Optional[PendingApproval]:
        """Retrieve approval item and evaluate expiration status."""
        approval = self.pending_approvals.get(event_id)
        if not approval:
            # Attempt re-loading from disk in case another process/instance registered it
            self._load_state()
            approval = self.pending_approvals.get(event_id)
            if not approval:
                return None

        if approval.is_expired:
            approval.status = ApprovalStatus.EXPIRED
            self._save_state()
            logger.info(f"Pending approval [ID: {event_id}] has expired.")

        return approval

    def resolve_approval(self, event_id: str, approved: bool, feedback: Optional[str] = None, selected_option: Optional[Dict[str, Any]] = None) -> Optional[PendingApproval]:
        """Resolve a pending approval with decision and optional user feedback or selected option."""
        approval = self.get_approval(event_id)
        if not approval:
            return None

        if approval.status != ApprovalStatus.PENDING:
            logger.warning(f"Attempted to resolve non-pending approval [ID: {event_id}, Status: {approval.status.value}]")
            return approval

        approval.status = ApprovalStatus.APPROVED if approved else ApprovalStatus.DENIED
        approval.feedback = feedback
        approval.selected_option = selected_option
        self._save_state()
        logger.info(f"Resolved approval [ID: {event_id}] -> {approval.status.value} (Feedback: {feedback}, Option: {selected_option})")
        return approval

    def clean_expired(self) -> List[PendingApproval]:
        """Scan and transition expired items, returning list of newly expired approvals."""
        expired_items = []
        for approval in list(self.pending_approvals.values()):
            if approval.is_expired:
                approval.status = ApprovalStatus.EXPIRED
                expired_items.append(approval)
        if expired_items:
            self._save_state()
        return expired_items

    def active_pending_count(self) -> int:
        """Return count of unexpired, pending approvals."""
        return sum(1 for a in self.pending_approvals.values() if a.status == ApprovalStatus.PENDING and not a.is_expired)

    def clear_all(self):
        """Clear all pending approval items."""
        count = len(self.pending_approvals)
        self.pending_approvals.clear()
        self._save_state()
        logger.info(f"Cleared {count} approval entries.")

