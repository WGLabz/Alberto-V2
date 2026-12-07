"""Synchronous pre-DB / pre-LLM SecretScrubber (P1-M1-02)."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

REDACTED_SECRET = "[REDACTED_SECRET]"  # noqa: S105

_PATTERN_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "pem_private_key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
    ),
    (
        "openai_or_anthropic_key",
        re.compile(r"\bsk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_-]{16,}\b"),
    ),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    (
        "jwt_token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    ),
    ("url_basic_auth", re.compile(r"https?://[^\s:/@]+:[^\s/@]+@[^\s/]+")),
    (
        "env_secret_assignment",
        re.compile(
            r"(?im)^(\s*[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY)\s*=\s*)([^\s#\"']+|\"[^\"]*\"|'[^']*')"
        ),
    ),
)

_CONTEXT_HIGH_ENTROPY_RE = re.compile(
    r"(?i)(\b(?:bearer|token|secret|api[_-]?key|passwd|password|auth)\b\s*[:=]?\s*)([A-Za-z0-9+/=_-]{24,})"
)


def shannon_entropy(text: str) -> float:
    """Compute Shannon entropy in bits/char."""
    if not text:
        return 0.0
    counts = Counter(text)
    length = len(text)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


@dataclass(frozen=True)
class ScrubResult:
    scrubbed_text: str
    findings: tuple[str, ...]
    blocked_entirely: bool

    @property
    def had_secrets(self) -> bool:
        return bool(self.findings)


class SecretScrubber:
    """Deterministic synchronous secret detector & redactor before any persistence or LLM call."""

    def __init__(self, *, entropy_threshold: float = 4.3) -> None:
        self._entropy_threshold = entropy_threshold

    def scrub(self, text: str) -> ScrubResult:
        if not text:
            return ScrubResult(scrubbed_text="", findings=(), blocked_entirely=False)

        findings: list[str] = []
        working = text

        for rule_name, pattern in _PATTERN_RULES:
            if rule_name == "env_secret_assignment":
                def _env_repl(match: re.Match[str], rn: str = rule_name) -> str:
                    findings.append(rn)
                    return f"{match.group(1)}{REDACTED_SECRET}"

                working = pattern.sub(_env_repl, working)
            else:
                def _std_repl(_match: re.Match[str], rn: str = rule_name) -> str:
                    findings.append(rn)
                    return REDACTED_SECRET

                working = pattern.sub(_std_repl, working)

        def _entropy_repl(match: re.Match[str]) -> str:
            candidate = match.group(2)
            if candidate == REDACTED_SECRET:
                return match.group(0)
            if shannon_entropy(candidate) > self._entropy_threshold:
                findings.append("high_entropy_credential")
                return f"{match.group(1)}{REDACTED_SECRET}"
            return match.group(0)

        working = _CONTEXT_HIGH_ENTROPY_RE.sub(_entropy_repl, working)

        # If >60% of non-whitespace content was secret material, mark as pure credential paste
        remaining_alpha = re.sub(r"\[REDACTED_SECRET\]|\s+", "", working)
        blocked_entirely = bool(findings) and len(remaining_alpha) < 12
        return ScrubResult(
            scrubbed_text=working,
            findings=tuple(dict.fromkeys(findings)),
            blocked_entirely=blocked_entirely,
        )
