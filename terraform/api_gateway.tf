# ---------------------------------------------------------------------------
# API Gateway HTTP API for Image Upload Pipeline
# ---------------------------------------------------------------------------

# CloudWatch Log Group for API Gateway access logs
resource "aws_cloudwatch_log_group" "api_gateway" {
  name              = "/aws/apigateway/${local.prefix}-image-upload-api"
  retention_in_days = var.lambda_log_retention_days
}

# HTTP API Gateway
resource "aws_apigatewayv2_api" "image_upload" {
  name          = "${local.prefix}-image-upload-api"
  protocol_type = "HTTP"
  description   = "API for serverless image upload pipeline"

  cors_configuration {
    allow_headers = ["Content-Type", "X-Api-Key"]
    allow_methods = ["POST", "GET", "OPTIONS"]
    allow_origins = var.cors_allowed_origins
    max_age       = 300
  }

  tags = {
    Name = "${local.prefix}-image-upload-api"
  }
}

# API Gateway Stage
resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.image_upload.id
  name        = var.environment
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit   = 100
    throttling_rate_limit    = 50
    detailed_metrics_enabled = true
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_gateway.arn
    format = jsonencode({
      requestId        = "$context.requestId"
      ip               = "$context.identity.sourceIp"
      requestTime      = "$context.requestTime"
      httpMethod       = "$context.httpMethod"
      routeKey         = "$context.routeKey"
      status           = "$context.status"
      protocol         = "$context.protocol"
      responseLength   = "$context.responseLength"
      error            = "$context.error.message"
      integrationError = "$context.integrationErrorMessage"
    })
  }

  tags = {
    Name = "${local.prefix}-api-stage"
  }
}

# ---------------------------------------------------------------------------
# API Lambda Function
# ---------------------------------------------------------------------------

# CloudWatch Log Group for API Lambda
resource "aws_cloudwatch_log_group" "api_lambda" {
  name              = "/aws/lambda/${local.prefix}-api-handler"
  retention_in_days = var.lambda_log_retention_days
}

# API Lambda Function
resource "aws_lambda_function" "api_handler" {
  function_name    = "${local.prefix}-api-handler"
  role             = aws_iam_role.api_lambda_exec.arn
  handler          = "api_handler.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.lambda_zip.output_path
  source_code_hash = data.archive_file.lambda_zip.output_base64sha256
  memory_size      = 256 # Lightweight - no image processing
  timeout          = 10
  architectures    = [var.lambda_architecture]

  tracing_config {
    mode = "Active"
  }

  environment {
    variables = {
      SOURCE_BUCKET                = aws_s3_bucket.source.bucket
      DYNAMODB_TABLE               = aws_dynamodb_table.image_metadata.name
      URL_EXPIRY_SECONDS           = var.presigned_url_expiry_seconds
      POWERTOOLS_SERVICE_NAME      = "api-handler"
      POWERTOOLS_METRICS_NAMESPACE = "ServerlessImagePipeline"
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.api_lambda,
    aws_iam_role_policy.api_lambda_permissions,
  ]

  tags = {
    Name = "${local.prefix}-api-handler"
  }
}

# ---------------------------------------------------------------------------
# IAM Role for API Lambda
# ---------------------------------------------------------------------------

resource "aws_iam_role" "api_lambda_exec" {
  name               = "${local.prefix}-api-lambda-exec"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

data "aws_iam_policy_document" "api_lambda_permissions" {
  # Generate presigned URLs for the source bucket
  statement {
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.source.arn}/*"]
  }

  # Read/write image metadata in DynamoDB
  statement {
    effect = "Allow"
    actions = [
      "dynamodb:PutItem",
      "dynamodb:GetItem",
      "dynamodb:Scan", # For querying by upload_id
      "dynamodb:UpdateItem",
    ]
    resources = [aws_dynamodb_table.image_metadata.arn]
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

resource "aws_iam_role_policy" "api_lambda_permissions" {
  name   = "${local.prefix}-api-lambda-permissions"
  role   = aws_iam_role.api_lambda_exec.id
  policy = data.aws_iam_policy_document.api_lambda_permissions.json
}
# ---------------------------------------------------------------------------
# API Gateway Integration and Routes
# ---------------------------------------------------------------------------

# Lambda permission for API Gateway to invoke API handler
resource "aws_lambda_permission" "api_gateway_invoke" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api_handler.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.image_upload.execution_arn}/*/*"
}

# API Gateway Integration with Lambda
resource "aws_apigatewayv2_integration" "api_handler" {
  api_id                 = aws_apigatewayv2_api.image_upload.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api_handler.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 10000 # 10 seconds to match Lambda timeout
}

# Route: POST /upload
resource "aws_apigatewayv2_route" "post_upload" {
  api_id    = aws_apigatewayv2_api.image_upload.id
  route_key = "POST /upload"
  target    = "integrations/${aws_apigatewayv2_integration.api_handler.id}"
}

# Route: GET /status/{uploadId}
resource "aws_apigatewayv2_route" "get_status" {
  api_id    = aws_apigatewayv2_api.image_upload.id
  route_key = "GET /status/{uploadId}"
  target    = "integrations/${aws_apigatewayv2_integration.api_handler.id}"
}
# ---------------------------------------------------------------------------
# Optional Lambda Authorizer (when API key authentication is enabled)
# ---------------------------------------------------------------------------

# CloudWatch Log Group for Authorizer Lambda
resource "aws_cloudwatch_log_group" "authorizer_lambda" {
  count             = var.enable_api_key ? 1 : 0
  name              = "/aws/lambda/${local.prefix}-api-authorizer"
  retention_in_days = var.lambda_log_retention_days
}

# Lambda Authorizer Function
resource "aws_lambda_function" "authorizer" {
  count            = var.enable_api_key ? 1 : 0
  function_name    = "${local.prefix}-api-authorizer"
  role             = aws_iam_role.authorizer_lambda_exec[0].arn
  handler          = "authorizer.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.lambda_zip.output_path
  source_code_hash = data.archive_file.lambda_zip.output_base64sha256
  memory_size      = 128 # Minimal memory for simple auth check
  timeout          = 5
  architectures    = [var.lambda_architecture]

  environment {
    variables = {
      API_KEY_PARAM = "/${local.prefix}/api-key"
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.authorizer_lambda[0],
    aws_iam_role_policy.authorizer_lambda_permissions[0],
  ]

  tags = {
    Name = "${local.prefix}-api-authorizer"
  }
}

# IAM Role for Authorizer Lambda
resource "aws_iam_role" "authorizer_lambda_exec" {
  count              = var.enable_api_key ? 1 : 0
  name               = "${local.prefix}-authorizer-lambda-exec"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

data "aws_iam_policy_document" "authorizer_lambda_permissions" {
  count = var.enable_api_key ? 1 : 0

  # Read API key from SSM Parameter Store
  statement {
    effect    = "Allow"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:*:*:parameter/${local.prefix}/api-key"]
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
}

resource "aws_iam_role_policy" "authorizer_lambda_permissions" {
  count  = var.enable_api_key ? 1 : 0
  name   = "${local.prefix}-authorizer-lambda-permissions"
  role   = aws_iam_role.authorizer_lambda_exec[0].id
  policy = data.aws_iam_policy_document.authorizer_lambda_permissions[0].json
}

# API Gateway Authorizer
resource "aws_apigatewayv2_authorizer" "api_key_auth" {
  count            = var.enable_api_key ? 1 : 0
  api_id           = aws_apigatewayv2_api.image_upload.id
  authorizer_type  = "REQUEST"
  authorizer_uri   = aws_lambda_function.authorizer[0].invoke_arn
  identity_sources = ["$request.header.X-Api-Key"]
  name             = "${local.prefix}-api-key-authorizer"

  authorizer_result_ttl_in_seconds = 300 # Cache for 5 minutes
}

# Lambda permission for API Gateway to invoke authorizer
resource "aws_lambda_permission" "authorizer_invoke" {
  count         = var.enable_api_key ? 1 : 0
  statement_id  = "AllowAPIGatewayInvokeAuthorizer"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.authorizer[0].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.image_upload.execution_arn}/authorizers/*"
}

# SSM Parameter for API Key (create placeholder, user should update)
resource "aws_ssm_parameter" "api_key" {
  count       = var.enable_api_key ? 1 : 0
  name        = "/${local.prefix}/api-key"
  description = "API key for image upload API authentication"
  type        = "SecureString"
  value       = "change-me-${random_id.suffix.hex}" # Placeholder value

  tags = {
    Name = "${local.prefix}-api-key"
  }

  lifecycle {
    ignore_changes = [value] # Don't overwrite if user updates the key
  }
}