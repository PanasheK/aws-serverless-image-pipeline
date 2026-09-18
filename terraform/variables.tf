variable "aws_region" {
  description = "AWS region to deploy into"
  type        = string
  default     = "eu-west-1"
}

variable "project_name" {
  description = "Short name used to prefix all resource names"
  type        = string
  default     = "img-pipeline"
}

variable "environment" {
  description = "Deployment environment (dev | staging | prod)"
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "owner" {
  description = "Your name or handle — used in resource tags"
  type        = string
  default     = "community-builder"
}

variable "lambda_memory_mb" {
  description = "Lambda function memory in MB (more memory = faster image processing). 1024MB was chosen after running AWS Lambda Power Tuning against this workload — see Part 4 of the article series."
  type        = number
  default     = 1024

  validation {
    condition     = var.lambda_memory_mb >= 128 && var.lambda_memory_mb <= 10240
    error_message = "Lambda memory must be between 128 MB and 10240 MB."
  }
}

variable "lambda_architecture" {
  description = "Instruction set architecture for all Lambda functions. arm64 (Graviton2) is ~20% cheaper per GB-second than x86_64 for this workload."
  type        = string
  default     = "arm64"

  validation {
    condition     = contains(["arm64", "x86_64"], var.lambda_architecture)
    error_message = "lambda_architecture must be either \"arm64\" or \"x86_64\"."
  }
}

variable "lambda_timeout_seconds" {
  description = "Lambda function timeout in seconds"
  type        = number
  default     = 30
}

variable "lambda_log_retention_days" {
  description = "Number of days to retain Lambda CloudWatch logs"
  type        = number
  default     = 14
}

variable "dynamodb_billing_mode" {
  description = "DynamoDB billing mode (PAY_PER_REQUEST recommended for variable workloads)"
  type        = string
  default     = "PAY_PER_REQUEST"
}

variable "notification_email" {
  description = "Email address to receive SNS image-processed notifications (leave empty to skip)"
  type        = string
  default     = ""
}

variable "allowed_image_types" {
  description = "S3 key prefixes that trigger Lambda (restrict to specific folders if needed)"
  type        = list(string)
  default     = ["uploads/"]
}

variable "cors_allowed_origins" {
  description = "List of allowed origins for CORS (use ['*'] for all origins)"
  type        = list(string)
  default     = ["*"]
}

variable "presigned_url_expiry_seconds" {
  description = "Expiry time for presigned URLs in seconds"
  type        = number
  default     = 300

  validation {
    condition     = var.presigned_url_expiry_seconds >= 60 && var.presigned_url_expiry_seconds <= 3600
    error_message = "Presigned URL expiry must be between 60 seconds and 1 hour."
  }
}

variable "enable_api_key" {
  description = "Enable API key authentication via Lambda authorizer"
  type        = bool
  default     = false
}
