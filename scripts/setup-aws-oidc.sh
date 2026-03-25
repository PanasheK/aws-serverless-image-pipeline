#!/bin/bash
set -e

# AWS OIDC Setup Script for GitHub Actions
# This script sets up the necessary AWS resources for GitHub Actions OIDC authentication

echo "🚀 AWS OIDC Setup for GitHub Actions"
echo "===================================="

# Check if AWS CLI is configured
if ! aws sts get-caller-identity >/dev/null 2>&1; then
    echo "❌ AWS CLI not configured. Please run 'aws configure' first."
    exit 1
fi

# Get user input
read -p "Enter your GitHub username: " GITHUB_USERNAME
read -p "Enter repository name (default: aws-serverless-image-pipeline): " REPO_NAME
REPO_NAME=${REPO_NAME:-aws-serverless-image-pipeline}

# Configuration
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
ROLE_NAME="GitHubActionsImagePipeline"

echo ""
echo "📋 Configuration:"
echo "   AWS Account: $AWS_ACCOUNT_ID"
echo "   GitHub Repo: $GITHUB_USERNAME/$REPO_NAME"
echo "   IAM Role: $ROLE_NAME"
echo ""

# Check if OIDC provider already exists
if aws iam get-open-id-connect-provider --open-id-connect-provider-arn "arn:aws:iam::$AWS_ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com" >/dev/null 2>&1; then
    echo "✅ OIDC provider already exists"
else
    echo "🔧 Creating OIDC identity provider..."
    aws iam create-open-id-connect-provider \
        --url https://token.actions.githubusercontent.com \
        --client-id-list sts.amazonaws.com \
        --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1
    echo "✅ OIDC provider created"
fi

# Create trust policy
cat > /tmp/github-trust-policy.json << EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::$AWS_ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRole",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
        },
        "StringLike": {
          "token.actions.githubusercontent.com:sub": "repo:$GITHUB_USERNAME/$REPO_NAME:*"
        }
      }
    }
  ]
}
EOF

# Check if role already exists
if aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
    echo "🔄 IAM role already exists, updating trust policy..."
    aws iam update-assume-role-policy \
        --role-name "$ROLE_NAME" \
        --policy-document file:///tmp/github-trust-policy.json
else
    echo "🔧 Creating IAM role..."
    aws iam create-role \
        --role-name "$ROLE_NAME" \
        --assume-role-policy-document file:///tmp/github-trust-policy.json \
        --description "Role for GitHub Actions to deploy image pipeline"
    echo "✅ IAM role created"
fi

# Attach permissions policy
echo "🔧 Attaching permissions policy..."
aws iam attach-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-arn arn:aws:iam::aws:policy/PowerUserAccess

echo ""
echo "🎉 Setup complete!"
echo ""
echo "📝 Next steps:"
echo "1. Go to your GitHub repository: https://github.com/$GITHUB_USERNAME/$REPO_NAME"
echo "2. Navigate to Settings → Secrets and variables → Actions"
echo "3. Click 'New repository secret'"
echo "4. Add the following secret:"
echo ""
echo "   Name: AWS_ROLE_ARN"
echo "   Value: arn:aws:iam::$AWS_ACCOUNT_ID:role/$ROLE_NAME"
echo ""
echo "5. Push to main branch to trigger deployment!"

# Cleanup
rm -f /tmp/github-trust-policy.json