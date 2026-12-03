"""Tests for TracedClient: tracing must never change what the eval sees.

The wrapped client is a fake (no network, no cost). Langfuse is disabled and
has no keys, so nothing is sent either.
"""

import pytest
from pydantic import BaseModel

from evals.llm.base import LLMClient, LLMRequest, LLMResponse
from evals.tracing import TracedClient


class Estimate(BaseModel):
    calories: float


class FakeClient(LLMClient):
    """Returns a fixed response and records every request it receives."""

    def __init__(self, response: LLMResponse) -> None:
        self.response = response
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        return self.response


@pytest.fixture(autouse=True)
def no_langfuse(monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


REQUEST = LLMRequest(prompt="1 tô phở tái nạm", output_schema=Estimate)

OK = LLMResponse(
    text='{"calories": 450}',
    latency_ms=1200.0,
    input_tokens=120,
    output_tokens=40,
    parsed=Estimate(calories=450),
)
API_ERROR = LLMResponse(
    text=None, latency_ms=30000.0, error="APITimeoutError: Request timed out."
)
PARSE_ERROR = LLMResponse(
    text='{"calories": "khoảng 500"}',
    latency_ms=900.0,
    input_tokens=120,
    output_tokens=12,
    parse_error="calories: Input should be a valid number",
)


@pytest.mark.parametrize(
    "response", [OK, API_ERROR, PARSE_ERROR], ids=["ok", "api_error", "parse_error"]
)
def test_returns_the_inner_response_unchanged(response):
    traced = TracedClient(FakeClient(response), model="test-model")

    # `is`, not `==`: the very same object, not a copy that happens to match.
    assert traced.complete(REQUEST) is response


def test_passes_the_request_through_once():
    fake = FakeClient(OK)
    TracedClient(fake, model="test-model").complete(REQUEST)

    assert len(fake.requests) == 1  # no extra or retried calls
    assert fake.requests[0] is REQUEST  # not rebuilt or modified


def test_is_an_llm_client():
    # Runner and predictors type against LLMClient; the wrapper must fit there.
    assert isinstance(TracedClient(FakeClient(OK), model="test-model"), LLMClient)
