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
import logging
import os
import uuid
from datetime import datetime, timezone, timedelta

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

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

# Initialize AWS clients lazily
_s3_client = None
_dynamodb = None

def get_s3_client():
    """Get S3 client with lazy initialization."""
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3")
    return _s3_client

def get_dynamodb():
    """Get DynamoDB resource with lazy initialization."""
    global _dynamodb
    if _dynamodb is None:
        _dynamodb = boto3.resource("dynamodb")
    return _dynamodb


def lambda_handler(event, context):
    """
    Main Lambda handler - routes requests to appropriate handlers.
    
    Args:
        event: API Gateway event (payload format version 2.0)
        context: Lambda context object
        
    Returns:
        dict: HTTP response with statusCode, headers, and body
    """
    try:
        # Extract request details from API Gateway event
        method = event["requestContext"]["http"]["method"]
        path = event["rawPath"]
        
        logger.info(f"Processing {method} request to {path}")
        
        # Route requests to appropriate handlers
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
    """
    Handle POST /upload requests to generate presigned URLs.
    
    Args:
        event: API Gateway event containing request body
        
    Returns:
        dict: HTTP response with presigned URL or error
    """
    try:
        # Parse request body
        body = json.loads(event.get("body", "{}"))
        
        # Extract and clean parameters
        filename = body.get("filename", "").strip()
        content_type = body.get("content_type", "").strip().lower()
        file_size = body.get("file_size", 0)
        
        # Validate request parameters
        error = validate_upload_request(filename, content_type, file_size)
        if error:
            logger.warning(f"Upload request validation failed: {error}")
            return respond(400, {"error": error})
        
        # Generate unique upload ID and S3 key
        upload_id = str(uuid.uuid4())
        s3_key = f"uploads/{upload_id}/{filename}"
        
        # Generate presigned URL for S3 upload
        presigned_url = generate_presigned_upload_url(s3_key, content_type)
        
        # Create pending record in DynamoDB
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
    """
    Handle GET /status/{uploadId} requests to check processing status.
    
    Args:
        upload_id: UUID of the upload to check status for
        
    Returns:
        dict: HTTP response with status information or error
    """
    try:
        # Validate upload_id format (basic check for non-empty)
        if not upload_id or not upload_id.strip():
            return respond(400, {"error": "Invalid upload_id format"})
        
        # Query DynamoDB for the record
        record = get_upload_record_by_upload_id(upload_id)
        
        if not record:
            return respond(404, {"error": "Upload not found"})
        
        # Build response based on record status
        response_data = {
            "upload_id": record["upload_id"],
            "status": record["status"],
            "filename": record.get("filename", ""),
            "created_at": record.get("created_at", "")
        }
        
        # Add processed_at if available
        if "processed_at" in record:
            response_data["processed_at"] = record["processed_at"]
        
        # Add variants if status is processed
        if record["status"] == "processed" and "processed_keys" in record:
            response_data["variants"] = record["processed_keys"]
        
        return respond(200, response_data)
        
    except Exception as e:
        logger.error(f"Error in handle_status_request: {str(e)}", exc_info=True)
        return respond(500, {"error": "Internal server error"})


def respond(status_code, body):
    """
    Create a standardized HTTP response.
    
    Args:
        status_code: HTTP status code
        body: Response body (will be JSON encoded)
        
    Returns:
        dict: API Gateway response format
    """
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
    """
    Validate upload request parameters.
    
    Args:
        filename: Name of the file to upload
        content_type: MIME type of the file
        file_size: Size of the file in bytes
        
    Returns:
        str: Error message if validation fails, None if valid
    """
    # Validate filename
    if not filename:
        return "filename is required"
    
    # Check for path traversal attempts
    if ".." in filename or "/" in filename or "\\" in filename:
        return "filename contains invalid characters"
    
    # Validate content type
    if content_type not in ALLOWED_CONTENT_TYPES:
        return f"content_type '{content_type}' is not supported. Allowed types: {', '.join(sorted(ALLOWED_CONTENT_TYPES))}"
    
    # Validate file size
    if not isinstance(file_size, int) or file_size <= 0:
        return "file_size must be a positive integer"
    
    if file_size > MAX_FILE_SIZE_BYTES:
        return f"file_size exceeds maximum allowed size of {MAX_FILE_SIZE_BYTES} bytes (10 MB)"
    
    return None


def generate_presigned_upload_url(s3_key, content_type):
    """
    Generate a presigned URL for uploading to S3.
    
    Args:
        s3_key: S3 object key for the upload
        content_type: MIME type of the file
        
    Returns:
        str: Presigned URL for PUT upload to S3
    """
    try:
        s3_client = get_s3_client()
        
        # Generate presigned URL with PUT method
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
    """
    Create a pending record in DynamoDB for upload tracking.
    
    Args:
        upload_id: Unique identifier for the upload
        s3_key: S3 object key where the file will be uploaded
        filename: Original filename
    """
    try:
        dynamodb = get_dynamodb()
        table = dynamodb.Table(DYNAMODB_TABLE)
        
        # Create record with pending status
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
    """
    Query DynamoDB to find a record by upload_id.
    
    Since upload_id is not the primary key, we need to scan the table.
    In a production system, you might want to add a GSI on upload_id.
    
    Args:
        upload_id: The upload_id to search for
        
    Returns:
        dict: DynamoDB record if found, None otherwise
    """
    try:
        dynamodb = get_dynamodb()
        table = dynamodb.Table(DYNAMODB_TABLE)
        
        # Scan table for upload_id (not optimal, but works for demo)
        # In production, consider adding a GSI on upload_id
        response = table.scan(
            FilterExpression="upload_id = :upload_id",
            ExpressionAttributeValues={":upload_id": upload_id}
        )
        
        items = response.get("Items", [])
        if items:
            logger.info(f"Found record for upload_id: {upload_id}")
            return items[0]  # Return first match
        
        logger.info(f"No record found for upload_id: {upload_id}")
        return None
        
    except Exception as e:
        logger.error(f"Failed to query DynamoDB: {str(e)}", exc_info=True)
        raise