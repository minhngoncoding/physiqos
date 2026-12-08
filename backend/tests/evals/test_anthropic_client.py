"""Tests for AnthropicClient: request mapping and response/error normalization.

The Anthropic SDK is replaced by a fake injected through the `client` argument,
so these tests never hit the network or cost money.
"""

import base64
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from evals.config import RunConfig
from evals.llm.anthropic_client import AnthropicClient
from evals.llm.base import ImageInput, LLMRequest

from app.domain.nutrition import NutritionEstimate

CONFIG = RunConfig(
    model="claude-test",
    effort="low",
    max_tokens=100,
    predictor="zero_shot_text",
    prompt_path=Path("unused.txt"),
    dataset_path=Path("unused.jsonl"),
    split="dev",
)


class FakeMessages:
    """Stands in for `anthropic.Anthropic().messages`: records calls, returns or raises."""

    def __init__(self, result):
        self.result = result
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make_client(result) -> tuple[AnthropicClient, FakeMessages]:
    fake = FakeMessages(result)
    sdk = SimpleNamespace(messages=fake)
    return AnthropicClient(CONFIG, client=sdk), fake  # type: ignore[arg-type]


def make_message(blocks, stop_reason="end_turn", input_tokens=10, output_tokens=5):
    """Minimal object shaped like `anthropic.types.Message`."""
    return SimpleNamespace(
        content=blocks,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def thinking_block():
    return SimpleNamespace(type="thinking", thinking="")


FAKE_HTTP_REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


# --- Request mapping: LLMRequest -> Anthropic format -------------------------


def test_request_uses_config_and_prompt():
    client, fake = make_client(make_message([text_block("ok")]))

    client.complete(LLMRequest(prompt="1 tô phở bò"))

    assert fake.calls == [
        {
            "model": "claude-test",
            "max_tokens": 100,
            "output_config": {"effort": "low"},
            "messages": [{"role": "user", "content": "1 tô phở bò"}],
        }
    ]


def test_system_prompt_is_forwarded():
    client, fake = make_client(make_message([text_block("ok")]))

    client.complete(LLMRequest(prompt="hi", system_prompt="You are a nutritionist."))

    assert fake.calls[0]["system"] == "You are a nutritionist."


def test_system_omitted_when_none():
    """Sending system=None to the API is an error, so the key must be absent."""
    client, fake = make_client(make_message([text_block("ok")]))

    client.complete(LLMRequest(prompt="hi"))

    assert "system" not in fake.calls[0]


def image_block(data: bytes, media_type: str) -> dict:
    """The Anthropic content block we expect for one image."""
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": base64.standard_b64encode(data).decode(),
        },
    }


def test_image_is_sent_before_text():
    client, fake = make_client(make_message([text_block("ok")]))

    client.complete(
        LLMRequest(
            prompt="1 tô phở bò",
            images=[ImageInput(data=b"fake-jpeg", media_type="image/jpeg")],
        )
    )

    assert fake.calls[0]["messages"] == [
        {
            "role": "user",
            "content": [
                image_block(b"fake-jpeg", "image/jpeg"),
                {"type": "text", "text": "1 tô phở bò"},
            ],
        }
    ]


def test_several_images_keep_their_order():
    client, fake = make_client(make_message([text_block("ok")]))

    client.complete(
        LLMRequest(
            prompt="hi",
            images=[
                ImageInput(data=b"first", media_type="image/jpeg"),
                ImageInput(data=b"second", media_type="image/png"),
            ],
        )
    )

    content = fake.calls[0]["messages"][0]["content"]
    assert content == [
        image_block(b"first", "image/jpeg"),
        image_block(b"second", "image/png"),
        {"type": "text", "text": "hi"},
    ]


# --- Response normalization: Anthropic Message -> LLMResponse ----------------


@pytest.mark.parametrize(
    ("message", "expected_text", "expected_error"),
    [
        pytest.param(
            make_message([thinking_block(), text_block("500 kcal")]),
            "500 kcal",
            None,
            id="success-skips-thinking",
        ),
        pytest.param(
            make_message([text_block("500 "), text_block("kcal")]),
            "500 kcal",
            None,
            id="joins-multiple-text-blocks",
        ),
        pytest.param(
            make_message([thinking_block()], stop_reason="refusal"),
            None,
            "refusal",
            id="refusal",
        ),
        pytest.param(
            make_message([text_block('{"items": [')], stop_reason="max_tokens"),
            '{"items": [',
            "max_tokens: output truncated",
            id="truncated-keeps-partial-text",
        ),
        pytest.param(
            make_message([]),
            None,
            None,
            id="empty-text-becomes-none",
        ),
    ],
)
def test_response_normalization(message, expected_text, expected_error):
    client, _ = make_client(message)

    resp = client.complete(LLMRequest(prompt="hi"))

    assert resp.text == expected_text
    assert resp.error == expected_error
    assert resp.ok is (expected_error is None)


def test_tokens_recorded_even_on_refusal():
    """A refused call is still billed, so its usage must not be lost."""
    client, _ = make_client(
        make_message([], stop_reason="refusal", input_tokens=42, output_tokens=7)
    )

    resp = client.complete(LLMRequest(prompt="hi"))

    assert (resp.input_tokens, resp.output_tokens) == (42, 7)


def test_latency_is_measured():
    client, _ = make_client(make_message([text_block("ok")]))

    resp = client.complete(LLMRequest(prompt="hi"))

    assert resp.latency_ms >= 0


# --- API errors never raise: they come back as LLMResponse.error ------------


@pytest.mark.parametrize(
    ("exc", "error_prefix"),
    [
        pytest.param(
            anthropic.APIConnectionError(request=FAKE_HTTP_REQUEST),
            "APIConnectionError",
            id="network",
        ),
        pytest.param(
            anthropic.APITimeoutError(request=FAKE_HTTP_REQUEST),
            "APITimeoutError",
            id="timeout",
        ),
        pytest.param(
            anthropic.RateLimitError(
                "rate limited",
                response=httpx.Response(429, request=FAKE_HTTP_REQUEST),
                body=None,
            ),
            "RateLimitError",
            id="rate-limit-429",
        ),
        pytest.param(
            anthropic.InternalServerError(
                "overloaded",
                response=httpx.Response(529, request=FAKE_HTTP_REQUEST),
                body=None,
            ),
            "InternalServerError",
            id="overloaded-529",
        ),
    ],
)
def test_api_errors_are_returned_not_raised(exc, error_prefix):
    client, _ = make_client(exc)

    resp = client.complete(LLMRequest(prompt="hi"))

    assert not resp.ok
    assert resp.text is None
    assert resp.error is not None and resp.error.startswith(error_prefix)
    assert (resp.input_tokens, resp.output_tokens) == (0, 0)


def test_non_api_errors_still_raise():
    """Only SDK errors are caught; bugs in our own code must surface."""
    client, _ = make_client(ValueError("bug"))

    with pytest.raises(ValueError):
        client.complete(LLMRequest(prompt="hi"))


# --- Test Structured output ---------------------------------
def test_structured_output_valid_json_is_parsed():
    # Claude returns text, so the fake response is a JSON *string*, not a dict.
    valid_json = (
        '{"is_food": false, "needs_clarification": false,'
        ' "confidence": 0.9, "items": []}'
    )

    client, fake = make_client(make_message([text_block(valid_json)]))

    resp = client.complete(
        LLMRequest(prompt="cái bàn", output_schema=NutritionEstimate)
    )

    assert isinstance(resp.parsed, NutritionEstimate)
    assert resp.parse_error is None

    output_config = fake.calls[0]["output_config"]
    assert output_config["effort"] == "low"
    assert output_config["format"]["type"] == "json_schema"


def test_structured_output_invalid_json_keeps_text():
    invalid_json = '{"is_food": true}'
    client, fake = make_client(make_message([text_block(invalid_json)]))

    resp = client.complete(
        LLMRequest(prompt="bún đậu", output_schema=NutritionEstimate)
    )

    assert resp.parsed is None
    assert resp.parse_error is not None
    assert resp.text == invalid_json
    assert resp.error is None
