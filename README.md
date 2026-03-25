# AWS Serverless Image Pipeline

[![CI](https://github.com/YOUR_HANDLE/aws-serverless-image-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/YOUR_HANDLE/aws-serverless-image-pipeline/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**🚀 Production-ready serverless image processing pipeline on AWS**

Upload an image to S3 → Lambda automatically resizes it → metadata stored in DynamoDB → SNS notification sent. Fully deployed with Terraform and GitHub Actions CI/CD.

**🔒 Zero secrets required** - Uses AWS OIDC for secure, credential-free deployment from GitHub Actions.

---

## ✨ Features

- **Event-driven**: Automatic processing on S3 upload
- **Multi-format support**: JPEG, PNG, WebP, GIF, BMP, TIFF
- **Smart resizing**: Preserves aspect ratio, no upscaling
- **Metadata tracking**: Complete processing history in DynamoDB
- **Monitoring**: CloudWatch logs and error alarms
- **Security-first**: Least-privilege IAM, encrypted storage
- **CI/CD ready**: Automated testing and deployment

## 🏗️ Architecture

```
┌─────────────┐   s3:ObjectCreated   ┌──────────────────┐   PutObject   ┌──────────────────┐
│  Source S3  │ ───────────────────► │  Lambda          │ ────────────► │ Destination S3   │
│  (uploads/) │                      │  Python 3.12     │               │  (processed/)    │
└─────────────┘                      │  Pillow resize   │               └──────────────────┘
                                     └────────┬─────────┘
                                              │
                                 ┌────────────┴────────────┐
                                 ▼                         ▼
                          ┌────────────┐          ┌──────────────┐
                          │  DynamoDB  │          │     SNS      │
                          │ (metadata) │          │ (notify)     │
                          └────────────┘          └──────────────┘
```

## 📦 What Gets Created

| Resource | Purpose | Configuration |
|---|---|---|
| **S3 Source Bucket** | Image uploads | Versioning, encryption, public access blocked |
| **S3 Destination Bucket** | Processed images | Encryption, public access blocked |
| **Lambda Function** | Image processor | Python 3.12, 512MB RAM, 30s timeout |
| **DynamoDB Table** | Metadata storage | Pay-per-request, TTL enabled, PITR |
| **SNS Topic** | Notifications | Processing completion alerts |
| **CloudWatch Logs** | Function logs | 14-day retention |
| **IAM Role** | Lambda permissions | Least-privilege access |
| **CloudWatch Alarm** | Error monitoring | Triggers on Lambda errors |

## 🚀 Quick Start

### 1. Fork & Clone

```bash
git clone https://github.com/YOUR_USERNAME/aws-serverless-image-pipeline.git
cd aws-serverless-image-pipeline
```

### 2. Set up AWS Authentication

**Option A: Automated Setup (Recommended)**
```bash
# Update your GitHub username in the script
./scripts/setup-aws-oidc.sh
```

**Option B: Manual Setup**
Follow the detailed instructions in [DEPLOYMENT.md](DEPLOYMENT.md)

### 3. Configure GitHub Secrets

Add the AWS role ARN from step 2 to your GitHub repository:
- Go to Settings → Secrets and variables → Actions
- Add `AWS_ROLE_ARN` with the value from the setup script

### 4. Deploy

**Via GitHub Actions (Recommended):**
```bash
git push origin main
```

**Via Local Terraform:**
```bash
cd terraform
terraform init
terraform apply -var="environment=dev"
```

### 5. Test the Pipeline

```bash
# Use the test command from Terraform outputs
aws s3 cp your-image.jpg s3://YOUR_SOURCE_BUCKET/uploads/test.jpg

# Check processed images
aws s3 ls s3://YOUR_DESTINATION_BUCKET/processed/uploads/
```

## 🧪 Testing

```bash
# Install dependencies
make install

# Run tests
make test

# Run all checks
make lint validate test
```

## 📊 Image Processing

| Original Size | Thumbnail (200×200) | Web (800×800) |
|---|---|---|
| 800×600 | 200×150 | 800×600 |
| 1920×1080 | 200×112 | 800×450 |
| 400×300 | 400×300* | 400×300* |

*No upscaling - images smaller than target size remain unchanged

## ⚙️ Configuration

Customize your deployment with Terraform variables:

```bash
terraform apply \
  -var="environment=prod" \
  -var="aws_region=us-west-2" \
  -var="lambda_memory_mb=1024" \
  -var="notification_email=alerts@company.com"
```

See [terraform.tfvars.example](terraform/terraform.tfvars.example) for all options.

## 🔧 Development

### Project Structure
```
├── src/
│   └── handler.py              # Lambda function code
├── tests/
│   └── test_handler.py         # Unit tests (71% coverage)
├── terraform/
│   ├── main.tf                 # Infrastructure definition
│   ├── variables.tf            # Input variables
│   ├── outputs.tf              # Output values
│   └── versions.tf             # Provider versions
├── .github/workflows/
│   ├── ci.yml                  # PR validation pipeline
│   └── deploy.yml              # Deployment pipeline
├── scripts/
│   ├── setup-aws-oidc.sh       # AWS OIDC setup automation
│   └── create-terraform-backend.sh  # Remote state setup
└── DEPLOYMENT.md               # Detailed setup guide
```

### Available Commands
```bash
make install     # Set up development environment
make test        # Run unit tests with coverage
make lint        # Code quality checks
make fmt         # Format Terraform code
make validate    # Validate Terraform configuration
make plan        # Preview infrastructure changes
make apply       # Deploy infrastructure
make destroy     # Clean up resources
make clean       # Remove temporary files
```

## 🔐 Security Features

- **No stored credentials**: OIDC-based GitHub Actions authentication
- **Encrypted storage**: AES-256 encryption for all S3 buckets
- **Network isolation**: Private subnets, security groups
- **Access control**: Least-privilege IAM policies
- **Audit trail**: CloudTrail logging for all API calls
- **Monitoring**: CloudWatch alarms for error detection

## 📈 Monitoring & Observability

- **CloudWatch Logs**: `/aws/lambda/img-pipeline-{env}-image-processor`
- **Metrics**: Duration, errors, invocations, memory usage
- **Alarms**: Automatic error notifications via SNS
- **DynamoDB**: Query processing history and metadata

## 🌍 Multi-Region Support

The pipeline supports deployment to any AWS region. Lambda layers are automatically configured for:
- us-east-1, us-west-2
- eu-west-1, eu-central-1
- ap-southeast-1, ap-northeast-1

## 💰 Cost Optimization

- **Pay-per-request**: DynamoDB billing only for actual usage
- **Serverless**: Lambda charges only during execution
- **Lifecycle policies**: Automatic cleanup of old processed images
- **Right-sizing**: Configurable Lambda memory allocation

## 🚨 Troubleshooting

### Common Issues

1. **OIDC Authentication Failed**
   - Verify GitHub repository path in trust policy
   - Check AWS role ARN in GitHub secrets

2. **Lambda Timeout**
   - Increase `lambda_timeout_seconds` variable
   - Consider larger `lambda_memory_mb` for faster processing

3. **Permission Denied**
   - Verify IAM role has required permissions
   - Check S3 bucket policies

### Debug Commands

```bash
# Check Lambda logs
aws logs tail /aws/lambda/YOUR_FUNCTION_NAME --follow

# List processed images
aws s3 ls s3://YOUR_DESTINATION_BUCKET --recursive

# Query DynamoDB metadata
aws dynamodb scan --table-name YOUR_TABLE_NAME
```

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch: `git checkout -b feature/amazing-feature`
3. Make your changes and add tests
4. Ensure all tests pass: `make test`
5. Commit your changes: `git commit -m 'Add amazing feature'`
6. Push to the branch: `git push origin feature/amazing-feature`
7. Open a Pull Request

## 📚 Learn More

- **[Detailed Deployment Guide](DEPLOYMENT.md)** - Step-by-step setup instructions
- **[Architecture Deep Dive](ARTICLE.md)** - Technical implementation details
- **[AWS Lambda Best Practices](https://docs.aws.amazon.com/lambda/latest/dg/best-practices.html)**
- **[Terraform AWS Provider](https://registry.terraform.io/providers/hashicorp/aws/latest/docs)**

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- Built with [Terraform](https://terraform.io) and [AWS Lambda](https://aws.amazon.com/lambda/)
- Image processing powered by [Pillow](https://pillow.readthedocs.io/)
- CI/CD with [GitHub Actions](https://github.com/features/actions)
- Inspired by serverless architecture best practices

---

**⭐ If this project helped you, please give it a star!**
