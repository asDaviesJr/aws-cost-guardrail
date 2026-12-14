import json
from datetime import date
from types import SimpleNamespace

import boto3
import pytest
from botocore.stub import ANY, Stubber
from moto import mock_aws
from moto.core import DEFAULT_ACCOUNT_ID
from moto.sns.models import sns_backends

from guardrail import handler, notify
from guardrail.config import Config

REGION = "us-east-1"
TODAY = date(2026, 12, 13)


def stub_ce(ce_day_factory, day1: dict, day2: dict):
    ce = boto3.client("ce", region_name=REGION)
    stub = Stubber(ce)
    stub.add_response(
        "get_cost_and_usage",
        {
            "ResultsByTime": [
                ce_day_factory("2026-12-11", "2026-12-12", day1),
                ce_day_factory("2026-12-12", "2026-12-13", day2),
            ]
        },
        {"TimePeriod": ANY, "Granularity": ANY, "Metrics": ANY, "GroupBy": ANY},
    )
    stub.activate()
    return ce


def clients(ce):
    return {
        "ce": ce,
        "ec2": lambda region: boto3.client("ec2", region_name=region),
        "sns": boto3.client("sns", region_name=REGION),
        "ssm": boto3.client("ssm", region_name=REGION),
    }


def sent_messages(topic_arn):
    return sns_backends[DEFAULT_ACCOUNT_ID][REGION].topics[topic_arn].sent_notifications


@mock_aws
def test_quiet_day_sends_nothing(ce_day_factory):
    topic = boto3.client("sns", region_name=REGION).create_topic(Name="t")["TopicArn"]
    ce = stub_ce(ce_day_factory, {"EC2": 1.0}, {"EC2": 1.1})
    result = handler.run(Config(sns_topic_arn=topic), clients(ce), today=TODAY)
    assert result["spike"] is None
    assert result["notified"] == []
    assert sent_messages(topic) == []


@mock_aws
def test_spike_and_idle_volume_send_one_sns_alert(ce_day_factory):
    topic = boto3.client("sns", region_name=REGION).create_topic(Name="t")["TopicArn"]
    boto3.client("ec2", region_name=REGION).create_volume(AvailabilityZone=f"{REGION}a", Size=1)
    ce = stub_ce(ce_day_factory, {"EC2": 2.0}, {"EC2": 9.0})

    result = handler.run(
        Config(sns_topic_arn=topic), clients(ce), today=TODAY, account_id="123456789012"
    )

    assert result["spike"]["increase_usd"] == 7.0
    assert len(result["idle_resources"]) == 1
    assert result["notified"] == ["sns"]
    msgs = sent_messages(topic)
    assert len(msgs) == 1
    _, message, subject, *_ = msgs[0]
    assert subject.startswith("AWS Cost Guardrail (123456789012): spend up $7.00")
    assert "Unattached EBS volumes (1)" in message
    assert "Amazon Elastic Compute Cloud" not in message  # uses Cost Explorer names as given
    assert "EC2: +$7.00" in message


@mock_aws
def test_slack_used_when_webhook_parameter_is_set(ce_day_factory, monkeypatch):
    ssm = boto3.client("ssm", region_name=REGION)
    ssm.put_parameter(
        Name="/guardrail/slack", Type="SecureString", Value="https://hooks.slack.com/services/T/B/X"
    )
    posted = {}

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        posted["url"] = req.full_url
        posted["body"] = json.loads(req.data)
        return FakeResp()

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake_urlopen)
    boto3.client("ec2", region_name=REGION).allocate_address(Domain="vpc")
    ce = stub_ce(ce_day_factory, {"EC2": 1.0}, {"EC2": 1.0})

    result = handler.run(Config(slack_webhook_param="/guardrail/slack"), clients(ce), today=TODAY)

    assert result["notified"] == ["slack"]
    assert posted["url"].startswith("https://hooks.slack.com/")
    assert "Elastic IPs not in use (1)" in posted["body"]["text"]


@mock_aws
def test_placeholder_webhook_is_skipped(ce_day_factory):
    ssm = boto3.client("ssm", region_name=REGION)
    ssm.put_parameter(Name="/guardrail/slack", Type="SecureString", Value="not-set")
    boto3.client("ec2", region_name=REGION).allocate_address(Domain="vpc")
    ce = stub_ce(ce_day_factory, {"EC2": 1.0}, {"EC2": 1.0})
    result = handler.run(Config(slack_webhook_param="/guardrail/slack"), clients(ce), today=TODAY)
    assert result["notified"] == []


def test_send_slack_rejects_other_hosts():
    with pytest.raises(ValueError):
        notify.send_slack("https://example.com/hook", "hi")


@mock_aws
def test_lambda_handler_reads_env_and_account_id(monkeypatch, ce_day_factory):
    topic = boto3.client("sns", region_name=REGION).create_topic(Name="t")["TopicArn"]
    monkeypatch.setenv("SNS_TOPIC_ARN", topic)
    monkeypatch.setenv("ALWAYS_NOTIFY", "true")
    monkeypatch.setenv("SCAN_REGIONS", "us-east-1, us-west-2")
    ce = stub_ce(ce_day_factory, {"EC2": 1.0}, {"EC2": 1.0})
    real_session = boto3.session.Session

    class Session(real_session):
        def client(self, name, **kw):
            return ce if name == "ce" else super().client(name, **kw)

    monkeypatch.setattr(handler.boto3.session, "Session", Session)
    ctx = SimpleNamespace(
        invoked_function_arn="arn:aws:lambda:us-east-1:123456789012:function:guardrail"
    )
    result = handler.lambda_handler({}, ctx)
    assert result["notified"] == ["sns"]
    _, message, subject, *_ = sent_messages(topic)[0]
    assert "(123456789012): no findings" in subject
    assert "Spend spike: none found" in message


@mock_aws
def test_cost_explorer_error_still_runs_idle_checks():
    topic = boto3.client("sns", region_name=REGION).create_topic(Name="t")["TopicArn"]
    boto3.client("ec2", region_name=REGION).create_volume(AvailabilityZone=f"{REGION}a", Size=1)
    ce = boto3.client("ce", region_name=REGION)
    stub = Stubber(ce)
    stub.add_client_error(
        "get_cost_and_usage",
        service_error_code="DataUnavailableException",
        service_message="no data",
    )
    stub.activate()

    result = handler.run(Config(sns_topic_arn=topic), clients(ce), today=TODAY)

    assert result["spike"] is None
    assert "DataUnavailableException" in result["cost_note"]
    assert len(result["idle_resources"]) == 1
    _, message, *_ = sent_messages(topic)[0]
    assert "Spend spike: not checked. Cost data unavailable (DataUnavailableException)" in message
    assert "Unattached EBS volumes (1)" in message
