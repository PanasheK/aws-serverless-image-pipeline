"""
Tests for the API Gateway Lambda Authorizer
--------------------------------------------
"""

import os
import pytest
from unittest.mock import Mock, patch

os.environ["API_KEY_PARAM"] = "/img-pipeline-dev/api-key"

import src.authorizer as authorizer


class ParameterNotFoundError(Exception):
    """Stand-in for the real boto3-generated SSM ParameterNotFound exception."""


def make_event(api_key="valid-key", route_arn="arn:aws:execute-api:eu-west-1:123456789:abc/dev/POST/upload"):
    return {
        "headers": {"x-api-key": api_key} if api_key else {},
        "routeArn": route_arn,
    }


class TestLambdaHandler:
    @patch.object(authorizer, "validate_api_key")
    def test_allows_valid_key(self, mock_validate, lambda_context):
        mock_validate.return_value = True
        event = make_event(api_key="correct-key")

        result = authorizer.lambda_handler(event, lambda_context)

        mock_validate.assert_called_once_with("correct-key")
        assert result["policyDocument"]["Statement"][0]["Effect"] == "Allow"
        assert result["policyDocument"]["Statement"][0]["Resource"] == event["routeArn"]

    @patch.object(authorizer, "validate_api_key")
    def test_denies_invalid_key(self, mock_validate, lambda_context):
        mock_validate.return_value = False
        event = make_event(api_key="wrong-key")

        result = authorizer.lambda_handler(event, lambda_context)

        assert result["policyDocument"]["Statement"][0]["Effect"] == "Deny"

    def test_denies_missing_key(self, lambda_context):
        event = make_event(api_key=None)

        result = authorizer.lambda_handler(event, lambda_context)

        assert result["policyDocument"]["Statement"][0]["Effect"] == "Deny"

    def test_accepts_uppercase_header_variant(self, lambda_context):
        event = {
            "headers": {"X-Api-Key": "correct-key"},
            "routeArn": "arn:aws:execute-api:eu-west-1:123456789:abc/dev/POST/upload",
        }

        with patch.object(authorizer, "validate_api_key", return_value=True) as mock_validate:
            result = authorizer.lambda_handler(event, lambda_context)

        mock_validate.assert_called_once_with("correct-key")
        assert result["policyDocument"]["Statement"][0]["Effect"] == "Allow"

    @patch.object(authorizer, "validate_api_key")
    def test_denies_on_unexpected_error(self, mock_validate, lambda_context):
        mock_validate.side_effect = RuntimeError("SSM is unreachable")
        event = make_event(api_key="correct-key")

        result = authorizer.lambda_handler(event, lambda_context)

        assert result["policyDocument"]["Statement"][0]["Effect"] == "Deny"


class TestValidateApiKey:
    @patch.object(authorizer, "get_ssm_client")
    def test_valid_key_returns_true(self, mock_get_client):
        mock_ssm = Mock()
        mock_ssm.get_parameter.return_value = {"Parameter": {"Value": "correct-key"}}
        mock_get_client.return_value = mock_ssm

        assert authorizer.validate_api_key("correct-key") is True
        mock_ssm.get_parameter.assert_called_once_with(
            Name=authorizer.API_KEY_PARAM, WithDecryption=True
        )

    @patch.object(authorizer, "get_ssm_client")
    def test_wrong_key_returns_false(self, mock_get_client):
        mock_ssm = Mock()
        mock_ssm.get_parameter.return_value = {"Parameter": {"Value": "correct-key"}}
        mock_get_client.return_value = mock_ssm

        assert authorizer.validate_api_key("wrong-key") is False

    @patch.object(authorizer, "get_ssm_client")
    def test_uses_constant_time_comparison(self, mock_get_client):
        """Regression test: must use hmac.compare_digest, not `==`."""
        mock_ssm = Mock()
        mock_ssm.get_parameter.return_value = {"Parameter": {"Value": "correct-key"}}
        mock_get_client.return_value = mock_ssm

        with patch.object(authorizer.hmac, "compare_digest", return_value=True) as mock_compare:
            assert authorizer.validate_api_key("correct-key") is True

        mock_compare.assert_called_once_with("correct-key", "correct-key")

    @patch.object(authorizer, "get_ssm_client")
    def test_missing_parameter_returns_false(self, mock_get_client):
        mock_ssm = Mock()
        mock_ssm.exceptions.ParameterNotFound = ParameterNotFoundError
        mock_ssm.get_parameter.side_effect = ParameterNotFoundError("not found")
        mock_get_client.return_value = mock_ssm

        assert authorizer.validate_api_key("any-key") is False

    @patch.object(authorizer, "get_ssm_client")
    def test_unexpected_ssm_error_returns_false(self, mock_get_client):
        mock_ssm = Mock()
        mock_ssm.exceptions.ParameterNotFound = ParameterNotFoundError
        mock_ssm.get_parameter.side_effect = RuntimeError("throttled")
        mock_get_client.return_value = mock_ssm

        assert authorizer.validate_api_key("any-key") is False


class TestGeneratePolicy:
    def test_deny_policy_shape(self, lambda_context):
        policy = authorizer.generate_policy("user", "Deny", "arn:aws:execute-api:*", lambda_context)

        assert policy["principalId"] == "user"
        statement = policy["policyDocument"]["Statement"][0]
        assert statement["Effect"] == "Deny"
        assert statement["Action"] == "execute-api:Invoke"
        assert statement["Resource"] == "arn:aws:execute-api:*"
        assert "context" not in policy

    def test_allow_policy_includes_request_id(self, lambda_context):
        policy = authorizer.generate_policy("user", "Allow", "arn:aws:execute-api:*", lambda_context)

        assert policy["context"]["authenticated"] == "true"
        assert policy["context"]["request_id"] == lambda_context.aws_request_id
