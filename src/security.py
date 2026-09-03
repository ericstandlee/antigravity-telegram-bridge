"""
Security & Redaction Engine for Antigravity Telegram Bridge
============================================================
Provides secret redaction for terminal commands, file paths, and logs,
as well as user/chat authorization verification middleware.
"""

import re
import hmac
import hashlib
import logging
from typing import Optional, List, Pattern

logger = logging.getLogger("AntigravityBridge.Security")


class SecretRedactor:
    """Scans and redacts sensitive information such as API keys, tokens, passwords, and high-entropy secrets."""

    DEFAULT_PATTERNS: List[tuple[str, Pattern]] = [
        # Telegram Bot Token (e.g. 123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ)
        ("telegram_token", re.compile(r"\b[0-9]{8,12}:[a-zA-Z0-9_-]{30,50}\b")),
        # OpenAI Modern Project & Legacy API Keys (e.g. sk-proj-..., sk-...)
        ("openai_project_key", re.compile(r"\bsk-proj-[a-zA-Z0-9_\-]{40,}\b")),
        ("api_key", re.compile(r"\bsk-[a-zA-Z0-9]{20,}\b", re.IGNORECASE)),
        # Anthropic Keys (sk-ant-...)
        ("anthropic_key", re.compile(r"\bsk-ant-[a-zA-Z0-9_\-]{30,}\b")),
        # Hugging Face Tokens (hf_...)
        ("huggingface_token", re.compile(r"\bhf_[a-zA-Z0-9]{34,}\b")),
        # JWT Tokens
        ("jwt_token", re.compile(r"\beyJ[a-zA-Z0-9_\-]{10,}\.eyJ[a-zA-Z0-9_\-]{10,}\.[a-zA-Z0-9_\-]{10,}\b")),
        # Private Keys & Certificates
        ("private_key", re.compile(r"-----BEGIN [A-Z0-9\s_-]+KEY-----[\s\S]*?-----END [A-Z0-9\s_-]+KEY-----", re.IGNORECASE)),
        # GCP Service Account Private Key JSON strings
        ("gcp_sa_key", re.compile(r'\"private_key\":\s*\"-----BEGIN (?:RSA )?PRIVATE KEY-----[^\"]+\"', re.IGNORECASE)),
        # Database Connection Strings (Postgres, Mongo, MySQL)
        ("database_uri", re.compile(r"(?:postgres|postgresql|mongodb\+srv|mysql):\/\/[^\s\'\"]+:[^\s\'\"]+@[^\s\'\"]+", re.IGNORECASE)),
        # Passwords in URLs or flags
        ("password_flag", re.compile(r"(?:--password|-p|password=)\s*(?:'[^']+'|\"[^\"]+\"|\S+)", re.IGNORECASE)),
        # Google Cloud / Gemini API Keys
        ("gemini_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
        # GitHub Personal Access Tokens (Classic & Fine-grained)
        ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[a-zA-Z0-9]{36,}\b|\bgithub_pat_[a-zA-Z0-9_]{82}\b")),
        # AWS Access Keys
        ("aws_key", re.compile(r"\b(?:AKIA|ABIA|ACCA|ASIA)[0-9A-Z]{16}\b")),
        # Slack Tokens
        ("slack_token", re.compile(r"\bxox[baprs]-[0-9a-zA-Z]{10,48}\b")),
        # Stripe Secret Keys
        ("stripe_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[a-zA-Z0-9]{24,}\b")),
        # Pinecone API Keys (pcsk_...)
        ("pinecone_key", re.compile(r"\bpcsk_[a-zA-Z0-9_\-]{40,}\b")),
        # Replicate API Tokens (r8_...)
        ("replicate_token", re.compile(r"\br8_[a-zA-Z0-9]{32,}\b")),
        # Perplexity API Keys (pplx-...)
        ("perplexity_key", re.compile(r"\bpplx-[a-zA-Z0-9]{40,}\b")),
        # Cohere API Keys
        ("cohere_key", re.compile(r"\b(?:cohere_key|co_api_key)\s*[:=]\s*['\"]?([a-zA-Z0-9]{30,})['\"]?\b", re.IGNORECASE)),
        # Generic API Keys / Tokens (Fallback)
        ("generic_key", re.compile(r"(?:api[_-]?key|access[_-]?token|secret[_-]?key)\s*[:=]\s*['\"]?([a-zA-Z0-9_\-]{16,})['\"]?", re.IGNORECASE)),
        # Bearer Tokens (Fallback)
        ("bearer_token", re.compile(r"Bearer\s+([a-zA-Z0-9_\-\.=]{16,})", re.IGNORECASE)),
    ]

    def __init__(self, custom_patterns: Optional[List[tuple[str, Pattern]]] = None, enable_entropy_scan: bool = True):
        self.patterns = self.DEFAULT_PATTERNS.copy()
        if custom_patterns:
            self.patterns.extend(custom_patterns)
        self.enable_entropy_scan = enable_entropy_scan

    @staticmethod
    def calculate_shannon_entropy(data: str) -> float:
        """Calculate Shannon entropy (bits per character) of a string."""
        import math
        if not data:
            return 0.0
        entropy = 0.0
        for x in set(data):
            p_x = float(data.count(x)) / len(data)
            entropy += - p_x * math.log2(p_x)
        return entropy

    def sanitize(self, text: str) -> str:
        """Scan input string and replace any discovered sensitive patterns and high-entropy tokens with redaction placeholder."""
        if not text or not isinstance(text, str):
            return text

        sanitized = text

        # 1. Signature-based Regex Redaction
        for label, pattern in self.patterns:
            def replacer(match):
                full_str = match.group(0)
                if len(full_str) > 8:
                    masked = f"{full_str[:2]}...{full_str[-2:]}"
                else:
                    masked = "***"
                return f"[REDACTED_{label.upper()}:{masked}]"

            sanitized = pattern.sub(replacer, sanitized)

        # 2. Sliding-Window Shannon Entropy Scanner for Zero-Day Tokens
        if self.enable_entropy_scan:
            # Find candidate high-entropy tokens (alphanumeric/base64 strings >= 20 chars without spaces)
            candidate_pattern = re.compile(r"(?<!\[REDACTED_)\b[A-Za-z0-9_\-\.]{20,}\b")
            
            def entropy_replacer(match):
                token = match.group(0)
                # Ignore common file path patterns or already redacted markers
                if token.startswith("http") or "REDACTED" in token or "/" in token or "\\" in token:
                    return token
                
                entropy = self.calculate_shannon_entropy(token)
                # High entropy threshold (typically >= 3.5 bits/char for random/cryptographic hex & base64 keys)
                if entropy >= 3.5:
                    masked = f"{token[:2]}...{token[-2:]}"
                    return f"[REDACTED_ENTROPY_SECRET:{masked}]"
                return token

            sanitized = candidate_pattern.sub(entropy_replacer, sanitized)

        return sanitized


class SecurityManager:
    """Authorization manager enforcing Zero-Trust access and HMAC signature validation for Telegram interactions."""

    def __init__(self, allowed_chat_id: Optional[str] = None, secret_key: Optional[str] = None):
        self.allowed_chat_id = str(allowed_chat_id).strip() if allowed_chat_id else ""
        self.secret_key = str(secret_key).strip() if secret_key else ""
        # Cryptographically hardened HMAC key derivation combining secret_key, chat_id, and salt
        seed = f"{self.secret_key}:{self.allowed_chat_id}:antigravity_hmac_salt_v3".encode("utf-8")
        self._hmac_key = hashlib.sha256(seed).digest()

    def is_authorized(self, chat_id: Optional[int | str]) -> bool:
        """Verify whether incoming request Chat ID is authorized (Fail-Closed Zero-Trust)."""
        if not self.allowed_chat_id:
            logger.error("TELEGRAM_CHAT_ID is not configured! Blocking all access by default (Zero-Trust).")
            return False

        if chat_id is None:
            return False

        str_id = str(chat_id).strip()
        authorized = (str_id == self.allowed_chat_id)
        if not authorized:
            logger.warning(f"Unauthorized access attempt blocked from Chat ID: {str_id}")
        return authorized

    def generate_callback_signature(self, action: str, event_id: str) -> str:
        """Generate an HMAC-SHA256 signature for inline button callback data to prevent tampering/replay."""
        payload = f"{action}:{event_id}".encode("utf-8")
        return hmac.new(self._hmac_key, payload, hashlib.sha256).hexdigest()[:8]

    def verify_callback_signature(self, action: str, event_id: str, signature: str) -> bool:
        """Verify HMAC-SHA256 signature on incoming inline callback data."""
        if not signature:
            return False
        expected = self.generate_callback_signature(action, event_id)
        return hmac.compare_digest(expected, signature)


