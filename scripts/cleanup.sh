#!/bin/bash
set -e

echo "🧹 AWS Serverless Image Pipeline Cleanup"
echo "========================================"

# Check if AWS CLI is configured
if ! aws sts get-caller-identity >/dev/null 2>&1; then
    echo "❌ AWS CLI not configured. Please run 'aws configure' first."
    exit 1
fi

echo "This script will:"
echo "1. Destroy all Terraform-managed resources"
echo "2. Clean up local build artifacts"
echo "3. Optionally remove the GitHub Actions IAM role"
echo ""

read -p "🚨 Are you sure you want to proceed? (y/N): " confirm
if [[ ! $confirm =~ ^[Yy]$ ]]; then
    echo "❌ Cleanup cancelled"
    exit 0
fi

# Get environment to destroy
read -p "Enter environment to destroy (default: dev): " ENVIRONMENT
ENVIRONMENT=${ENVIRONMENT:-dev}

echo ""
echo "🔧 Destroying Terraform resources for environment: $ENVIRONMENT"

# Change to terraform directory and destroy
cd terraform

if [ -f ".terraform.lock.hcl" ]; then
    echo "📋 Initializing Terraform..."
    terraform init
    
    echo "🗑️  Destroying infrastructure..."
    terraform destroy -var="environment=$ENVIRONMENT" -auto-approve
    
    echo "✅ Terraform resources destroyed"
else
    echo "⚠️  No Terraform state found, skipping resource destruction"
fi

cd ..

# Clean up local artifacts
echo "🧹 Cleaning up local build artifacts..."
rm -rf dist/
rm -rf venv/
rm -rf .pytest_cache/
rm -rf __pycache__/
rm -rf src/__pycache__/
rm -rf tests/__pycache__/
rm -rf terraform/.terraform/
rm -f terraform/terraform.tfstate*
rm -f terraform/tfplan
rm -f *.jpg
rm -f .coverage

echo "✅ Local artifacts cleaned"

# Ask about IAM role cleanup
echo ""
read -p "🔐 Do you want to remove the GitHub Actions IAM role? (y/N): " cleanup_iam
if [[ $cleanup_iam =~ ^[Yy]$ ]]; then
    ROLE_NAME="GitHubActionsImagePipeline"
    
    echo "🔧 Detaching policies from role..."
    aws iam detach-role-policy \
        --role-name "$ROLE_NAME" \
        --policy-arn arn:aws:iam::aws:policy/PowerUserAccess 2>/dev/null || true
    
    echo "🗑️  Deleting IAM role..."
    aws iam delete-role --role-name "$ROLE_NAME" 2>/dev/null || true
    
    echo "✅ IAM role removed"
fi

echo ""
echo "🎉 Cleanup complete!"
echo ""
echo "📝 What was cleaned up:"
echo "   ✅ All AWS resources for environment: $ENVIRONMENT"
echo "   ✅ Local build artifacts and caches"
if [[ $cleanup_iam =~ ^[Yy]$ ]]; then
    echo "   ✅ GitHub Actions IAM role"
fi
echo ""
echo "💡 To redeploy, simply push to your main branch or run 'terraform apply'"