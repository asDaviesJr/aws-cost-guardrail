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
    TF["Terraform"] ==>|creates and destroys| acct

    subgraph acct["Your AWS account"]
        direction LR
        EB["EventBridge rule<br/>daily, 13:00 UTC"] -->|invokes| L["Lambda<br/>Python 3.13, arm64"]
        L -->|"ce:GetCostAndUsage"| CE[("Cost Explorer<br/>last 3 full days, by service")]
        L -->|"ec2:Describe*"| EC2[("EC2 inventory<br/>each scanned region")]
        L -->|"sns:Publish"| SNS["SNS topic<br/>encrypted at rest"]
        L -.->|"ssm:GetParameter"| SSM["SSM SecureString<br/>Slack webhook URL"]
        L -->|writes| CW["CloudWatch Logs<br/>14-day retention"]
        BUD["AWS Budgets<br/>monthly limit"]
    end

    SNS --> MAIL["Email inbox"]
    BUD --> MAIL
    L -.->|"HTTPS POST (optional)"| SLACK["Slack channel"]

    classDef aws fill:#ffe8cc,stroke:#d9822b,color:#1f1f1f
    classDef data fill:#e3f0ff,stroke:#3b78c2,color:#1f1f1f
    classDef out fill:#e6f4ea,stroke:#3c8d4f,color:#1f1f1f
    classDef iac fill:#efe6ff,stroke:#7a52c7,color:#1f1f1f
    class EB,L,SNS,SSM,CW,BUD aws
    class CE,EC2 data
    class MAIL,SLACK out
    class TF iac
```

Solid lines run every day. Dotted lines are used only when Slack is turned on.

### One daily run

```mermaid
sequenceDiagram
    autonumber
    participant EB as EventBridge
    participant L as Lambda
    participant CE as Cost Explorer
    participant EC2 as EC2 (each region)
    participant N as SNS and Slack

    EB->>L: Scheduled event, once a day
    L->>CE: GetCostAndUsage (last 3 days, daily, by service)
    CE-->>L: Daily totals per service
    L->>L: Compare the last full day with the day before
    loop Each region in scan_regions
        L->>EC2: DescribeVolumes (status = available)
        L->>EC2: DescribeAddresses
        L->>EC2: DescribeInstances (state = stopped)
        EC2-->>L: Matching resources
    end
    alt Spike or idle resources found
        L->>N: One alert with every finding
    else Nothing found
        L->>L: Write a summary line to the log only
    end
```

1. EventBridge invokes the function once a day.
2. The function reads the last three complete days of unblended cost from Cost Explorer, grouped by service. Today is skipped because its data is partial.
3. It compares the last complete day with the day before (see the next diagram).
4. It lists idle resources in every region in `scan_regions`.
5. If it found anything, it sends one message to SNS, and to Slack if a webhook is set. If it found nothing, it sends nothing.

If Cost Explorer returns an error (for example on a new account, where data can take up to 24 hours to appear), the function notes it in the alert and still runs the idle-resource checks.

### How a spend spike is decided

```mermaid
flowchart TD
    A["Totals for the last two complete days"] --> B{"Increase of at least<br/>spike_min_usd? (default $1)"}
    B -- No --> N["No spike"]
    B -- Yes --> C{"Was the earlier day $0?"}
    C -- Yes --> S1["Spike, reported as 'from $0'"]
    C -- No --> D{"Increase of at least<br/>spike_percent? (default 50%)"}
    D -- No --> N
    D -- Yes --> S2["Spike, listed with the 5 services<br/>that grew the most"]

    classDef yes fill:#fde2e1,stroke:#c0392b,color:#1f1f1f
    classDef no fill:#e6f4ea,stroke:#3c8d4f,color:#1f1f1f
    class S1,S2 yes
    class N no
```

Both thresholds must be met, so an account that goes from $0.10 to $0.90 a day (+800%, but only $0.80) does not alert, and neither does one that goes from $100 to $120 (+$20, but only 20%).

### What counts as idle

| Resource | Rule | Why it costs money |
| --- | --- | --- |
| EBS volume | Status is `available` (attached to nothing) | Volumes bill for their size whether or not anything uses them |
| Elastic IP | No association, instance or network interface | Public IPv4 addresses bill by the hour |
| EC2 instance | State is `stopped` and it still holds EBS volumes | A stopped instance stops compute charges, but its volumes keep billing |

### What the function is allowed to do

```mermaid
flowchart LR
    R(["Lambda IAM role"]) -->|read only| A["Cost Explorer reads<br/>EC2 Describe calls"]
    R -->|its own log group only| B["CloudWatch Logs"]
    R -->|its own topic only| C["SNS Publish"]
    R -->|its own parameter only| D["SSM GetParameter"]
    R -. "no permission" .-x E["Create, change or delete<br/>any resource"]

    classDef allow fill:#e6f4ea,stroke:#3c8d4f,color:#1f1f1f
    classDef deny fill:#fde2e1,stroke:#c0392b,color:#1f1f1f
    class A,B,C,D allow
    class E deny
```

The role can read costs and EC2 inventory, write its own logs, publish to its own topic and read its own Slack parameter. It cannot change or delete anything, so a bug in the function cannot damage the account.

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

**AWS free plan accounts:** accounts created through the newer AWS sign-up are "projects" with a home region (shown in AWS Settings under Projects). A service control policy denies creating SNS topics and EventBridge rules in any other region, so set `aws_region` and `scan_regions` to the project's home region. The Lambda function still reads Cost Explorer through its us-east-1 endpoint, which works from any region.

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

## Real alert

Captured on Dec 14, 2026 (03:19 UTC) from a deployment in a personal AWS account, using `scripts/demo-idle-volume.sh`. The script created a 1 GiB unattached volume, ran the function, and deleted the volume. The account ID is masked, and the SNS unsubscribe footer is left out.

Subject: `AWS Cost Guardrail (XXXXXXXXXXXX): 1 idle resource(s)`

```text
AWS Cost Guardrail report for account XXXXXXXXXXXX

Spend spike: not checked. Cost data unavailable (DataUnavailableException). Check that Cost Explorer is on.

Unattached EBS volumes (1)
  [us-east-2] vol-01719fe9436d24fb6: 1 GiB gp3 "guardrail-demo", not attached to any instance

Cost Explorer data can lag by up to 24 hours.
```

The account was new, so Cost Explorer had no data yet; the function said so and still ran the idle checks.

### Spend-spike format

A spike has not happened in that account, so this example was produced by the alert code (`src/guardrail/report.py`) from made-up numbers:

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

```mermaid
flowchart LR
    P["Push, pull request<br/>or weekly schedule"] --> J1 & J2 & J3 & J4 & J5
    J1["ruff lint and format<br/>pytest, 90% coverage floor"]
    J2["terraform fmt<br/>terraform validate"]
    J3["Semgrep<br/>Python, Terraform, secrets rules"]
    J4["Trivy<br/>dependencies, IaC, secrets"]
    J5["gitleaks<br/>full git history"]
    J1 & J2 & J3 & J4 & J5 --> R{"All five pass?"}
    R -- Yes --> G["Green check"]
    R -- No --> F["Red check, with the finding in the job log"]

    classDef job fill:#e3f0ff,stroke:#3b78c2,color:#1f1f1f
    class J1,J2,J3,J4,J5 job
```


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
