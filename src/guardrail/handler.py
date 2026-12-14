"""Lambda entry point. Runs once a day from an EventBridge schedule."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError

from . import costs, idle, notify, report
from .config import Config

log = logging.getLogger()
log.setLevel(logging.INFO)


def run(config: Config, clients: dict[str, Any], today=None, account_id: str = "unknown") -> dict:
    today = today or datetime.now(UTC).date()

    # New accounts, or accounts where Cost Explorer is off, return an error instead of data.
    # Report that and still run the idle-resource checks.
    cost_note = None
    try:
        daily = costs.fetch_daily_costs(clients["ce"], today)
    except ClientError as err:
        code = err.response.get("Error", {}).get("Code", "Unknown")
        log.warning("Cost Explorer unavailable: %s", code)
        daily, cost_note = [], f"Cost data unavailable ({code}). Check that Cost Explorer is on."
    spike = costs.find_spike(daily, config.spike_percent, config.spike_min_usd)

    found: list[idle.IdleResource] = []
    for region in config.scan_regions:
        found += idle.scan_region(clients["ec2"](region), region)

    should_notify = bool(spike or found or config.always_notify)
    sent: list[str] = []
    if should_notify:
        subject = report.build_subject(account_id, spike, found)
        message = report.build_message(account_id, spike, found, cost_note)
        if config.sns_topic_arn:
            notify.send_sns(clients["sns"], config.sns_topic_arn, subject, message)
            sent.append("sns")
        if config.slack_webhook_param:
            url = notify.get_slack_webhook(clients["ssm"], config.slack_webhook_param)
            if url:
                notify.send_slack(url, message)
                sent.append("slack")

    summary = {
        "days_checked": [d.day.isoformat() for d in daily],
        "spike": None
        if spike is None
        else {
            "day": spike.day.isoformat(),
            "increase_usd": spike.increase,
            "percent": spike.percent,
        },
        "cost_note": cost_note,
        "idle_resources": [r.__dict__ for r in found],
        "notified": sent,
    }
    log.info(json.dumps(summary))
    return summary


def lambda_handler(event: dict, context: Any) -> dict:
    config = Config.from_env()
    session = boto3.session.Session()
    clients = {
        # Cost Explorer has one endpoint, in us-east-1.
        "ce": session.client("ce", region_name="us-east-1"),
        "ec2": lambda region: session.client("ec2", region_name=region),
        "sns": session.client("sns"),
        "ssm": session.client("ssm"),
    }
    account_id = ""
    if context is not None and getattr(context, "invoked_function_arn", None):
        account_id = context.invoked_function_arn.split(":")[4]
    return run(config, clients, account_id=account_id or "unknown")
