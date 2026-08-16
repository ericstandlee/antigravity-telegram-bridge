"""
AI Command Risk Assessment Engine for Antigravity Telegram Bridge v3.0
=======================================================================
Evaluates requested agent commands and tool calls against security heuristics,
assigning risk levels (HIGH, MEDIUM, LOW) and safety context badges.
"""

import re
import logging
from enum import Enum
from typing import Dict, Any, Tuple

logger = logging.getLogger("AntigravityBridge.RiskEngine")


class RiskLevel(Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class RiskEngine:
    """Evaluates security risk of shell commands, file modifications, and agent actions."""

    HIGH_RISK_PATTERNS = [
        # Destructive File System Operations
        (re.compile(r"\b(?:rm|del|unlink|rd|rmdir)\s+-[rf]{1,2}\b", re.IGNORECASE), "Recursive file/directory deletion"),
        (re.compile(r"\b(?:format|mkfs|dd|fdisk)\b", re.IGNORECASE), "Low-level disk format/write operation"),
        # Database Operations
        (re.compile(r"\b(?:DROP|TRUNCATE)\s+(?:TABLE|DATABASE|SCHEMA|VIEW)\b", re.IGNORECASE), "Destructive database schema operation"),
        (re.compile(r"\bDELETE\s+FROM\b(?![\s\S]*\bWHERE\b)", re.IGNORECASE), "Unbounded database delete without WHERE clause"),
        # Git Destructive Commands
        (re.compile(r"\bgit\s+(?:push\s+.*--force|reset\s+--hard|clean\s+-f)\b", re.IGNORECASE), "Forceful git history rewrite or untracked file purge"),
        # System & Permission Modifiers
        (re.compile(r"\b(?:chmod\s+777|chown\s+root|sudo\s+su|netsh|iptables)\b", re.IGNORECASE), "Elevated permission modification or network change"),
        # Secrets / Environment Purge
        (re.compile(r"\b(?:cat|type|get-content)\s+.*(?:\.env|\.pem|id_rsa|credentials)\b", re.IGNORECASE), "Reading sensitive credentials/secret file"),
    ]

    MEDIUM_RISK_PATTERNS = [
        (re.compile(r"\b(?:pip|npm|yarn|cargo|go|nuget)\s+install\b", re.IGNORECASE), "Third-party package installation"),
        (re.compile(r"\b(?:git\s+commit|git\s+push|git\s+checkout)\b", re.IGNORECASE), "Repository state change or push"),
        (re.compile(r"\b(?:kill|taskkill|pkill)\b", re.IGNORECASE), "Terminating running system process"),
        (re.compile(r"\b(?:python|node|bash|powershell)\s+-[c|e]\b", re.IGNORECASE), "Inline script code execution"),
    ]

    def evaluate_command(self, command_str: str) -> Tuple[RiskLevel, str]:
        """Evaluate a shell command string and return risk level + justification."""
        if not command_str or not isinstance(command_str, str):
            return RiskLevel.LOW, "Standard operation."

        # Check High Risk Patterns
        for pattern, reason in self.HIGH_RISK_PATTERNS:
            if pattern.search(command_str):
                logger.warning(f"HIGH RISK command detected: '{command_str[:60]}' -> {reason}")
                return RiskLevel.HIGH, reason

        # Check Medium Risk Patterns
        for pattern, reason in self.MEDIUM_RISK_PATTERNS:
            if pattern.search(command_str):
                return RiskLevel.MEDIUM, reason

        return RiskLevel.LOW, "Standard low-risk command."

    def evaluate_event(self, event_details: Dict[str, Any]) -> Tuple[RiskLevel, str, str]:
        """Evaluate full event details dict and return (RiskLevel, BadgeHTML, Description)."""
        event_type = event_details.get("event_type", "")
        raw_cmd = event_details.get("raw_cmd", "")

        risk, reason = self.evaluate_command(raw_cmd)

        if risk == RiskLevel.HIGH:
            badge = "🔴 <b>HIGH RISK ACTION</b>"
        elif risk == RiskLevel.MEDIUM:
            badge = "🟡 <b>MEDIUM RISK ACTION</b>"
        else:
            badge = "🟢 <b>LOW RISK ACTION</b>"

        return risk, badge, reason
