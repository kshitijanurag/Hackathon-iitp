"""PII leakage prevention: redacts sensitive personal & financial data across logs, LLM inputs, and voice."""

import re

_PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Bearer / API tokens
    (re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    # Card numbers (13-19 digits, optionally space/dash separated)
    (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[REDACTED_CARD]"),
    # Aadhaar (12 digits, 4-4-4)
    (re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"), "[REDACTED_ID]"),
    # Indian PAN (5 letters, 4 digits, 1 letter)
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[REDACTED_PAN]"),
    # UPI IDs (e.g. name@okicici, 9876543210@ybl)
    (re.compile(r"\b[A-Za-z0-9._-]{2,}@[a-zA-Z]{2,}\b"), "[REDACTED_UPI]"),
    # Email addresses
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    # OTP / verification codes (4-8 digits near OTP/code/pin keywords)
    (
        re.compile(r"(?i)\b(otp|code|pin|cvv|password|passcode)\s*(?:is|:|=)?\s*(\d{3,8})\b"),
        r"\1 [REDACTED_CODE]",
    ),
    # Phone numbers (+91 / 10-digit mobile)
    (re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)"), "[REDACTED_PHONE]"),
]


class PIIGuard:
    """Scrubs personal, financial, and credential data before logging, broadcasting, or speaking."""

    @staticmethod
    def redact(text: str) -> str:
        """Return text with detected PII replaced by safe placeholders."""
        if not text:
            return text
        sanitized = text
        for pattern, replacement in _PII_PATTERNS:
            sanitized = pattern.sub(replacement, sanitized)
        return sanitized

    @staticmethod
    def redact_list(items: list[str]) -> list[str]:
        return [PIIGuard.redact(item) for item in items]
