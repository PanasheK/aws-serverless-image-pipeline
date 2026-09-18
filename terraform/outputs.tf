output "source_bucket_name" {
  description = "Upload images to this S3 bucket under the uploads/ prefix"
  value       = aws_s3_bucket.source.bucket
}

output "destination_bucket_name" {
  description = "Processed/resized images are stored here"
  value       = aws_s3_bucket.destination.bucket
}

output "lambda_function_name" {
  description = "Name of the image processor Lambda function"
  value       = aws_lambda_function.image_processor.function_name
}

output "lambda_function_arn" {
  description = "ARN of the image processor Lambda function"
  value       = aws_lambda_function.image_processor.arn
}

output "dynamodb_table_name" {
  description = "DynamoDB table where image metadata is stored"
  value       = aws_dynamodb_table.image_metadata.name
}

output "sns_topic_arn" {
  description = "SNS topic ARN for image-processed notifications"
  value       = aws_sns_topic.image_processed.arn
}

output "cloudwatch_log_group" {
  description = "CloudWatch Log Group for Lambda function logs"
  value       = aws_cloudwatch_log_group.lambda.name
}

output "test_upload_command" {
  description = "Quick test — run this after deploy to trigger the pipeline"
  value       = "aws s3 cp test.jpg s3://${aws_s3_bucket.source.bucket}/uploads/test.jpg"
}

# ---------------------------------------------------------------------------
# API Gateway Outputs
# ---------------------------------------------------------------------------

output "api_endpoint" {
  description = "API Gateway endpoint URL"
  value       = "${aws_apigatewayv2_api.image_upload.api_endpoint}/${var.environment}"
}

output "api_upload_url" {
  description = "API endpoint for requesting upload presigned URLs"
  value       = "${aws_apigatewayv2_api.image_upload.api_endpoint}/${var.environment}/upload"
}

output "api_status_url" {
  description = "API endpoint for checking upload status (append /{uploadId})"
  value       = "${aws_apigatewayv2_api.image_upload.api_endpoint}/${var.environment}/status"
}

output "api_test_curl_command" {
  description = "Example curl command to test the upload API"
  value       = <<-EOT
    curl -X POST ${aws_apigatewayv2_api.image_upload.api_endpoint}/${var.environment}/upload \
      -H "Content-Type: application/json" \
      -d '{"filename":"test.jpg","content_type":"image/jpeg","file_size":204800}'
  EOT
}
