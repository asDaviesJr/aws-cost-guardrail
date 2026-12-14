import os

import pytest

# Fake credentials so no test can reach a real AWS account.
os.environ.update(
    {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_REGION": "us-east-1",
    }
)
for var in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
    os.environ.pop(var, None)


def ce_day(day: str, end: str, services: dict[str, float]) -> dict:
    return {
        "TimePeriod": {"Start": day, "End": end},
        "Groups": [
            {"Keys": [name], "Metrics": {"UnblendedCost": {"Amount": str(amt), "Unit": "USD"}}}
            for name, amt in services.items()
        ],
        "Total": {},
        "Estimated": False,
    }


@pytest.fixture
def ce_day_factory():
    return ce_day
