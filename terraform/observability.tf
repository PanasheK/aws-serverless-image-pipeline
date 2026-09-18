# ---------------------------------------------------------------------------
# Observability — X-Ray sampling, structured-log metric filters,
# CloudWatch alarms and a dashboard.
#
# ImagesProcessed/ColdStart/ValidationFailure are EMF metrics emitted
# directly by Powertools in src/handler.py and src/api_handler.py — no
# metric filter needed for those. The filters below only cover what EMF
# doesn't: application errors logged with logger.error().
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# X-Ray — sample all traffic up to 5 req/s, then 5% of the rest
# ---------------------------------------------------------------------------
resource "aws_xray_sampling_rule" "pipeline" {
  rule_name      = "${local.prefix}-sampling"
  priority       = 100
  version        = 1
  reservoir_size = 5
  fixed_rate     = 0.05

  host         = "*"
  http_method  = "*"
  service_name = "*"
  service_type = "*"
  resource_arn = "*"
  url_path     = "*"
}

# ---------------------------------------------------------------------------
# Log metric filters — surface application errors as a real metric
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_log_metric_filter" "processor_errors" {
  name           = "${local.prefix}-processor-errors"
  log_group_name = aws_cloudwatch_log_group.lambda.name
  pattern        = "{ $.level = \"ERROR\" }"

  metric_transformation {
    name          = "ApplicationErrors"
    namespace     = "ServerlessImagePipeline/Logs"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_log_metric_filter" "api_errors" {
  name           = "${local.prefix}-api-errors"
  log_group_name = aws_cloudwatch_log_group.api_lambda.name
  pattern        = "{ $.level = \"ERROR\" }"

  metric_transformation {
    name          = "ApplicationErrors"
    namespace     = "ServerlessImagePipeline/Logs"
    value         = "1"
    default_value = "0"
  }
}

# ---------------------------------------------------------------------------
# Alarms — errors, p95 duration, cold starts, validation failure rate
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "application_errors" {
  alarm_name          = "${local.prefix}-application-errors"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApplicationErrors"
  namespace           = "ServerlessImagePipeline/Logs"
  period              = 300
  statistic           = "Sum"
  threshold           = 0
  alarm_description   = "Triggers when either Lambda logs an ERROR-level structured log line"
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.image_processed.arn]

  depends_on = [
    aws_cloudwatch_log_metric_filter.processor_errors,
    aws_cloudwatch_log_metric_filter.api_errors,
  ]
}

resource "aws_cloudwatch_metric_alarm" "processor_p95_duration" {
  alarm_name          = "${local.prefix}-processor-p95-duration"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "Duration"
  namespace           = "AWS/Lambda"
  period              = 300
  extended_statistic  = "p95"
  threshold           = var.lambda_timeout_seconds * 1000 * 0.8
  alarm_description   = "Triggers when p95 processing duration exceeds 80% of the configured timeout"
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.image_processor.function_name
  }

  alarm_actions = [aws_sns_topic.image_processed.arn]
}

resource "aws_cloudwatch_metric_alarm" "cold_start_rate" {
  alarm_name          = "${local.prefix}-cold-start-rate"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ColdStart"
  namespace           = "ServerlessImagePipeline"
  period              = 3600
  statistic           = "Sum"
  threshold           = 20
  alarm_description   = "Triggers when the image processor cold-starts more than 20 times in an hour"
  treat_missing_data  = "notBreaching"

  dimensions = {
    service = "image-processor"
  }

  alarm_actions = [aws_sns_topic.image_processed.arn]
}

resource "aws_cloudwatch_metric_alarm" "validation_failure_rate" {
  alarm_name          = "${local.prefix}-validation-failure-rate"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ValidationFailure"
  namespace           = "ServerlessImagePipeline"
  period              = 300
  statistic           = "Sum"
  threshold           = 20
  alarm_description   = "Triggers when more than 20 upload requests fail validation in 5 minutes — may indicate a broken client or abuse"
  treat_missing_data  = "notBreaching"

  dimensions = {
    service = "api-handler"
  }

  alarm_actions = [aws_sns_topic.image_processed.arn]
}

# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_dashboard" "pipeline" {
  dashboard_name = "${local.prefix}-observability"

  dashboard_body = jsonencode({
    widgets = [
      {
        type   = "metric"
        x      = 0
        y      = 0
        width  = 12
        height = 6
        properties = {
          title  = "Invocations & Errors"
          view   = "timeSeries"
          region = var.aws_region
          metrics = [
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.image_processor.function_name, { label = "Processor Invocations" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.image_processor.function_name, { label = "Processor Errors" }],
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.api_handler.function_name, { label = "API Invocations" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.api_handler.function_name, { label = "API Errors" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 0
        width  = 12
        height = 6
        properties = {
          title  = "Processor Duration (p50 / p95 / max)"
          view   = "timeSeries"
          region = var.aws_region
          metrics = [
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.image_processor.function_name, { stat = "p50", label = "p50" }],
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.image_processor.function_name, { stat = "p95", label = "p95" }],
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.image_processor.function_name, { stat = "Maximum", label = "max" }],
          ]
          annotations = {
            horizontal = [{ label = "Timeout", value = var.lambda_timeout_seconds * 1000 }]
          }
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 6
        width  = 8
        height = 6
        properties = {
          title  = "Images Processed"
          view   = "timeSeries"
          region = var.aws_region
          stat   = "Sum"
          metrics = [
            ["ServerlessImagePipeline", "ImagesProcessed", "service", "image-processor"],
          ]
        }
      },
      {
        type   = "metric"
        x      = 8
        y      = 6
        width  = 8
        height = 6
        properties = {
          title  = "Cold Starts"
          view   = "timeSeries"
          region = var.aws_region
          stat   = "Sum"
          metrics = [
            ["ServerlessImagePipeline", "ColdStart", "service", "image-processor", { label = "Processor" }],
            ["ServerlessImagePipeline", "ColdStart", "service", "api-handler", { label = "API" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 16
        y      = 6
        width  = 8
        height = 6
        properties = {
          title  = "Upload Validation Failures"
          view   = "timeSeries"
          region = var.aws_region
          stat   = "Sum"
          metrics = [
            ["ServerlessImagePipeline", "ValidationFailure", "service", "api-handler"],
          ]
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 12
        width  = 24
        height = 6
        properties = {
          title  = "Application Errors (structured logs)"
          view   = "timeSeries"
          region = var.aws_region
          stat   = "Sum"
          metrics = [
            ["ServerlessImagePipeline/Logs", "ApplicationErrors"],
          ]
        }
      },
    ]
  })
}

output "cloudwatch_dashboard_url" {
  description = "Link to the observability dashboard"
  value       = "https://${var.aws_region}.console.aws.amazon.com/cloudwatch/home?region=${var.aws_region}#dashboards:name=${aws_cloudwatch_dashboard.pipeline.dashboard_name}"
}
