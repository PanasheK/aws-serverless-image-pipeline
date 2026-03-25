#!/bin/bash
set -e

# Terraform Backend Setup Script
# Creates S3 bucket and DynamoDB table for Terraform remote state

# Configuration
BUCKET_NAME="terraform-state-$(whoami)-$(date +%s)"
TABLE_NAME="terraform-state-lock"
AWS_REGION="us-east-1"

echo "Creating Terraform backend resources..."
echo "Bucket: $BUCKET_NAME"
echo "Table: $TABLE_NAME"
echo "Region: $AWS_REGION"

# Create S3 bucket for state
echo "Creating S3 bucket..."
aws s3 mb s3://$BUCKET_NAME --region $AWS_REGION

# Enable versioning
echo "Enabling S3 versioning..."
aws s3api put-bucket-versioning \
    --bucket $BUCKET_NAME \
    --versioning-configuration Status=Enabled

# Enable encryption
echo "Enabling S3 encryption..."
aws s3api put-bucket-encryption \
    --bucket $BUCKET_NAME \
    --server-side-encryption-configuration '{
        "Rules": [
            {
                "ApplyServerSideEncryptionByDefault": {
                    "SSEAlgorithm": "AES256"
                }
            }
        ]
    }'

# Block public access
echo "Blocking public access..."
aws s3api put-public-access-block \
    --bucket $BUCKET_NAME \
    --public-access-block-configuration \
        BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

# Create DynamoDB table for locking (if it doesn't exist)
if aws dynamodb describe-table --table-name $TABLE_NAME --region $AWS_REGION >/dev/null 2>&1; then
    echo "✓ DynamoDB table already exists"
else
    echo "Creating DynamoDB table..."
    aws dynamodb create-table \
        --table-name $TABLE_NAME \
        --attribute-definitions AttributeName=LockID,AttributeType=S \
        --key-schema AttributeName=LockID,KeyType=HASH \
        --billing-mode PAY_PER_REQUEST \
        --region $AWS_REGION
    
    echo "Waiting for table to be active..."
    aws dynamodb wait table-exists --table-name $TABLE_NAME --region $AWS_REGION
    echo "✓ DynamoDB table created"
fi

echo ""
echo "✅ Terraform backend setup complete!"
echo ""
echo "Add this configuration to terraform/versions.tf:"
echo ""
echo "backend \"s3\" {"
echo "  bucket         = \"$BUCKET_NAME\""
echo "  key            = \"image-pipeline/terraform.tfstate\""
echo "  region         = \"$AWS_REGION\""
echo "  dynamodb_table = \"$TABLE_NAME\""
echo "  encrypt        = true"
echo "}"