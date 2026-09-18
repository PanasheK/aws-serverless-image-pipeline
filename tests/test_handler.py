"""
Unit tests for the image processing Lambda handler.
Run with: pytest tests/ -v
"""

import io
import json
import os
import pytest
from unittest.mock import MagicMock, patch, call
from PIL import Image

# Set required env vars before importing handler
os.environ["DESTINATION_BUCKET"] = "test-destination-bucket"
os.environ["DYNAMODB_TABLE"]     = "test-image-metadata"
os.environ["SNS_TOPIC_ARN"]      = "arn:aws:sns:us-east-1:123456789:test-topic"

import src.handler as handler


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def make_s3_event(bucket="test-source-bucket", key="photos/dog.jpg", size=102400):
    """Build a minimal S3 PutObject event."""
    return {
        "Records": [
            {
                "s3": {
                    "bucket": {"name": bucket},
                    "object": {"key": key, "size": size},
                }
            }
        ]
    }


def make_png_bytes(width=1200, height=900, color=(255, 0, 0)):
    """Return raw bytes of a simple PNG image."""
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf.read()


# ---------------------------------------------------------------------------
# is_image
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key,expected", [
    ("photos/dog.jpg",   True),
    ("photos/cat.PNG",   True),
    ("photos/logo.webp", True),
    ("docs/report.pdf",  False),
    ("data/dump.csv",    False),
    ("video.mp4",        False),
])
def test_is_image(key, expected):
    assert handler.is_image(key) == expected


# ---------------------------------------------------------------------------
# build_destination_key
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("original_key,size_name,expected", [
    ("dog.jpg",          "thumbnail", "processed/dog_thumbnail.jpg"),
    ("dog.jpg",          "web",       "processed/dog_web.jpg"),
    ("photos/dog.jpg",   "thumbnail", "processed/photos/dog_thumbnail.jpg"),
    ("a/b/c/image.png",  "web",       "processed/a/b/c/image_web.png"),
])
def test_build_destination_key(original_key, size_name, expected):
    assert handler.build_destination_key(original_key, size_name) == expected


# ---------------------------------------------------------------------------
# resize_image
# ---------------------------------------------------------------------------

def test_resize_image_thumbnail():
    original = Image.new("RGB", (2000, 1500))
    resized  = handler.resize_image(original, (200, 200))
    assert resized.width  <= 200
    assert resized.height <= 200


def test_resize_image_preserves_aspect_ratio():
    original = Image.new("RGB", (1000, 500))   # 2:1 ratio
    resized  = handler.resize_image(original, (200, 200))
    ratio_before = original.width  / original.height
    ratio_after  = resized.width   / resized.height
    assert abs(ratio_before - ratio_after) < 0.01


def test_resize_image_small_image_unchanged():
    """Images smaller than target should not be upscaled."""
    original = Image.new("RGB", (100, 80))
    resized  = handler.resize_image(original, (200, 200))
    assert resized.width  <= 100
    assert resized.height <= 80


# ---------------------------------------------------------------------------
# process_record — full integration mock
# ---------------------------------------------------------------------------

@patch("src.handler.publish_notification")
@patch("src.handler.save_metadata")
@patch("src.handler.upload_image")
@patch("src.handler.download_image")
def test_process_record_jpeg(mock_download, mock_upload, mock_save, mock_notify):
    png_bytes = make_png_bytes()
    mock_download.return_value = png_bytes

    record = make_s3_event()["Records"][0]
    result = handler.process_record(record)

    assert result["status"] == "processed"
    assert "thumbnail" in result["variants"]
    assert "web"       in result["variants"]
    assert mock_upload.call_count == 2
    mock_save.assert_called_once()
    mock_notify.assert_called_once()


@patch("src.handler.publish_notification")
@patch("src.handler.save_metadata")
@patch("src.handler.upload_image")
@patch("src.handler.download_image")
def test_process_record_skips_non_image(mock_download, mock_upload, mock_save, mock_notify):
    record = make_s3_event(key="documents/report.pdf")["Records"][0]
    result = handler.process_record(record)

    assert result["status"] == "skipped"
    mock_download.assert_not_called()
    mock_upload.assert_not_called()
    mock_save.assert_not_called()
    mock_notify.assert_not_called()


# ---------------------------------------------------------------------------
# lambda_handler
# ---------------------------------------------------------------------------

@patch("src.handler.process_record")
def test_lambda_handler_calls_process_for_each_record(mock_process, lambda_context):
    mock_process.return_value = {"status": "processed"}
    event = {
        "Records": [
            {"s3": {"bucket": {"name": "b"}, "object": {"key": "img1.jpg", "size": 0}}},
            {"s3": {"bucket": {"name": "b"}, "object": {"key": "img2.jpg", "size": 0}}},
        ]
    }
    response = handler.lambda_handler(event, lambda_context)
    assert response["statusCode"] == 200
    assert mock_process.call_count == 2
