"""Shared pytest fixtures."""

import pytest


class MockLambdaContext:
    """Minimal stand-in for the real Lambda context object.

    aws_lambda_powertools reads these attributes directly (not via .get()),
    so a plain dict or {} is not enough once a handler uses
    @logger.inject_lambda_context / @tracer.capture_lambda_handler.
    """

    function_name = "test-function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:eu-west-1:123456789012:function:test-function"
    aws_request_id = "test-request-id"

    def get_remaining_time_in_millis(self):
        return 30000


@pytest.fixture
def lambda_context():
    return MockLambdaContext()
