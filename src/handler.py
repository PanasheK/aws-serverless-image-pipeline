"""
Serverless Image Processing Pipeline — Lambda Handler
------------------------------------------------------
Triggered by S3 PutObject events.
1. Downloads the uploaded image from the source bucket
2. Resizes it to thumbnail (200x200) and web (800x800) sizes
3. Uploads resized versions to the destination bucket
4. Stores metadata in DynamoDB
5. Publishes a notification to SNS
"""

import boto3
import json
import os
import io
import urllib.parse
from datetime import datetime, timezone
from PIL import Image
from aws_lambda_powertools import Logger, Tracer, Metrics
from aws_lambda_powertools.metrics import MetricUnit

logger = Logger(service="image-processor")
tracer = Tracer(service="image-processor")
metrics = Metrics(namespace="ServerlessImagePipeline", service="image-processor")

DESTINATION_BUCKET = os.environ["DESTINATION_BUCKET"]
DYNAMODB_TABLE     = os.environ["DYNAMODB_TABLE"]
SNS_TOPIC_ARN      = os.environ["SNS_TOPIC_ARN"]

SIZES = {
    "thumbnail": (200, 200),
    "web":       (800, 800),
}

# Initialize clients lazily to avoid issues during testing
_s3_client = None
_dynamodb = None
_sns_client = None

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

def get_sns_client():
    global _sns_client
    if _sns_client is None:
        _sns_client = boto3.client("sns")
    return _sns_client


@logger.inject_lambda_context(log_event=False)
@tracer.capture_lambda_handler
@metrics.log_metrics(capture_cold_start_metric=True)
def lambda_handler(event, context):
    """Entry point — processes each S3 record in the event."""
    results = []

    for record in event["Records"]:
        result = process_record(record)
        results.append(result)

    processed_count = sum(1 for r in results if r["status"] == "processed")
    metrics.add_metric(name="ImagesProcessed", unit=MetricUnit.Count, value=processed_count)

    logger.info("Processed %d image(s)", len(results))
    return {"statusCode": 200, "body": json.dumps(results)}


def process_record(record):
    source_bucket = record["s3"]["bucket"]["name"]
    object_key    = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
    file_size     = record["s3"]["object"].get("size", 0)

    logger.append_keys(source_bucket=source_bucket, object_key=object_key)
    logger.info("Processing s3://%s/%s", source_bucket, object_key)

    if not is_image(object_key):
        logger.warning("Skipping non-image file: %s", object_key)
        return {"key": object_key, "status": "skipped", "reason": "not an image"}

    with tracer.provider.in_subsegment("s3-download") as subsegment:
        image_bytes = download_image(source_bucket, object_key)
        subsegment.put_metadata("file_size_bytes", file_size)
    original_image = Image.open(io.BytesIO(image_bytes))
    original_format = original_image.format or "JPEG"
    original_size = original_image.size

    processed_keys = {}

    with tracer.provider.in_subsegment("resize-and-upload"):
        for size_name, dimensions in SIZES.items():
            resized_image = resize_image(original_image, dimensions)
            destination_key = build_destination_key(object_key, size_name)
            upload_image(resized_image, original_format, DESTINATION_BUCKET, destination_key)
            processed_keys[size_name] = destination_key
            logger.info("Uploaded %s variant to %s", size_name, destination_key)

    metadata = {
        "image_id":          object_key,
        "source_bucket":     source_bucket,
        "source_key":        object_key,
        "destination_bucket": DESTINATION_BUCKET,
        "original_width":    original_size[0],
        "original_height":   original_size[1],
        "original_format":   original_format,
        "file_size_bytes":   file_size,
        "processed_keys":    processed_keys,
        "processed_at":      datetime.now(timezone.utc).isoformat(),
        "status":            "processed",
    }
    with tracer.provider.in_subsegment("dynamodb-write"):
        save_metadata(metadata)

    publish_notification(object_key, processed_keys, original_size)

    return {"key": object_key, "status": "processed", "variants": processed_keys}


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def is_image(key: str) -> bool:
    """Return True if the S3 key looks like a supported image."""
    supported = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff"}
    ext = os.path.splitext(key.lower())[1]
    return ext in supported


def download_image(bucket: str, key: str) -> bytes:
    """Download an object from S3 and return its bytes."""
    s3_client = get_s3_client()
    response = s3_client.get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


def resize_image(image: Image.Image, dimensions: tuple) -> Image.Image:
    """Return a copy of image resized to fit within dimensions, preserving aspect ratio."""
    resized = image.copy()
    resized.thumbnail(dimensions, Image.LANCZOS)
    return resized


def upload_image(image: Image.Image, fmt: str, bucket: str, key: str) -> None:
    """Upload a PIL image to S3."""
    s3_client = get_s3_client()
    buffer = io.BytesIO()
    save_format = "JPEG" if fmt.upper() in ("JPG", "JPEG") else fmt.upper()
    image.save(buffer, format=save_format, optimize=True, quality=85)
    buffer.seek(0)

    content_type_map = {
        "JPEG": "image/jpeg",
        "PNG":  "image/png",
        "GIF":  "image/gif",
        "WEBP": "image/webp",
    }
    content_type = content_type_map.get(save_format, "image/jpeg")

    s3_client.put_object(
        Bucket=bucket,
        Key=key,
        Body=buffer,
        ContentType=content_type,
    )


def build_destination_key(original_key: str, size_name: str) -> str:
    """
    Build the destination S3 key for a given size variant.
    e.g. photos/dog.jpg -> processed/photos/dog_thumbnail.jpg
    """
    directory, filename = os.path.split(original_key)
    name, ext = os.path.splitext(filename)
    new_filename = f"{name}_{size_name}{ext}"
    if directory:
        return f"processed/{directory}/{new_filename}"
    return f"processed/{new_filename}"


def save_metadata(metadata: dict) -> None:
    """Persist image metadata to DynamoDB."""
    dynamodb = get_dynamodb()
    table = dynamodb.Table(DYNAMODB_TABLE)
    table.put_item(Item=metadata)
    logger.info("Metadata saved to DynamoDB for %s", metadata["image_id"])


def publish_notification(original_key: str, processed_keys: dict, original_size: tuple) -> None:
    """Publish a processing-complete notification to SNS."""
    sns_client = get_sns_client()
    message = {
        "event":       "IMAGE_PROCESSED",
        "source_key":  original_key,
        "variants":    processed_keys,
        "dimensions":  {"width": original_size[0], "height": original_size[1]},
        "timestamp":   datetime.now(timezone.utc).isoformat(),
    }
    sns_client.publish(
        TopicArn=SNS_TOPIC_ARN,
        Subject=f"Image processed: {original_key}",
        Message=json.dumps(message, indent=2),
    )
    logger.info("SNS notification published for %s", original_key)
