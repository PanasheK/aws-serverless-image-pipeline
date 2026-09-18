.PHONY: help install test lint fmt validate plan apply destroy clean setup-aws setup-backend cleanup

# Default target
help:
	@echo "🚀 AWS Serverless Image Pipeline"
	@echo "================================"
	@echo ""
	@echo "Available commands:"
	@echo "  📦 setup        - Complete project setup (install + setup-aws)"
	@echo "  🔧 install      - Install Python dependencies"
	@echo "  🧪 test         - Run unit tests with coverage"
	@echo "  🔍 lint         - Run code linting"
	@echo "  📝 fmt          - Format Terraform code"
	@echo "  ✅ validate     - Validate Terraform configuration"
	@echo "  📋 plan         - Run terraform plan"
	@echo "  🚀 apply        - Deploy infrastructure"
	@echo "  🗑️  destroy      - Destroy infrastructure"
	@echo "  🔐 setup-aws    - Set up AWS OIDC for GitHub Actions"
	@echo "  💾 setup-backend - Set up Terraform remote state"
	@echo "  🧹 cleanup      - Complete cleanup (destroy + clean)"
	@echo "  🗂️  clean        - Clean up temporary files"

# Complete setup
setup: install setup-aws
	@echo "✅ Project setup complete!"
	@echo "💡 Next: Push to main branch to deploy via GitHub Actions"

# Python setup and testing
install:
	@echo "📦 Installing Python dependencies..."
	python3 -m venv venv
	. venv/bin/activate && pip install pillow boto3 pytest pytest-cov aws-lambda-powertools aws-xray-sdk

test:
	@echo "🧪 Running unit tests..."
	. venv/bin/activate && python -m pytest tests/ -v --cov=src --cov-report=term-missing

lint:
	@echo "🔍 Running code linting..."
	. venv/bin/activate && python -m py_compile src/handler.py tests/test_handler.py

# Terraform operations
fmt:
	@echo "📝 Formatting Terraform code..."
	terraform fmt -recursive terraform/

validate: fmt
	@echo "✅ Validating Terraform configuration..."
	cd terraform && terraform validate

plan: validate
	@echo "📋 Running Terraform plan..."
	cd terraform && terraform plan -var="environment=dev"

apply: validate
	@echo "🚀 Deploying infrastructure..."
	cd terraform && terraform apply -var="environment=dev"

destroy:
	@echo "🗑️ Destroying infrastructure..."
	cd terraform && terraform destroy -var="environment=dev"

# Setup scripts
setup-aws:
	@echo "🔐 Setting up AWS OIDC..."
	./scripts/setup-aws-oidc.sh

setup-backend:
	@echo "💾 Setting up Terraform backend..."
	./scripts/create-terraform-backend.sh

# Cleanup
cleanup:
	@echo "🧹 Running complete cleanup..."
	./scripts/cleanup.sh

clean:
	@echo "🗂️ Cleaning temporary files..."
	rm -rf venv/
	rm -rf .pytest_cache/
	rm -rf __pycache__/
	rm -rf src/__pycache__/
	rm -rf tests/__pycache__/
	rm -f .coverage
	rm -rf terraform/.terraform/
	rm -f terraform/terraform.tfstate*
	rm -f terraform/tfplan
	rm -rf dist/