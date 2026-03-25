# Deployment Guide

This guide walks you through deploying the AWS Serverless Image Pipeline without storing any secrets in your repository.

## Prerequisites

- AWS account with programmatic access
- Terraform >= 1.6
- Python 3.12
- GitHub repository with Actions enabled

## Step 1: Set up AWS OIDC for GitHub Actions

This allows GitHub Actions to authenticate with AWS without storing long-lived credentials.

### 1.1 Create OIDC Identity Provider

```bash
aws iam create-open-id-connect-provider \
  --url https://token.actions.githubusercontent.com \
  --client-id-list sts.amazonaws.com \
  --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1
```

### 1.2 Create IAM Role for GitHub Actions

Create `github-actions-role-trust-policy.json`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::YOUR_ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRole",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
        },
        "StringLike": {
          "token.actions.githubusercontent.com:sub": "repo:YOUR_GITHUB_USERNAME/aws-serverless-image-pipeline:*"
        }
      }
    }
  ]
}
```

Replace `YOUR_ACCOUNT_ID` and `YOUR_GITHUB_USERNAME` with your values.

Create the role:

```bash
aws iam create-role \
  --role-name GitHubActionsImagePipeline \
  --assume-role-policy-document file://github-actions-role-trust-policy.json
```

### 1.3 Attach Permissions Policy

```bash
aws iam attach-role-policy \
  --role-name GitHubActionsImagePipeline \
  --policy-arn arn:aws:iam::aws:policy/PowerUserAccess
```

> **Note**: PowerUserAccess is used for simplicity. In production, create a custom policy with minimal permissions.

## Step 2: Configure GitHub Repository Secrets

Add these secrets to your GitHub repository (Settings → Secrets and variables → Actions):

- `AWS_ROLE_ARN`: `arn:aws:iam::YOUR_ACCOUNT_ID:role/GitHubActionsImagePipeline`

## Step 3: Set up Terraform Backend (Optional but Recommended)

### 3.1 Create S3 Bucket for State

```bash
aws s3 mb s3://your-terraform-state-bucket-unique-name
aws s3api put-bucket-versioning \
  --bucket your-terraform-state-bucket-unique-name \
  --versioning-configuration Status=Enabled
```

### 3.2 Create DynamoDB Table for State Locking

```bash
aws dynamodb create-table \
  --table-name terraform-state-lock \
  --attribute-definitions AttributeName=LockID,AttributeType=S \
  --key-schema AttributeName=LockID,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST
```

### 3.3 Update terraform/versions.tf

Uncomment and update the backend configuration:

```hcl
backend "s3" {
  bucket         = "your-terraform-state-bucket-unique-name"
  key            = "image-pipeline/terraform.tfstate"
  region         = "us-east-1"
  dynamodb_table = "terraform-state-lock"
  encrypt        = true
}
```

## Step 4: Deploy

### 4.1 Local Deployment (Development)

```bash
cd terraform
terraform init
terraform plan -var="environment=dev"
terraform apply -var="environment=dev"
```

### 4.2 GitHub Actions Deployment

1. Push your code to the `main` branch
2. GitHub Actions will automatically deploy to the `dev` environment
3. For other environments, use the manual workflow dispatch

## Step 5: Test the Pipeline

After deployment, use the test command from Terraform outputs:

```bash
# Get the command from terraform output
terraform output test_upload_command

# Example output:
# aws s3 cp test.jpg s3://img-pipeline-dev-source-a1b2c3d4/uploads/test.jpg

# Upload a test image
aws s3 cp your-image.jpg s3://YOUR_SOURCE_BUCKET/uploads/test.jpg

# Verify processing
aws s3 ls s3://YOUR_DESTINATION_BUCKET/processed/uploads/
```

## Step 6: Monitor

- **CloudWatch Logs**: `/aws/lambda/img-pipeline-dev-image-processor`
- **DynamoDB**: Check the image metadata table
- **SNS**: Subscribe to notifications (optional)

## Environment Variables

You can customize deployment with these variables:

```bash
terraform apply \
  -var="environment=staging" \
  -var="aws_region=us-west-2" \
  -var="lambda_memory_mb=1024" \
  -var="notification_email=your-email@example.com"
```

## Cleanup

To destroy all resources:

```bash
terraform destroy -var="environment=dev"
```

## Troubleshooting

### Common Issues

1. **OIDC Trust Relationship**: Ensure the GitHub repository path in the trust policy matches exactly
2. **Terraform State**: If using remote state, ensure the S3 bucket and DynamoDB table exist
3. **Lambda Layer**: The Pillow layer ARN is region-specific; update if deploying to a different region
4. **Permissions**: Ensure the GitHub Actions role has sufficient permissions

### Useful Commands

```bash
# Check Lambda logs
aws logs tail /aws/lambda/YOUR_LAMBDA_NAME --follow

# List S3 objects
aws s3 ls s3://YOUR_BUCKET_NAME --recursive

# Check DynamoDB items
aws dynamodb scan --table-name YOUR_TABLE_NAME
```