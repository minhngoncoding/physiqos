import base64
import time

import anthropic
from pydantic import ValidationError

from evals.config import RunConfig
from evals.llm.base import LLMClient, LLMRequest, LLMResponse


class AnthropicClient(LLMClient):
    def __init__(
        self, config: RunConfig, client: anthropic.Anthropic | None = None
    ) -> None:
        self.config = config
        self._client = client or anthropic.Anthropic()

    def _content(self, request: LLMRequest) -> str | list[dict]:
        if not request.images:
            return request.prompt

        blocks = []
        for image in request.images:
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": image.media_type,
                        # base64 gives bytes; the JSON body needs a str
                        "data": base64.standard_b64encode(image.data).decode(),
                    },
                }
            )

        return [*blocks, {"type": "text", "text": request.prompt}]

    def complete(self, request: LLMRequest) -> LLMResponse:
        # Convert Request to anthropic format
        kwargs = {
            "model": self.config.model,
            "max_tokens": self.config.max_tokens,
            "output_config": {"effort": self.config.effort},
            "messages": [{"role": "user", "content": self._content(request)}],
        }

        if request.system_prompt is not None:
            kwargs["system"] = request.system_prompt

        if request.output_schema is not None:
            kwargs["output_config"]["format"] = {
                "type": "json_schema",
                "schema": anthropic.transform_schema(request.output_schema),
            }

        start = time.perf_counter()
        try:
            message = self._client.messages.create(**kwargs)
        except anthropic.APIError as e:
            return LLMResponse(
                text=None,
                latency_ms=(time.perf_counter() - start) * 1000,
                error=f"{type(e).__name__}: {e}",
            )

        latency_ms = (time.perf_counter() - start) * 1000

        # Convert Anthropic response -> LLMResponse
        text = "".join(block.text for block in message.content if block.type == "text")
        usage = message.usage

        error = None
        if message.stop_reason == "refusal":
            error = "refusal"
        elif message.stop_reason == "max_tokens":
            error = "max_tokens: output truncated"

        parsed, parse_error = None, None

        if request.output_schema is not None and error is None:
            if not text:
                parse_error = "empty output"
            else:
                try:
                    parsed = request.output_schema.model_validate_json(text)
                except ValidationError as e:
                    parse_error = str(e)

        return LLMResponse(
            text=text or None,
            latency_ms=latency_ms,
            error=error,
            parsed=parsed,
            parse_error=parse_error,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
        )
