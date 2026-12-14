"""Reads daily spend from Cost Explorer and flags day-over-day spikes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any


@dataclass(frozen=True)
class DailyCost:
    day: date
    total: float
    by_service: dict[str, float]


@dataclass(frozen=True)
class Spike:
    day: date
    previous_day: date
    amount: float
    previous_amount: float
    increase: float
    percent: float | None  # None when the previous day was $0
    top_services: list[tuple[str, float]]  # (service, increase in USD), largest first


def fetch_daily_costs(ce_client: Any, today: date, days: int = 3) -> list[DailyCost]:
    """Returns complete days only, oldest first. Today is excluded because it is partial."""
    start = today - timedelta(days=days)
    results: list[dict[str, Any]] = []
    kwargs: dict[str, Any] = {
        "TimePeriod": {"Start": start.isoformat(), "End": today.isoformat()},
        "Granularity": "DAILY",
        "Metrics": ["UnblendedCost"],
        "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}],
    }
    while True:
        resp = ce_client.get_cost_and_usage(**kwargs)
        results.extend(resp.get("ResultsByTime", []))
        token = resp.get("NextPageToken")
        if not token:
            break
        kwargs["NextPageToken"] = token

    merged: dict[date, dict[str, float]] = {}
    for period in results:
        day = date.fromisoformat(period["TimePeriod"]["Start"])
        services = merged.setdefault(day, {})
        for group in period.get("Groups", []):
            name = group["Keys"][0]
            amount = float(group["Metrics"]["UnblendedCost"]["Amount"])
            services[name] = services.get(name, 0.0) + amount

    return [
        DailyCost(day=d, total=round(sum(s.values()), 4), by_service=s)
        for d, s in sorted(merged.items())
    ]


def find_spike(costs: list[DailyCost], spike_percent: float, spike_min_usd: float) -> Spike | None:
    """Compares the last complete day with the day before it."""
    if len(costs) < 2:
        return None
    prev, last = costs[-2], costs[-1]
    increase = last.total - prev.total
    if increase < spike_min_usd:
        return None
    percent = None if prev.total == 0 else increase / prev.total * 100
    if percent is not None and percent < spike_percent:
        return None

    deltas = {
        svc: last.by_service.get(svc, 0.0) - prev.by_service.get(svc, 0.0)
        for svc in set(last.by_service) | set(prev.by_service)
    }
    top = sorted(((s, round(d, 2)) for s, d in deltas.items() if d > 0), key=lambda x: -x[1])[:5]
    return Spike(
        day=last.day,
        previous_day=prev.day,
        amount=round(last.total, 2),
        previous_amount=round(prev.total, 2),
        increase=round(increase, 2),
        percent=None if percent is None else round(percent, 1),
        top_services=top,
    )
