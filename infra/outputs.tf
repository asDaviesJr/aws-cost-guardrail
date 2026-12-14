output "function_name" {
  value = aws_lambda_function.guardrail.function_name
}

output "sns_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "log_group" {
  value = aws_cloudwatch_log_group.lambda.name
}

output "slack_parameter_name" {
  value = var.enable_slack ? local.slack_param : null
}

output "account_id" {
  value = data.aws_caller_identity.current.account_id
}
