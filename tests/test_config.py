import pytest

from guardrail.config import Config


def test_defaults(monkeypatch):
    for v in ("SPIKE_PERCENT", "SPIKE_MIN_USD", "SCAN_REGIONS", "SNS_TOPIC_ARN"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("AWS_REGION", "us-east-2")
    cfg = Config.from_env()
    assert cfg.spike_percent == 50.0
    assert cfg.spike_min_usd == 1.0
    assert cfg.scan_regions == ["us-east-2"]
    assert cfg.sns_topic_arn is None


def test_negative_threshold_rejected(monkeypatch):
    monkeypatch.setenv("SPIKE_PERCENT", "-5")
    with pytest.raises(ValueError):
        Config.from_env()
