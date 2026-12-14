variable "aws_region" {
  description = "Region for the Lambda, SNS topic and logs."
  type        = string
  default     = "us-east-1"
}

variable "aws_profile" {
  description = "Local AWS CLI profile to deploy with (for example from `aws login --profile personal`). Null uses the default credential chain."
  type        = string
  default     = null
}

variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "cost-guardrail"
}

variable "alert_email" {
  description = "Email address that receives guardrail and budget alerts. AWS sends a confirmation email first."
  type        = string
}

variable "scan_regions" {
  description = "Regions to scan for idle resources."
  type        = list(string)
  default     = ["us-east-1"]
}

variable "schedule_expression" {
  description = "When the check runs. Default: 13:00 UTC every day (8 AM US Eastern in winter)."
  type        = string
  default     = "cron(0 13 * * ? *)"
}

variable "spike_percent" {
  description = "Minimum day-over-day increase, in percent, to count as a spike."
  type        = number
  default     = 50
}

variable "spike_min_usd" {
  description = "Minimum day-over-day increase, in US dollars, to count as a spike."
  type        = number
  default     = 1
}

variable "enable_slack" {
  description = "Create an SSM SecureString parameter for a Slack incoming webhook URL. Set its value after deploy."
  type        = bool
  default     = false
}

variable "monthly_budget_usd" {
  description = "Monthly AWS Budgets limit for the whole account. Emails at 80% actual and 100% forecast."
  type        = number
  default     = 5
}

variable "log_retention_days" {
  description = "Days to keep Lambda logs."
  type        = number
  default     = 14
}
