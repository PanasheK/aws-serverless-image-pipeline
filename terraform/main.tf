locals {
  prefix = "${var.project_name}-${var.environment}"
}

# ---------------------------------------------------------------------------
# Random suffix — avoids S3 bucket name collisions between accounts
# ---------------------------------------------------------------------------
resource "random_id" "suffix" {
  byte_length = 4
}

# ---------------------------------------------------------------------------
# S3 — Source bucket (images are uploaded here)
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "source" {
  bucket        = "${local.prefix}-source-${random_id.suffix.hex}"
  force_destroy = var.environment != "prod"
}

resource "aws_s3_bucket_versioning" "source" {
  bucket = aws_s3_bucket.source.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "source" {
  bucket = aws_s3_bucket.source.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "source" {
  bucket                  = aws_s3_bucket.source.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# ---------------------------------------------------------------------------
# S3 — Destination bucket (resized images land here)
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "destination" {
  bucket        = "${local.prefix}-processed-${random_id.suffix.hex}"
  force_destroy = var.environment != "prod"
}

resource "aws_s3_bucket_server_side_encryption_configuration" "destination" {
  bucket = aws_s3_bucket.destination.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "destination" {
  bucket                  = aws_s3_bucket.destination.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# ---------------------------------------------------------------------------
# DynamoDB — stores image metadata
# ---------------------------------------------------------------------------
resource "aws_dynamodb_table" "image_metadata" {
  name         = "${local.prefix}-image-metadata"
  billing_mode = var.dynamodb_billing_mode
  hash_key     = "image_id"

  attribute {
    name = "image_id"
    type = "S"
  }

  # TTL — automatically expire records after 90 days (optional)
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  point_in_time_recovery {
    enabled = true
  }

  tags = {
    Name = "${local.prefix}-image-metadata"
  }
}

# ---------------------------------------------------------------------------
# SNS — publishes processing-complete notifications
# ---------------------------------------------------------------------------
resource "aws_sns_topic" "image_processed" {
  name = "${local.prefix}-image-processed"

  tags = {
    Name = "${local.prefix}-image-processed"
  }
}

# Optional: subscribe an email address to the topic
resource "aws_sns_topic_subscription" "email" {
  count     = var.notification_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.image_processed.arn
  protocol  = "email"
  endpoint  = var.notification_email
}

# ---------------------------------------------------------------------------
# IAM — Lambda execution role
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda_exec" {
  name               = "${local.prefix}-lambda-exec"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

data "aws_iam_policy_document" "lambda_permissions" {
  # Read from the source bucket
  statement {
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.source.arn}/*"]
  }

  # Write to the destination bucket
  statement {
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:PutObjectAcl"]
    resources = ["${aws_s3_bucket.destination.arn}/*"]
  }

  # Read/write image metadata in DynamoDB
  statement {
    effect = "Allow"
    actions = [
      "dynamodb:PutItem",
      "dynamodb:GetItem",
      "dynamodb:UpdateItem",
    ]
    resources = [aws_dynamodb_table.image_metadata.arn]
  }

  # Publish to SNS
  statement {
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.image_processed.arn]
  }

  # Write CloudWatch logs
  statement {
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = ["arn:aws:logs:*:*:*"]
  }

  # Send trace data to X-Ray
  statement {
    effect = "Allow"
    actions = [
      "xray:PutTraceSegments",
      "xray:PutTelemetryRecords",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "lambda_permissions" {
  name   = "${local.prefix}-lambda-permissions"
  role   = aws_iam_role.lambda_exec.id
  policy = data.aws_iam_policy_document.lambda_permissions.json
}

# ---------------------------------------------------------------------------
# CloudWatch Log Group — explicit so we control retention
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.prefix}-image-processor"
  retention_in_days = var.lambda_log_retention_days
}

# ---------------------------------------------------------------------------
# Lambda — package source code into a zip with dependencies
# ---------------------------------------------------------------------------
locals {
  # Pillow ships compiled C extensions, so the deployment package must be
  # built for the same instruction set the Lambda functions run on.
  pip_platform = var.lambda_architecture == "arm64" ? "manylinux2014_aarch64" : "manylinux2014_x86_64"
}

resource "null_resource" "install_dependencies" {
  triggers = {
    requirements = filemd5("${path.module}/../requirements.txt")
    architecture = var.lambda_architecture
  }

  provisioner "local-exec" {
    command = <<-EOT
      mkdir -p ${path.module}/../dist/package
      pip install -r ${path.module}/../requirements.txt -t ${path.module}/../dist/package --platform ${local.pip_platform} --only-binary=:all:
      cp -r ${path.module}/../src/* ${path.module}/../dist/package/
      cd ${path.module}/../dist/package && zip -r ../lambda.zip .
    EOT
  }
}

data "archive_file" "lambda_zip" {
  depends_on  = [null_resource.install_dependencies]
  type        = "zip"
  source_dir  = "${path.module}/../dist/package"
  output_path = "${path.module}/../dist/lambda.zip"
}

# ---------------------------------------------------------------------------
# Lambda Function
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "image_processor" {
  function_name    = "${local.prefix}-image-processor"
  role             = aws_iam_role.lambda_exec.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.lambda_zip.output_path
  source_code_hash = data.archive_file.lambda_zip.output_base64sha256
  memory_size      = var.lambda_memory_mb
  timeout          = var.lambda_timeout_seconds
  architectures    = [var.lambda_architecture]

  tracing_config {
    mode = "Active"
  }

  environment {
    variables = {
      DESTINATION_BUCKET           = aws_s3_bucket.destination.bucket
      DYNAMODB_TABLE               = aws_dynamodb_table.image_metadata.name
      SNS_TOPIC_ARN                = aws_sns_topic.image_processed.arn
      POWERTOOLS_SERVICE_NAME      = "image-processor"
      POWERTOOLS_METRICS_NAMESPACE = "ServerlessImagePipeline"
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.lambda,
    aws_iam_role_policy.lambda_permissions,
    null_resource.install_dependencies,
  ]

  tags = {
    Name = "${local.prefix}-image-processor"
  }
}

# ---------------------------------------------------------------------------
# S3 → Lambda trigger permission
# ---------------------------------------------------------------------------
resource "aws_lambda_permission" "allow_s3" {
  statement_id  = "AllowS3Invoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.image_processor.function_name
  principal     = "s3.amazonaws.com"
  source_arn    = aws_s3_bucket.source.arn
}

# ---------------------------------------------------------------------------
# S3 event notification — trigger Lambda on every image upload
# ---------------------------------------------------------------------------
resource "aws_s3_bucket_notification" "trigger_lambda" {
  bucket = aws_s3_bucket.source.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.image_processor.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "uploads/"
    filter_suffix       = ""
  }

  depends_on = [aws_lambda_permission.allow_s3]
}

# ---------------------------------------------------------------------------
# CloudWatch Alarm — alert on Lambda errors
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "lambda_errors" {
  alarm_name          = "${local.prefix}-lambda-errors"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 60
  statistic           = "Sum"
  threshold           = 0
  alarm_description   = "Triggers when the image processor Lambda reports any errors"
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.image_processor.function_name
  }

  alarm_actions = [aws_sns_topic.image_processed.arn]
}
