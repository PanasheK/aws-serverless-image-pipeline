"""
Lambda Authorizer for API Gateway
---------------------------------
Validates API key authentication against SSM Parameter Store.
"""

import boto3
import hmac
import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(logging.INFO)

API_KEY_PARAM = os.environ["API_KEY_PARAM"]

_ssm_client = None

def get_ssm_client():
    global _ssm_client
    if _ssm_client is None:
        _ssm_client = boto3.client("ssm")
    return _ssm_client


def lambda_handler(event, context):
    """API Gateway REQUEST authorizer — validates the X-Api-Key header."""
    try:
        headers = event.get("headers", {})
        api_key = headers.get("x-api-key") or headers.get("X-Api-Key")

        if not api_key:
            logger.warning("No API key provided in request")
            return generate_policy("user", "Deny", event["routeArn"], context)

        if validate_api_key(api_key):
            logger.info("API key validation successful")
            return generate_policy("user", "Allow", event["routeArn"], context)
        else:
            logger.warning("API key validation failed")
            return generate_policy("user", "Deny", event["routeArn"], context)

    except Exception as e:
        logger.error(f"Error in authorizer: {str(e)}", exc_info=True)
        return generate_policy("user", "Deny", event["routeArn"], context)


def validate_api_key(provided_key):
    """Check provided_key against the key stored in SSM Parameter Store."""
    try:
        ssm_client = get_ssm_client()

        response = ssm_client.get_parameter(
            Name=API_KEY_PARAM,
            WithDecryption=True
        )

        expected_key = response["Parameter"]["Value"]

        return hmac.compare_digest(provided_key, expected_key)

    except ssm_client.exceptions.ParameterNotFound:
        logger.error(f"API key parameter not found: {API_KEY_PARAM}")
        return False
    except Exception as e:
        logger.error(f"Error validating API key: {str(e)}", exc_info=True)
        return False


def generate_policy(principal_id, effect, resource, context):
    """Build the IAM policy document API Gateway expects from an authorizer."""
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

    if effect == "Allow":
        policy["context"] = {
            "authenticated": "true",
            "request_id": context.aws_request_id
        }

    return policy