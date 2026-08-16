"""
Security & Redaction Engine for Antigravity Telegram Bridge
============================================================
Provides secret redaction for terminal commands, file paths, and logs,
as well as user/chat authorization verification middleware.
"""

import re
import logging
from typing import Optional, List, Pattern

logger = logging.getLogger("AntigravityBridge.Security")


class SecretRedactor:
    """Scans and redacts sensitive information such as API keys, tokens, and passwords."""

    DEFAULT_PATTERNS: List[tuple[str, Pattern]] = [
        # Telegram Bot Token (e.g. 123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ)
        ("telegram_token", re.compile(r"\b[0-9]{8,12}:[a-zA-Z0-9_-]{30,50}\b")),
        # OpenAI / Anthropic / Generic API Keys (e.g. sk-..., gcp-..., etc.)
        ("api_key", re.compile(r"\bsk-[a-zA-Z0-9]{20,}\b", re.IGNORECASE)),
        ("generic_key", re.compile(r"(?:api[_-]?key|access[_-]?token|secret[_-]?key)\s*[:=]\s*['\"]?([a-zA-Z0-9_\-]{16,})['\"]?", re.IGNORECASE)),
        # Bearer Tokens
        ("bearer_token", re.compile(r"Bearer\s+([a-zA-Z0-9_\-\.=]{16,})", re.IGNORECASE)),
        # Private Keys & Certificates
        ("private_key", re.compile(r"-----BEGIN [A-Z0-9\s_-]+KEY-----[\s\S]*?-----END [A-Z0-9\s_-]+KEY-----", re.IGNORECASE)),
        # Passwords in URLs or flags
        ("password_flag", re.compile(r"(?:--password|-p|password=)\s*(?:'[^']+'|\"[^\"]+\"|\S+)", re.IGNORECASE)),
        # Google Cloud / Gemini API Keys
        ("gemini_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
        # GitHub Personal Access Tokens
        ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[a-zA-Z0-9]{36,}\b|\bgithub_pat_[a-zA-Z0-9_]{82}\b")),
        # AWS Access Keys
        ("aws_key", re.compile(r"\b(?:AKIA|ABIA|ACCA|ASIA)[0-9A-Z]{16}\b")),
        # Slack Tokens
        ("slack_token", re.compile(r"\bxox[baprs]-[0-9a-zA-Z]{10,48}\b")),
    ]

    def __init__(self, custom_patterns: Optional[List[tuple[str, Pattern]]] = None):
        self.patterns = self.DEFAULT_PATTERNS.copy()
        if custom_patterns:
            self.patterns.extend(custom_patterns)

    def sanitize(self, text: str) -> str:
        """Scan input string and replace any discovered sensitive patterns with redaction placeholder."""
        if not text or not isinstance(text, str):
            return text

        sanitized = text
        for label, pattern in self.patterns:
            def replacer(match):
                full_str = match.group(0)
                # Keep first 2 and last 2 chars if reasonably long
                if len(full_str) > 8:
                    masked = f"{full_str[:2]}...{full_str[-2:]}"
                else:
                    masked = "***"
                return f"[REDACTED_{label.upper()}:{masked}]"

            sanitized = pattern.sub(replacer, sanitized)

        return sanitized


class SecurityManager:
    """Authorization manager to restrict access to allowed Telegram Chat IDs."""

    def __init__(self, allowed_chat_id: Optional[str] = None):
        self.allowed_chat_id = str(allowed_chat_id).strip() if allowed_chat_id else ""

    def is_authorized(self, chat_id: Optional[int | str]) -> bool:
        """Verify whether incoming request Chat ID is authorized."""
        if not self.allowed_chat_id:
            # If no chat ID restricted, permit with warning
            logger.warning("TELEGRAM_CHAT_ID is not set! Allowing request by default.")
            return True

        if chat_id is None:
            return False

        str_id = str(chat_id).strip()
        authorized = (str_id == self.allowed_chat_id)
        if not authorized:
            logger.warning(f"Unauthorized access attempt blocked from Chat ID: {str_id}")
        return authorized
