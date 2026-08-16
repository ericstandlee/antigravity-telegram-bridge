"""
Approval State & TTL Manager for Antigravity Telegram Bridge
=============================================================
Manages pending authorization prompts, tracks state transitions,
enforces expiration TTLs, and handles custom feedback payload mapping.
"""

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
        if not self.ttl_seconds or self.ttl_seconds <= 0:
            return False
        return (time.time() - self.created_at) > self.ttl_seconds

    @property
    def remaining_ttl(self) -> int:
        if not self.ttl_seconds or self.ttl_seconds <= 0:
            return 999999
        remaining = int(self.ttl_seconds - (time.time() - self.created_at))
        return max(0, remaining)


class ApprovalManager:
    """In-memory state engine for tracking and expiring approval requests."""

    def __init__(self, default_ttl_seconds: int = 0):
        self.default_ttl = default_ttl_seconds
        self.pending_approvals: Dict[str, PendingApproval] = {}

    def create_approval(self, msg: Dict[str, Any], details: Dict[str, Any], ttl_seconds: Optional[int] = None) -> PendingApproval:
        """Register a new pending approval event."""
        event_id = str(uuid.uuid4())[:8]
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        approval = PendingApproval(event_id=event_id, msg=msg, details=details, ttl_seconds=ttl)
        self.pending_approvals[event_id] = approval
        logger.info(f"Registered pending approval [ID: {event_id}] (TTL: {ttl}s)")
        return approval

    def get_approval(self, event_id: str) -> Optional[PendingApproval]:
        """Retrieve approval item and evaluate expiration status."""
        approval = self.pending_approvals.get(event_id)
        if not approval:
            return None

        if approval.is_expired:
            approval.status = ApprovalStatus.EXPIRED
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
        logger.info(f"Resolved approval [ID: {event_id}] -> {approval.status.value} (Feedback: {feedback}, Option: {selected_option})")
        return approval

    def clean_expired(self) -> List[PendingApproval]:
        """Scan and transition expired items, returning list of newly expired approvals."""
        expired_items = []
        for approval in list(self.pending_approvals.values()):
            if approval.is_expired:
                approval.status = ApprovalStatus.EXPIRED
                expired_items.append(approval)
        return expired_items

    def active_pending_count(self) -> int:
        """Return count of unexpired, pending approvals."""
        return sum(1 for a in self.pending_approvals.values() if a.status == ApprovalStatus.PENDING and not a.is_expired)

    def clear_all(self):
        """Clear all pending approval items."""
        count = len(self.pending_approvals)
        self.pending_approvals.clear()
        logger.info(f"Cleared {count} approval entries.")
