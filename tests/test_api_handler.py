"""
Tests for API Gateway Lambda Handler
-----------------------------------
Tests the API handler for upload requests and status checking.
"""

import json
import os
import pytest
from unittest.mock import MagicMock, patch, Mock
from datetime import datetime, timezone

# Set up test environment variables
os.environ["SOURCE_BUCKET"] = "test-source-bucket"
os.environ["DYNAMODB_TABLE"] = "test-image-metadata"
os.environ["URL_EXPIRY_SECONDS"] = "300"

# Import after setting environment variables
import src.api_handler as api


class TestAPIHandler:
    """Test cases for the main API handler routing."""
    
    def test_post_upload_route(self, lambda_context):
        """Test that POST /upload routes to upload handler."""
        event = {
            "requestContext": {"http": {"method": "POST"}},
            "rawPath": "/upload",
            "body": json.dumps({
                "filename": "test.jpg",
                "content_type": "image/jpeg",
                "file_size": 1024
            })
        }

        with patch.object(api, 'handle_upload_request') as mock_handler:
            mock_handler.return_value = {"statusCode": 200, "body": "{}"}

            result = api.lambda_handler(event, lambda_context)

            mock_handler.assert_called_once_with(event)
            assert result["statusCode"] == 200

    def test_get_status_route(self, lambda_context):
        """Test that GET /status/{id} routes to status handler."""
        upload_id = "test-upload-id"
        event = {
            "requestContext": {"http": {"method": "GET"}},
            "rawPath": f"/status/{upload_id}"
        }

        with patch.object(api, 'handle_status_request') as mock_handler:
            mock_handler.return_value = {"statusCode": 200, "body": "{}"}

            result = api.lambda_handler(event, lambda_context)

            mock_handler.assert_called_once_with(upload_id)
            assert result["statusCode"] == 200

    def test_unknown_route_returns_404(self, lambda_context):
        """Test that unknown routes return 404."""
        event = {
            "requestContext": {"http": {"method": "GET"}},
            "rawPath": "/unknown"
        }

        result = api.lambda_handler(event, lambda_context)
        
        assert result["statusCode"] == 404
        body = json.loads(result["body"])
        assert "error" in body


class TestValidation:
    """Test cases for request validation."""
    
    def test_valid_request_passes_validation(self):
        """Test that valid requests pass validation."""
        error = api.validate_upload_request(
            filename="test.jpg",
            content_type="image/jpeg",
            file_size=1024
        )
        assert error is None
    
    @pytest.mark.parametrize("content_type,expected_valid", [
        ("image/jpeg", True),
        ("image/png", True),
        ("image/gif", True),
        ("image/webp", True),
        ("image/bmp", True),
        ("image/tiff", True),
        ("application/pdf", False),
        ("video/mp4", False),
        ("text/plain", False),
    ])
    def test_content_type_validation(self, content_type, expected_valid):
        """Test content type validation."""
        error = api.validate_upload_request(
            filename="test.jpg",
            content_type=content_type,
            file_size=1024
        )
        
        if expected_valid:
            assert error is None
        else:
            assert error is not None
            assert "not supported" in error
    
    def test_empty_filename_rejected(self):
        """Test that empty filename is rejected."""
        error = api.validate_upload_request(
            filename="",
            content_type="image/jpeg",
            file_size=1024
        )
        assert error == "filename is required"
    
    def test_path_traversal_rejected(self):
        """Test that path traversal attempts are rejected."""
        for filename in ["../test.jpg", "dir/test.jpg", "dir\\test.jpg"]:
            error = api.validate_upload_request(
                filename=filename,
                content_type="image/jpeg",
                file_size=1024
            )
            assert error is not None
            assert "invalid characters" in error
    
    def test_file_size_validation(self):
        """Test file size validation."""
        # Valid size
        error = api.validate_upload_request("test.jpg", "image/jpeg", 1024)
        assert error is None
        
        # Zero size
        error = api.validate_upload_request("test.jpg", "image/jpeg", 0)
        assert error is not None
        assert "positive integer" in error
        
        # Negative size
        error = api.validate_upload_request("test.jpg", "image/jpeg", -1)
        assert error is not None
        assert "positive integer" in error
        
        # Too large
        error = api.validate_upload_request("test.jpg", "image/jpeg", 11 * 1024 * 1024)
        assert error is not None
        assert "exceeds maximum" in error
        
        # Non-integer
        error = api.validate_upload_request("test.jpg", "image/jpeg", "1024")
        assert error is not None
        assert "positive integer" in error


class TestUploadHandler:
    """Test cases for upload request handling."""
    
    @patch('src.api_handler.get_s3_client')
    @patch('src.api_handler.get_dynamodb')
    def test_successful_upload_request(self, mock_dynamodb, mock_s3_client):
        """Test successful upload request processing."""
        # Mock S3 client
        mock_s3 = Mock()
        mock_s3.generate_presigned_url.return_value = "https://test-presigned-url"
        mock_s3_client.return_value = mock_s3
        
        # Mock DynamoDB
        mock_table = Mock()
        mock_dynamodb_resource = Mock()
        mock_dynamodb_resource.Table.return_value = mock_table
        mock_dynamodb.return_value = mock_dynamodb_resource
        
        event = {
            "body": json.dumps({
                "filename": "test.jpg",
                "content_type": "image/jpeg",
                "file_size": 1024
            })
        }
        
        result = api.handle_upload_request(event)
        
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert "upload_id" in body
        assert "upload_url" in body
        assert "expires_in" in body
        assert body["expires_in"] == 300
        
        # Verify S3 presigned URL was generated
        mock_s3.generate_presigned_url.assert_called_once()
        
        # Verify DynamoDB record was created
        mock_table.put_item.assert_called_once()
    
    def test_invalid_json_returns_400(self):
        """Test that invalid JSON returns 400 error."""
        event = {"body": "invalid json"}
        
        result = api.handle_upload_request(event)
        
        assert result["statusCode"] == 400
        body = json.loads(result["body"])
        assert "Invalid JSON" in body["error"]
    
    def test_validation_failure_returns_400(self):
        """Test that validation failures return 400 error."""
        event = {
            "body": json.dumps({
                "filename": "",  # Invalid filename
                "content_type": "image/jpeg",
                "file_size": 1024
            })
        }
        
        result = api.handle_upload_request(event)
        
        assert result["statusCode"] == 400
        body = json.loads(result["body"])
        assert "filename is required" in body["error"]


class TestStatusHandler:
    """Test cases for status request handling."""
    
    @patch('src.api_handler.get_upload_record_by_upload_id')
    def test_status_found_pending(self, mock_get_record):
        """Test status check for pending upload."""
        upload_id = "test-upload-id"
        mock_record = {
            "upload_id": upload_id,
            "status": "pending",
            "filename": "test.jpg",
            "created_at": "2024-01-01T00:00:00Z"
        }
        mock_get_record.return_value = mock_record
        
        result = api.handle_status_request(upload_id)
        
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["upload_id"] == upload_id
        assert body["status"] == "pending"
        assert body["filename"] == "test.jpg"
        assert "variants" not in body  # No variants for pending
    
    @patch('src.api_handler.get_upload_record_by_upload_id')
    def test_status_found_processed(self, mock_get_record):
        """Test status check for processed upload."""
        upload_id = "test-upload-id"
        mock_record = {
            "upload_id": upload_id,
            "status": "processed",
            "filename": "test.jpg",
            "created_at": "2024-01-01T00:00:00Z",
            "processed_at": "2024-01-01T00:01:00Z",
            "processed_keys": {
                "thumbnail": "processed/test_thumbnail.jpg",
                "web": "processed/test_web.jpg"
            }
        }
        mock_get_record.return_value = mock_record
        
        result = api.handle_status_request(upload_id)
        
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["upload_id"] == upload_id
        assert body["status"] == "processed"
        assert body["processed_at"] == "2024-01-01T00:01:00Z"
        assert "variants" in body
        assert body["variants"]["thumbnail"] == "processed/test_thumbnail.jpg"
    
    @patch('src.api_handler.get_upload_record_by_upload_id')
    def test_status_not_found(self, mock_get_record):
        """Test status check for non-existent upload."""
        mock_get_record.return_value = None
        
        result = api.handle_status_request("non-existent-id")
        
        assert result["statusCode"] == 404
        body = json.loads(result["body"])
        assert "Upload not found" in body["error"]
    
    def test_invalid_upload_id_format(self):
        """Test that invalid upload ID format returns 400."""
        # Test empty upload_id
        result = api.handle_status_request("")
        
        assert result["statusCode"] == 400
        body = json.loads(result["body"])
        assert "Invalid upload_id format" in body["error"]


class TestUtilities:
    """Test cases for utility functions."""
    
    def test_respond_function(self):
        """Test the respond utility function."""
        result = api.respond(200, {"message": "success"})
        
        assert result["statusCode"] == 200
        assert result["headers"]["Content-Type"] == "application/json"
        assert "Access-Control-Allow-Origin" in result["headers"]
        
        body = json.loads(result["body"])
        assert body["message"] == "success"
    
    @patch('src.api_handler.get_s3_client')
    def test_generate_presigned_url(self, mock_s3_client):
        """Test presigned URL generation."""
        mock_s3 = Mock()
        mock_s3.generate_presigned_url.return_value = "https://test-url"
        mock_s3_client.return_value = mock_s3
        
        result = api.generate_presigned_upload_url("test/key.jpg", "image/jpeg")
        
        assert result == "https://test-url"
        mock_s3.generate_presigned_url.assert_called_once_with(
            "put_object",
            Params={
                "Bucket": "test-source-bucket",
                "Key": "test/key.jpg",
                "ContentType": "image/jpeg"
            },
            ExpiresIn=300
        )