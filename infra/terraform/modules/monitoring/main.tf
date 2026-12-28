# Alarms for the pilot: someone is told when partners hit errors, when the
# worker stops (nothing gets read or sent), when emails fail, and when the AI
# spending ceiling is reached. Every alarm goes to one SNS topic; subscribe
# the on-call address with var.alarm_email (AWS emails a confirmation link
# that must be clicked once).

variable "environment" { type = string }
variable "alarm_email" { type = string }
variable "alb_arn_suffix" { type = string }
variable "api_target_group_arn_suffix" { type = string }
variable "web_target_group_arn_suffix" { type = string }
variable "cluster_name" { type = string }
variable "worker_service_name" { type = string }
variable "api_log_group_name" { type = string }
variable "worker_log_group_name" { type = string }
variable "db_instance_identifier" { type = string }

locals {
  prefix  = "recruiter-ai-${var.environment}"
  actions = [aws_sns_topic.alarms.arn]
}

resource "aws_sns_topic" "alarms" {
  name = "${local.prefix}-alarms"
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alarm_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

# --- Partners see errors ------------------------------------------------------

resource "aws_cloudwatch_metric_alarm" "api_5xx" {
  alarm_name          = "${local.prefix}-api-5xx"
  alarm_description   = "The API answered with server errors (5xx) at least 5 times in 5 minutes."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HTTPCode_Target_5XX_Count"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.api_target_group_arn_suffix }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.actions
  ok_actions          = local.actions
}

resource "aws_cloudwatch_metric_alarm" "alb_5xx" {
  alarm_name          = "${local.prefix}-alb-5xx"
  alarm_description   = "The load balancer itself returned 5xx (no healthy task behind it) in 2 consecutive minutes."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HTTPCode_ELB_5XX_Count"
  dimensions          = { LoadBalancer = var.alb_arn_suffix }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.actions
  ok_actions          = local.actions
}

resource "aws_cloudwatch_metric_alarm" "unhealthy_targets" {
  for_each = {
    api = var.api_target_group_arn_suffix
    web = var.web_target_group_arn_suffix
  }
  alarm_name          = "${local.prefix}-${each.key}-unhealthy"
  alarm_description   = "No healthy ${each.key} task for 3 minutes: the app is down for partners."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HealthyHostCount"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = each.value }
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = local.actions
  ok_actions          = local.actions
}

# --- Nothing gets read or sent ------------------------------------------------

resource "aws_cloudwatch_metric_alarm" "worker_down" {
  alarm_name          = "${local.prefix}-worker-down"
  alarm_description   = "The worker is not running: resumes are not read and approved emails are not sent."
  namespace           = "ECS/ContainerInsights"
  metric_name         = "RunningTaskCount"
  dimensions          = { ClusterName = var.cluster_name, ServiceName = var.worker_service_name }
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 5
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = local.actions
  ok_actions          = local.actions
}

# Log-based signals: counted from the app's own event names.
locals {
  log_signals = {
    email_failures = {
      log_group   = var.worker_log_group_name
      pattern     = "?send_refused ?message_send_refused ?send_unexpected_error ?message_send_unexpected_error"
      description = "Candidate emails were refused or failed unexpectedly (approved emails are not reaching candidates)."
      threshold   = 3
    }
    ai_limit_worker = {
      log_group   = var.worker_log_group_name
      pattern     = "?llm_daily_limit_reached"
      description = "A daily AI limit was reached (one workspace or the overall ceiling): reading waits for the reset."
      threshold   = 1
    }
    ai_limit_api = {
      log_group   = var.api_log_group_name
      pattern     = "?llm_daily_limit_reached ?daily_ai_limit_reached"
      description = "A daily AI limit was reached while a recruiter was waiting (they saw a 429)."
      threshold   = 1
    }
  }
}

resource "aws_cloudwatch_log_metric_filter" "signal" {
  for_each       = local.log_signals
  name           = "${local.prefix}-${each.key}"
  log_group_name = each.value.log_group
  pattern        = each.value.pattern
  metric_transformation {
    name          = each.key
    namespace     = "RecruiterAI/${var.environment}"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_metric_alarm" "signal" {
  for_each            = local.log_signals
  alarm_name          = "${local.prefix}-${replace(each.key, "_", "-")}"
  alarm_description   = each.value.description
  namespace           = "RecruiterAI/${var.environment}"
  metric_name         = each.key
  statistic           = "Sum"
  period              = 900
  evaluation_periods  = 1
  threshold           = each.value.threshold
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.actions
  depends_on          = [aws_cloudwatch_log_metric_filter.signal]
}

# --- Database -----------------------------------------------------------------

resource "aws_cloudwatch_metric_alarm" "db_cpu" {
  alarm_name          = "${local.prefix}-db-cpu"
  alarm_description   = "Database CPU above 80% for 15 minutes: time to move off db.t4g.micro."
  namespace           = "AWS/RDS"
  metric_name         = "CPUUtilization"
  dimensions          = { DBInstanceIdentifier = var.db_instance_identifier }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = local.actions
  ok_actions          = local.actions
}

resource "aws_cloudwatch_metric_alarm" "db_storage" {
  alarm_name          = "${local.prefix}-db-storage"
  alarm_description   = "Less than 3 GB of database storage left."
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  dimensions          = { DBInstanceIdentifier = var.db_instance_identifier }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 3221225472
  comparison_operator = "LessThanThreshold"
  alarm_actions       = local.actions
  ok_actions          = local.actions
}

output "alarm_topic_arn" { value = aws_sns_topic.alarms.arn }
