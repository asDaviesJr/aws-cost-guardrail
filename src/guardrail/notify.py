"""Sends the alert through SNS (email) and, if configured, a Slack incoming webhook."""

from __future__ import annotations

import json
import urllib.request
from typing import Any

SLACK_PREFIX = "https://hooks.slack.com/"


def send_sns(sns_client: Any, topic_arn: str, subject: str, message: str) -> str:
    resp = sns_client.publish(TopicArn=topic_arn, Subject=subject, Message=message)
    return resp["MessageId"]


def get_slack_webhook(ssm_client: Any, param_name: str) -> str | None:
    """The webhook URL is a secret, so it lives in SSM Parameter Store, not in code or env."""
    value = ssm_client.get_parameter(Name=param_name, WithDecryption=True)["Parameter"]["Value"]
    if not value.startswith(SLACK_PREFIX):
        return None  # placeholder or invalid value: skip Slack instead of posting anywhere else
    return value


def send_slack(webhook_url: str, message: str, timeout: float = 10.0) -> int:
    if not webhook_url.startswith(SLACK_PREFIX):
        raise ValueError("Slack webhook URL must start with " + SLACK_PREFIX)
    body = json.dumps({"text": f"```{message}```"}).encode()
    # The URL is checked against the Slack prefix above, so only https://hooks.slack.com/ is opened.
    req = urllib.request.Request(  # noqa: S310
        webhook_url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return resp.status
