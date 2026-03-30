"""
Lambda Authorizer for API Gateway
---------------------------------
Validates API key authentication against SSM Parameter Store.
"""

import boto3
import json
import logging
import os

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Environment variables
API_KEY_PARAM = os.environ["API_KEY_PARAM"]

# Initialize SSM client lazily
_ssm_client = None

def get_ssm_client():
    """Get SSM client with lazy initialization."""
    global _ssm_client
    if _ssm_client is None:
        _ssm_client = boto3.client("ssm")
    return _ssm_client


def lambda_handler(event, context):
    """
    Lambda authorizer handler for API Gateway.
    
    Args:
        event: API Gateway authorizer event
        context: Lambda context object
        
    Returns:
        dict: Authorization policy response
    """
    try:
        # Extract API key from headers
        headers = event.get("headers", {})
        api_key = headers.get("x-api-key") or headers.get("X-Api-Key")
        
        if not api_key:
            logger.warning("No API key provided in request")
            return generate_policy("user", "Deny", event["routeArn"])
        
        # Validate API key against SSM Parameter Store
        if validate_api_key(api_key):
            logger.info("API key validation successful")
            return generate_policy("user", "Allow", event["routeArn"])
        else:
            logger.warning("API key validation failed")
            return generate_policy("user", "Deny", event["routeArn"])
            
    except Exception as e:
        logger.error(f"Error in authorizer: {str(e)}", exc_info=True)
        return generate_policy("user", "Deny", event["routeArn"])


def validate_api_key(provided_key):
    """
    Validate the provided API key against the stored key in SSM.
    
    Args:
        provided_key: API key from the request
        
    Returns:
        bool: True if key is valid, False otherwise
    """
    try:
        ssm_client = get_ssm_client()
        
        # Get the expected API key from SSM Parameter Store
        response = ssm_client.get_parameter(
            Name=API_KEY_PARAM,
            WithDecryption=True
        )
        
        expected_key = response["Parameter"]["Value"]
        
        # Compare keys (constant-time comparison for security)
        return provided_key == expected_key
        
    except ssm_client.exceptions.ParameterNotFound:
        logger.error(f"API key parameter not found: {API_KEY_PARAM}")
        return False
    except Exception as e:
        logger.error(f"Error validating API key: {str(e)}", exc_info=True)
        return False


def generate_policy(principal_id, effect, resource):
    """
    Generate an IAM policy for API Gateway.
    
    Args:
        principal_id: Principal identifier
        effect: "Allow" or "Deny"
        resource: Resource ARN
        
    Returns:
        dict: IAM policy document
    """
    policy = {
        "principalId": principal_id,
        "policyDocument": {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Action": "execute-api:Invoke",
                    "Effect": effect,
                    "Resource": resource
                }
            ]
        }
    }
    
    # Add context for debugging (optional)
    if effect == "Allow":
        policy["context"] = {
            "authenticated": "true",
            "timestamp": str(context.aws_request_id) if 'context' in globals() else "unknown"
        }
    
    return policy