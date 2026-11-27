import logging
import re
import sys

from planmytravel.core.config import Settings

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]+"), r"\1[REDACTED]"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b"),
        "[REDACTED_JWT]",
    ),
    (re.compile(r"\b(?:gsk_|tvly-|sk-)[A-Za-z0-9._\-]{8,}\b"), "[REDACTED_KEY]"),
    (
        re.compile(
            r"(?i)\b(pmt_guest|pmt_csrf|authorization|cookie|set-cookie|"
            r"x-guest-session-id|x-csrf-token|api_key|apikey|secret_key|password|otp)"
            r"(\s*[=:]\s*)([^\s,;\"']+)"
        ),
        r"\1\2[REDACTED]",
    ),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
)


def redact_sensitive_text(text: str) -> str:
    """Redact credentials, JWTs, API keys, cookies, OTPs, and emails from log strings."""
    cleaned = text
    for pattern, replacement in _REDACTION_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


class SensitiveDataFilter(logging.Filter):
    """Logging filter that scrubs credentials and PII before records emit."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            scrubbed = redact_sensitive_text(rendered)
            if scrubbed != rendered:
                record.msg = scrubbed
                record.args = ()
        except Exception:
            pass
        return True


def configure_logging(settings: Settings) -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    handler.addFilter(SensitiveDataFilter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    # Keep noisy third-party loggers from drowning application logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("groq").setLevel(logging.WARNING)
