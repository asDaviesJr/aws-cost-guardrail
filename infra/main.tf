data "aws_caller_identity" "current" {}

locals {
  function_name = "${var.name}-daily"
  slack_param   = "/${var.name}/slack-webhook-url"
}

# ---------- Package ----------

data "archive_file" "lambda" {
  type        = "zip"
  source_dir  = "${path.module}/../src"
  output_path = "${path.module}/build/lambda.zip"
  excludes    = ["**/__pycache__/**", "**/*.pyc"]
}

# ---------- Alerts ----------

# trivy:ignore:AWS-0136 A customer managed KMS key costs $1 a month. The AWS managed key still encrypts alerts at rest.
resource "aws_sns_topic" "alerts" {
  name              = "${var.name}-alerts"
  kms_master_key_id = "alias/aws/sns" # AWS managed key: encrypted at rest at no extra cost
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_ssm_parameter" "slack_webhook" {
  count       = var.enable_slack ? 1 : 0
  name        = local.slack_param
  description = "Slack incoming webhook URL for ${var.name}. Set the real value with the AWS CLI, never in Terraform."
  type        = "SecureString"
  value       = "not-set"

  lifecycle {
    ignore_changes = [value]
  }
}

# ---------- Lambda ----------

resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = var.log_retention_days
  # trivy:ignore:AVD-AWS-0017 A customer managed KMS key costs $1/month; CloudWatch Logs already encrypts at rest.
}

data "aws_iam_policy_document" "assume_lambda" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${var.name}-lambda"
  assume_role_policy = data.aws_iam_policy_document.assume_lambda.json
}

data "aws_iam_policy_document" "lambda" {
  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda.arn}:*"]
  }

  statement {
    sid = "ReadCostsAndInventory"
    # These read-only actions do not support resource-level permissions.
    actions = [
      "ce:GetCostAndUsage",
      "ec2:DescribeVolumes",
      "ec2:DescribeAddresses",
      "ec2:DescribeInstances",
    ]
    resources = ["*"] # trivy:ignore:AVD-AWS-0057 Describe and Cost Explorer reads cannot be scoped to resources
  }

  statement {
    sid       = "PublishAlerts"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
  }

  dynamic "statement" {
    for_each = var.enable_slack ? [1] : []
    content {
      sid       = "ReadSlackWebhook"
      actions   = ["ssm:GetParameter"]
      resources = [aws_ssm_parameter.slack_webhook[0].arn]
    }
  }

  statement {
    sid       = "Tracing"
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]
    resources = ["*"] # trivy:ignore:AVD-AWS-0057 X-Ray write actions do not support resource-level permissions
  }
}

resource "aws_iam_role_policy" "lambda" {
  name   = "${var.name}-lambda"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda.json
}

resource "aws_lambda_function" "guardrail" {
  function_name    = local.function_name
  description      = "Daily check for AWS spend spikes and idle resources."
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "guardrail.handler.lambda_handler"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  memory_size      = 128
  timeout          = 60

  environment {
    variables = {
      SNS_TOPIC_ARN       = aws_sns_topic.alerts.arn
      SLACK_WEBHOOK_PARAM = var.enable_slack ? local.slack_param : ""
      SCAN_REGIONS        = join(",", var.scan_regions)
      SPIKE_PERCENT       = tostring(var.spike_percent)
      SPIKE_MIN_USD       = tostring(var.spike_min_usd)
    }
  }

  tracing_config {
    mode = "Active"
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.lambda.name
  }

  depends_on = [aws_iam_role_policy.lambda]
}

# ---------- Schedule ----------

resource "aws_cloudwatch_event_rule" "daily" {
  name                = "${var.name}-daily"
  description         = "Runs ${local.function_name} once a day."
  schedule_expression = var.schedule_expression
}

resource "aws_cloudwatch_event_target" "lambda" {
  rule = aws_cloudwatch_event_rule.daily.name
  arn  = aws_lambda_function.guardrail.arn
}

resource "aws_lambda_permission" "events" {
  statement_id  = "AllowEventBridgeInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.guardrail.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.daily.arn
}

# ---------- Account budget ----------

resource "aws_budgets_budget" "monthly" {
  name         = "${var.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}
