"""Turns findings into a plain-text alert."""

from __future__ import annotations

from .costs import Spike
from .idle import IdleResource

_LABELS = {
    "ebs-volume": "Unattached EBS volumes",
    "elastic-ip": "Elastic IPs not in use",
    "stopped-instance": "Stopped EC2 instances still holding volumes",
}


def build_subject(account_id: str, spike: Spike | None, idle: list[IdleResource]) -> str:
    parts = []
    if spike:
        parts.append(f"spend up ${spike.increase:.2f}")
    if idle:
        parts.append(f"{len(idle)} idle resource(s)")
    summary = ", ".join(parts) if parts else "no findings"
    # SNS subjects must be under 100 characters.
    return f"AWS Cost Guardrail ({account_id}): {summary}"[:99]


def build_message(
    account_id: str,
    spike: Spike | None,
    idle: list[IdleResource],
    cost_note: str | None = None,
) -> str:
    lines = [f"AWS Cost Guardrail report for account {account_id}", ""]

    if cost_note:
        lines += [f"Spend spike: not checked. {cost_note}", ""]
    elif spike:
        pct = "from $0" if spike.percent is None else f"{spike.percent:.1f}%"
        lines += [
            "Spend spike",
            f"  {spike.day.isoformat()}: ${spike.amount:.2f}  "
            f"(previous day {spike.previous_day.isoformat()}: ${spike.previous_amount:.2f})",
            f"  Increase: ${spike.increase:.2f} ({pct})",
        ]
        if spike.top_services:
            lines.append("  Largest increases by service:")
            lines += [f"    {svc}: +${amt:.2f}" for svc, amt in spike.top_services]
        lines.append("")
    else:
        lines += ["Spend spike: none found", ""]

    if idle:
        for kind, label in _LABELS.items():
            items = [r for r in idle if r.kind == kind]
            if not items:
                continue
            lines.append(f"{label} ({len(items)})")
            lines += [f"  [{r.region}] {r.resource_id}: {r.detail}" for r in items]
            lines.append("")
    else:
        lines += ["Idle resources: none found", ""]

    lines.append("Cost Explorer data can lag by up to 24 hours.")
    return "\n".join(lines)
