# AWS Cost Guardrail

A small AWS Lambda function that checks an AWS account once a day and sends an alert when:

- yesterday's spend jumped compared with the day before (by default, at least 50% **and** at least $1), or
- the account holds idle resources that still cost money:
  - EBS volumes not attached to any instance,
  - Elastic IPs not associated with anything,
  - stopped EC2 instances that still hold EBS volumes.

Alerts go to email through Amazon SNS, and optionally to a Slack channel through an incoming webhook. Everything is defined in Terraform, and the same Terraform adds an AWS Budgets alert for the whole account.

## Architecture

```mermaid
flowchart LR
    EB["EventBridge rule<br/>daily, 13:00 UTC"] --> L["Lambda (Python 3.13, arm64)<br/>cost-guardrail-daily"]
    L -->|GetCostAndUsage| CE["Cost Explorer<br/>last 3 complete days, by service"]
    L -->|DescribeVolumes / Addresses / Instances| EC2["EC2 in each scanned region"]
    L -->|Publish| SNS["SNS topic"] --> Email["Email"]
    L -. optional .->|GetParameter| SSM["SSM SecureString<br/>Slack webhook URL"]
    L -. optional .-> Slack["Slack webhook"]
    L --> CW["CloudWatch Logs<br/>14-day retention"]
    B["AWS Budgets<br/>monthly limit"] --> Email
```

How a run works:

1. EventBridge invokes the function once a day.
2. The function reads the last three complete days of unblended cost from Cost Explorer, grouped by service. Today is skipped because its data is partial.
3. It compares the last complete day with the day before. A spike needs both a percent increase and a dollar increase, so a near-zero account does not alert on a few cents.
4. It lists idle resources in every region in `scan_regions`.
5. If it found anything, it sends one message to SNS, and to Slack if a webhook is set. If it found nothing, it sends nothing and only writes a log line.

The function's IAM role can only read costs and EC2 inventory, write its own logs, publish to its own topic, and read its own Slack parameter. It cannot change or delete anything.

## What it costs to run

Estimates for one account with the default settings, using AWS list prices as of December 2026. Check the AWS pricing pages before relying on them.

| Part | Usage per month | Cost |
| --- | --- | --- |
| Lambda | About 30 runs, 128 MB, a few seconds each | Inside the always-free tier |
| EventBridge scheduled rule | About 30 events | No charge for scheduled rules |
| SNS email | About 30 messages at most | Inside the always-free tier (1,000 emails) |
| CloudWatch Logs and X-Ray | A few KB of logs, about 30 traces | Inside the always-free tier |
| SSM parameter (if Slack is on) | 1 standard parameter | No charge |
| Cost Explorer API | About 30 to 60 requests | $0.01 per request, about $0.30 to $0.60 |
| AWS Budgets | 1 budget with email alerts, no budget actions | No charge |

Expected total: under $1 a month. On a new account's free plan, the credits cover the Cost Explorer requests.

## Deploy

Prerequisites: Terraform 1.9 or later, AWS CLI v2, and an AWS profile for the account (for example `aws login --profile personal`, which uses short-lived credentials). Turn on Cost Explorer in the Billing console first; its data can take up to 24 hours to appear.

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars   # set alert_email and aws_profile
terraform -chdir=infra init
terraform -chdir=infra plan
terraform -chdir=infra apply
```

Then confirm the subscription email that AWS sends. No alerts arrive until you do.

Optional Slack alerts: set `enable_slack = true`, apply, then store the webhook URL outside Terraform so it never lands in code or state:

```bash
aws ssm put-parameter --profile personal --overwrite --type SecureString \
  --name /cost-guardrail/slack-webhook-url --value 'https://hooks.slack.com/services/...'
```

Run it once by hand:

```bash
aws lambda invoke --profile personal --function-name cost-guardrail-daily /dev/stdout
```

`scripts/demo-idle-volume.sh` creates one 1 GiB unattached volume, runs the function, and deletes the volume when it exits. Use it to see a real alert.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `alert_email` | (required) | Receives guardrail and budget alerts |
| `aws_profile` | `null` | Local AWS CLI profile used by Terraform |
| `aws_region` | `us-east-1` | Region for the function, topic and logs |
| `scan_regions` | `["us-east-1"]` | Regions checked for idle resources |
| `schedule_expression` | `cron(0 13 * * ? *)` | When the check runs (UTC) |
| `spike_percent` | `50` | Minimum percent increase for a spike |
| `spike_min_usd` | `1` | Minimum dollar increase for a spike |
| `enable_slack` | `false` | Create the Slack webhook parameter |
| `monthly_budget_usd` | `5` | Account budget; emails at 80% actual and 100% forecast |
| `log_retention_days` | `14` | How long logs are kept |

## Sample alert

Not yet captured from a real account. The text below was produced by the alert code (`src/guardrail/report.py`) from made-up numbers, to show the format:

```text
AWS Cost Guardrail report for account 123456789012

Spend spike
  2026-12-12: $9.00  (previous day 2026-12-11: $2.00)
  Increase: $7.00 (350.0%)
  Largest increases by service:
    EC2: +$7.00

Unattached EBS volumes (1)
  [us-east-1] vol-0123456789abcdef0: 1 GiB gp2, not attached to any instance

Cost Explorer data can lag by up to 24 hours.
```

## Tests and checks

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check src tests
.venv/bin/pytest        # moto mocks EC2, SNS and SSM; botocore Stubber mocks Cost Explorer
./scripts/install-hooks.sh   # secret scan before each commit
```

The tests never reach AWS: they set fake credentials and clear `AWS_PROFILE` before anything runs.

CI (`.github/workflows/ci.yml`) runs on every push and pull request and once a week:

- ruff lint and format check, pytest with a 90% coverage floor
- `terraform fmt -check` and `terraform validate`
- Semgrep (Python, Terraform and secrets rules)
- Trivy (dependencies, Terraform misconfiguration, secrets), failing on HIGH or CRITICAL
- gitleaks over the full git history

Every action is pinned to a commit SHA, and the Trivy and gitleaks binaries are checked against SHA-256 sums before use. Dependabot updates the actions, Python packages and Terraform providers weekly.

Accepted findings, each with a reason in `infra/main.tf`:

- The SNS topic uses the AWS managed key, and the log group uses CloudWatch Logs' default encryption, instead of a customer managed KMS key, which would cost $1 a month per key.
- Cost Explorer reads, EC2 `Describe*` calls and X-Ray writes use `"*"` as the resource because AWS does not support resource-level permissions for them.

## Teardown

```bash
terraform -chdir=infra destroy
```

This removes the function, schedule, topic, subscription, role, log group, Slack parameter and budget. Then check that nothing is left:

```bash
aws resourcegroupstaggingapi get-resources --profile personal --tag-filters Key=Project,Values=cost-guardrail
```

If you ran the demo script and stopped it partway, also check for a volume named `guardrail-demo`:

```bash
aws ec2 describe-volumes --profile personal --filters Name=tag:Name,Values=guardrail-demo
```

Cost Explorer stays turned on after teardown. It has no charge unless something calls its API.

## Limits

- Cost Explorer data lags by up to 24 hours, so a spike shows up the day after it happens.
- Only day-over-day changes are checked. A slow, steady rise does not trigger an alert; the budget alert covers that case.
- Idle checks cover EBS volumes, Elastic IPs and stopped instances only. Idle load balancers, NAT gateways and snapshots are not checked.
