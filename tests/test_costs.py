from datetime import date

import boto3
from botocore.stub import ANY, Stubber

from guardrail.costs import DailyCost, fetch_daily_costs, find_spike


def day(d, total, **svc):
    return DailyCost(day=date.fromisoformat(d), total=total, by_service=svc or {"EC2": total})


def test_spike_found_when_percent_and_dollars_exceeded():
    costs = [
        day("2026-12-11", 2.0, EC2=1.5, S3=0.5),
        day("2026-12-12", 6.0, EC2=5.0, S3=0.5, RDS=0.5),
    ]
    spike = find_spike(costs, spike_percent=50, spike_min_usd=1)
    assert spike is not None
    assert spike.increase == 4.0
    assert spike.percent == 200.0
    assert spike.top_services == [("EC2", 3.5), ("RDS", 0.5)]


def test_no_spike_below_dollar_floor():
    costs = [day("2026-12-11", 0.10), day("2026-12-12", 0.90)]  # +800% but only $0.80
    assert find_spike(costs, 50, 1.0) is None


def test_no_spike_below_percent():
    costs = [day("2026-12-11", 100.0), day("2026-12-12", 120.0)]  # +$20 but only 20%
    assert find_spike(costs, 50, 1.0) is None


def test_spike_from_zero_has_no_percent():
    costs = [day("2026-12-11", 0.0, EC2=0.0), day("2026-12-12", 3.0, EC2=3.0)]
    spike = find_spike(costs, 50, 1.0)
    assert spike is not None and spike.percent is None


def test_spend_drop_is_not_a_spike():
    assert find_spike([day("2026-12-11", 10.0), day("2026-12-12", 1.0)], 50, 1) is None


def test_needs_two_days():
    assert find_spike([day("2026-12-12", 10.0)], 50, 1) is None


def test_fetch_daily_costs_pages_and_merges(ce_day_factory):
    ce = boto3.client("ce", region_name="us-east-1")
    stub = Stubber(ce)
    stub.add_response(
        "get_cost_and_usage",
        {
            "ResultsByTime": [ce_day_factory("2026-12-10", "2026-12-11", {"EC2": 1.0})],
            "NextPageToken": "page2",
        },
        {"TimePeriod": ANY, "Granularity": "DAILY", "Metrics": ANY, "GroupBy": ANY},
    )
    stub.add_response(
        "get_cost_and_usage",
        {
            "ResultsByTime": [
                ce_day_factory("2026-12-11", "2026-12-12", {"EC2": 1.25, "S3": 0.25}),
                ce_day_factory("2026-12-12", "2026-12-13", {}),
            ]
        },
        {
            "TimePeriod": {"Start": "2026-12-10", "End": "2026-12-13"},
            "Granularity": "DAILY",
            "Metrics": ["UnblendedCost"],
            "GroupBy": ANY,
            "NextPageToken": "page2",
        },
    )
    with stub:
        result = fetch_daily_costs(ce, today=date(2026, 12, 13))
    assert [d.day.isoformat() for d in result] == ["2026-12-10", "2026-12-11", "2026-12-12"]
    assert [d.total for d in result] == [1.0, 1.5, 0.0]
    stub.assert_no_pending_responses()
