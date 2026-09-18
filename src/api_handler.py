"""
API Gateway Lambda Handler for Serverless Image Pipeline
-------------------------------------------------------
Handles API requests for image upload presigned URLs and status checking.
Routes:
- POST /upload - Request presigned URL for image upload
- GET /status/{uploadId} - Check processing status of uploaded image
"""

import boto3
import json
import os
import uuid
from datetime import datetime, timezone, timedelta
from aws_lambda_powertools import Logger, Tracer, Metrics
from aws_lambda_powertools.metrics import MetricUnit

# Structured logging, tracing and metrics
logger = Logger(service="api-handler")
tracer = Tracer(service="api-handler")
metrics = Metrics(namespace="ServerlessImagePipeline", service="api-handler")

# Environment variables
SOURCE_BUCKET = os.environ["SOURCE_BUCKET"]
DYNAMODB_TABLE = os.environ["DYNAMODB_TABLE"]
URL_EXPIRY_SECONDS = int(os.environ.get("URL_EXPIRY_SECONDS", "300"))

# Allowed content types for image uploads
ALLOWED_CONTENT_TYPES = {
    "image/jpeg", "image/png", "image/gif",
    "image/webp", "image/bmp", "image/tiff",
}

# Maximum file size (10MB)
MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024

_s3_client = None
_dynamodb = None

def get_s3_client():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3")
    return _s3_client

def get_dynamodb():
    global _dynamodb
    if _dynamodb is None:
        _dynamodb = boto3.resource("dynamodb")
    return _dynamodb


@logger.inject_lambda_context(log_event=False)
@tracer.capture_lambda_handler
@metrics.log_metrics(capture_cold_start_metric=True)
def lambda_handler(event, context):
    """Routes API Gateway events (payload format v2.0) to the matching handler."""
    try:
        method = event["requestContext"]["http"]["method"]
        path = event["rawPath"]

        logger.append_keys(http_method=method, path=path)
        logger.info(f"Processing {method} request to {path}")

        if method == "POST" and path == "/upload":
            return handle_upload_request(event)
        elif method == "GET" and path.startswith("/status/"):
            upload_id = path.split("/status/")[-1]
            return handle_status_request(upload_id)
        else:
            return respond(404, {"error": "Not found"})
            
    except Exception as e:
        logger.error(f"Unexpected error in lambda_handler: {str(e)}", exc_info=True)
        return respond(500, {"error": "Internal server error"})


def handle_upload_request(event):
    """Validate a POST /upload request and return a presigned S3 upload URL."""
    try:
        body = json.loads(event.get("body", "{}"))

        filename = body.get("filename", "").strip()
        content_type = body.get("content_type", "").strip().lower()
        file_size = body.get("file_size", 0)

        error = validate_upload_request(filename, content_type, file_size)
        if error:
            metrics.add_metric(name="ValidationFailure", unit=MetricUnit.Count, value=1)
            logger.warning(f"Upload request validation failed: {error}")
            return respond(400, {"error": error})

        upload_id = str(uuid.uuid4())
        s3_key = f"uploads/{upload_id}/{filename}"
        logger.append_keys(upload_id=upload_id)

        with tracer.provider.in_subsegment("generate-presigned-url"):
            presigned_url = generate_presigned_upload_url(s3_key, content_type)

        with tracer.provider.in_subsegment("dynamodb-write"):
            create_pending_record(upload_id, s3_key, filename)

        return respond(200, {
            "upload_id": upload_id,
            "upload_url": presigned_url,
            "expires_in": URL_EXPIRY_SECONDS
        })
        
    except json.JSONDecodeError:
        logger.warning("Invalid JSON in request body")
        return respond(400, {"error": "Invalid JSON in request body"})
    except Exception as e:
        logger.error(f"Error in handle_upload_request: {str(e)}", exc_info=True)
        return respond(500, {"error": "Internal server error"})


def handle_status_request(upload_id):
    """Look up processing status for a given upload_id."""
    try:
        if not upload_id or not upload_id.strip():
            return respond(400, {"error": "Invalid upload_id format"})

        logger.append_keys(upload_id=upload_id)

        with tracer.provider.in_subsegment("dynamodb-query"):
            record = get_upload_record_by_upload_id(upload_id)

        if not record:
            return respond(404, {"error": "Upload not found"})

        response_data = {
            "upload_id": record["upload_id"],
            "status": record["status"],
            "filename": record.get("filename", ""),
            "created_at": record.get("created_at", "")
        }

        if "processed_at" in record:
            response_data["processed_at"] = record["processed_at"]

        if record["status"] == "processed" and "processed_keys" in record:
            response_data["variants"] = record["processed_keys"]

        return respond(200, response_data)
        
    except Exception as e:
        logger.error(f"Error in handle_status_request: {str(e)}", exc_info=True)
        return respond(500, {"error": "Internal server error"})


def respond(status_code, body):
    """Build an API Gateway proxy response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",  # Will be configured via CORS
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, X-Api-Key"
        },
        "body": json.dumps(body)
    }


def validate_upload_request(filename, content_type, file_size):
    """Return an error message if the request is invalid, otherwise None."""
    if not filename:
        return "filename is required"

    # Reject path separators/traversal — filename becomes part of the S3 key
    if ".." in filename or "/" in filename or "\\" in filename:
        return "filename contains invalid characters"

    if content_type not in ALLOWED_CONTENT_TYPES:
        return f"content_type '{content_type}' is not supported. Allowed types: {', '.join(sorted(ALLOWED_CONTENT_TYPES))}"

    if not isinstance(file_size, int) or file_size <= 0:
        return "file_size must be a positive integer"
    
    if file_size > MAX_FILE_SIZE_BYTES:
        return f"file_size exceeds maximum allowed size of {MAX_FILE_SIZE_BYTES} bytes (10 MB)"
    
    return None


def generate_presigned_upload_url(s3_key, content_type):
    """Generate a presigned PUT URL for uploading to the source bucket."""
    try:
        s3_client = get_s3_client()

        presigned_url = s3_client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": SOURCE_BUCKET,
                "Key": s3_key,
                "ContentType": content_type
            },
            ExpiresIn=URL_EXPIRY_SECONDS
        )

        logger.info(f"Generated presigned URL for key: {s3_key}")
        return presigned_url

    except Exception as e:
        logger.error(f"Failed to generate presigned URL: {str(e)}", exc_info=True)
        raise


def create_pending_record(upload_id, s3_key, filename):
    """Create a pending upload-tracking record in DynamoDB."""
    try:
        dynamodb = get_dynamodb()
        table = dynamodb.Table(DYNAMODB_TABLE)

        now = datetime.now(timezone.utc)
        expires_at = int((now + timedelta(days=1)).timestamp())
        
        item = {
            "image_id": s3_key,  # Primary key - matches existing schema
            "upload_id": upload_id,
            "status": "pending",
            "filename": filename,
            "created_at": now.isoformat(),
            "expires_at": expires_at
        }
        
        table.put_item(Item=item)
        logger.info(f"Created pending record for upload_id: {upload_id}")
        
    except Exception as e:
        logger.error(f"Failed to create DynamoDB record: {str(e)}", exc_info=True)
        raise


def get_upload_record_by_upload_id(upload_id):
    """Find a record by upload_id, returning None if not found."""
    try:
        dynamodb = get_dynamodb()
        table = dynamodb.Table(DYNAMODB_TABLE)

        # upload_id isn't the table's primary key, so this scans rather than
        # gets directly. Fine at current volume; add a GSI on upload_id if
        # this ever shows up as a cost or latency problem.
        response = table.scan(
            FilterExpression="upload_id = :upload_id",
            ExpressionAttributeValues={":upload_id": upload_id}
        )
        
        items = response.get("Items", [])
        if items:
            logger.info(f"Found record for upload_id: {upload_id}")
            return items[0]
        
        logger.info(f"No record found for upload_id: {upload_id}")
        return None
        
    except Exception as e:
        logger.error(f"Failed to query DynamoDB: {str(e)}", exc_info=True)
        raise