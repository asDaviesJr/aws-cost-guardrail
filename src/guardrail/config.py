"""Settings read from environment variables, with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = float(raw)
    if value < 0:
        raise ValueError(f"{name} must not be negative")
    return value


def _regions() -> list[str]:
    raw = os.environ.get("SCAN_REGIONS", "")
    regions = [r.strip() for r in raw.split(",") if r.strip()]
    if regions:
        return regions
    return [os.environ.get("AWS_REGION", "us-east-1")]


@dataclass(frozen=True)
class Config:
    # A spike needs both: yesterday at least this many percent above the day before...
    spike_percent: float = 50.0
    # ...and at least this many dollars above it, so tiny accounts do not alert on cents.
    spike_min_usd: float = 1.0
    scan_regions: list[str] = field(default_factory=lambda: ["us-east-1"])
    sns_topic_arn: str | None = None
    slack_webhook_param: str | None = None
    always_notify: bool = False

    @classmethod
    def from_env(cls) -> Config:
        return cls(
            spike_percent=_float("SPIKE_PERCENT", 50.0),
            spike_min_usd=_float("SPIKE_MIN_USD", 1.0),
            scan_regions=_regions(),
            sns_topic_arn=os.environ.get("SNS_TOPIC_ARN") or None,
            slack_webhook_param=os.environ.get("SLACK_WEBHOOK_PARAM") or None,
            always_notify=os.environ.get("ALWAYS_NOTIFY", "false").lower() == "true",
        )
