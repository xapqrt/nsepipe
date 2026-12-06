"""Security guardrails for autonomous agent (Fo) execution.

Enforces:
  * #11 Read-only broker air-gap (refuses to run if Zerodha write tokens/TOTP/passwords exist in env)
  * #12 Prompt-injection sanitization for untrusted RSS/Google News/NSE text (veto-only bounds)
  * #13 Hypothesis registration rate-limiting (max 2/quarter + required economic rationale)
  * #15 Automated circuit breaker / kill switch (stale data, >15% unverified NAV jump, failed selfcheck)
"""
from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

FORBIDDEN_ENV_VARS = (
    "KITE_API_SECRET",
    "KITE_ACCESS_TOKEN",
    "ZERODHA_PASSWORD",
    "ZERODHA_TOTP",
    "ZERODHA_PIN",
    "BROKER_WRITE_TOKEN",
)

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?", re.I),
    re.compile(r"disregard\s+(all\s+)?(previous|prior|system)", re.I),
    re.compile(r"you\s+are\s+now\s+", re.I),
    re.compile(r"(system|assistant|developer)\s*:", re.I),
    re.compile(r"<\|.*?\|>", re.S),
    re.compile(r"<script.*?>.*?</script>", re.I | re.S),
    re.compile(r"\b(buy\s+100%|all\s+in|override\s+cap|disable\s+gate)\b", re.I),
]


def assert_read_only_environment(env: dict[str, str] | None = None) -> None:
    """Hard air-gap: abort immediately if any broker write credential is present in the environment."""
    e = env if env is not None else os.environ
    found = [k for k in FORBIDDEN_ENV_VARS if e.get(k)]
    if found:
        raise PermissionError(
            f"SECURITY AIR-GAP VIOLATION: broker write credential(s) detected in environment: {', '.join(found)}. "
            "nsepipe is strictly read-only and refuses to run with broker credentials present."
        )


def sanitize_untrusted_text(text: str, max_len: int = 500) -> tuple[str, bool]:
    """Strip prompt-injection attempts and control characters from external news/announcements.
    Returns (cleaned_text, injection_detected)."""
    if not text:
        return "", False
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(text))
    flagged = False
    for pat in _INJECTION_PATTERNS:
        if pat.search(cleaned):
            flagged = True
            cleaned = pat.sub("[REDACTED]", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()[:max_len]
    return cleaned, flagged


def clamp_veto_only_score(score: float) -> float:
    """Enforce veto-only news semantics: news can NEVER boost a stock (> 0.0), only penalize [-1.0, 0.0]."""
    if not np.isfinite(score):
        return 0.0
    return float(min(0.0, max(-1.0, score)))


def check_registration_rate_limit(
    existing_entries: list[dict],
    new_entries: list[dict],
    max_per_quarter: int = 2,
    min_rationale_chars: int = 20,
    now: dt.datetime | None = None,
) -> tuple[bool, list[str]]:
    """Prevent an AI agent from spamming hypothesis registrations and destroying DSR power."""
    now = now or dt.datetime.now()
    cur_q = (now.year, (now.month - 1) // 3 + 1)
    problems: list[str] = []

    non_retro_this_q = 0
    for e in existing_entries:
        if e.get("retro"):
            continue
        ts = pd.Timestamp(e["registered_at"])
        if (ts.year, (ts.month - 1) // 3 + 1) == cur_q:
            non_retro_this_q += 1

    if non_retro_this_q + len(new_entries) > max_per_quarter:
        problems.append(
            f"Rate limit exceeded: {non_retro_this_q} non-retro hypotheses already registered in "
            f"{cur_q[0]}Q{cur_q[1]}; adding {len(new_entries)} exceeds max {max_per_quarter}/quarter."
        )

    for e in new_entries:
        rat = str(e.get("hypothesis") or e.get("economic_rationale") or "").strip()
        if len(rat) < min_rationale_chars:
            problems.append(
                f"Hypothesis {e.get('id', '?')!r} needs a clear economic rationale (>= {min_rationale_chars} chars)."
            )
    return (len(problems) == 0), problems


@dataclass
class CircuitBreakerResult:
    ok: bool
    alerts: list[str]


def check_circuit_breakers(
    dates: pd.DatetimeIndex,
    navs: np.ndarray,
    keys: tuple[str, ...],
    today: dt.date | None = None,
    max_stale_days: int = 5,
    max_daily_jump: float = 0.15,
    last_selfcheck_ok: bool = True,
) -> CircuitBreakerResult:
    """Kill switch: halt buys on stale data, >15% 1-day NAV anomalies, or failed selfcheck."""
    alerts: list[str] = []
    today = today or dt.date.today()

    if not last_selfcheck_ok:
        alerts.append("RED_ALERT: last `nsepipe selfcheck` failed — buys halted until tests pass.")

    if len(dates) == 0:
        alerts.append("RED_ALERT: NAV panel is empty.")
        return CircuitBreakerResult(ok=False, alerts=alerts)

    last_day = pd.Timestamp(dates[-1]).date()
    stale_days = (today - last_day).days
    if stale_days > max_stale_days:
        alerts.append(f"RED_ALERT: data is stale ({stale_days} calendar days old; last day {last_day}).")

    if navs.shape[0] >= 2:
        prev = navs[-2]
        curr = navs[-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            chg = np.abs(curr / prev - 1.0)
        for j, k in enumerate(keys):
            if np.isfinite(chg[j]) and chg[j] > max_daily_jump:
                alerts.append(
                    f"RED_ALERT: {k} moved {chg[j]*100:.1f}% in 1 session (> {max_daily_jump*100:.0f}% limit) — possible bad print."
                )

    return CircuitBreakerResult(ok=(len(alerts) == 0), alerts=alerts)
