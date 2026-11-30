"""API check (smoke test): one real Claude call through LLMClient.

Run from backend/:
    uv run --env-file .env python -m evals.check_api
"""

from evals.config import load_config
from evals.llm.anthropic_client import AnthropicClient
from evals.llm.base import LLMRequest


def main() -> None:
    config = load_config("configs/baseline_text.yaml")
    client = AnthropicClient(config)

    resp = client.complete(
        LLMRequest(
            prompt="Ước lượng calo của 1 tô phở bò tái. Trả lời 1 câu.",
            system_prompt="Bạn là chuyên gia dinh dưỡng Việt Nam.",
        )
    )

    print(f"model   : {config.model} (effort={config.effort})")
    print(f"ok      : {resp.ok}  error={resp.error}")
    print(f"text    : {resp.text}")
    print(f"tokens  : in={resp.input_tokens} out={resp.output_tokens}")
    print(f"latency : {resp.latency_ms:.0f} ms")


if __name__ == "__main__":
    main()
