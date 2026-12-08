"""API check (smoke test): one real Claude call through LLMClient.

Run from backend/:
    uv run --env-file .env python -m evals.check_api
"""

from app.domain.nutrition import NutritionEstimate
from evals.config import REPO_ROOT, load_config
from evals.llm.anthropic_client import AnthropicClient
from evals.llm.base import LLMRequest


def main() -> None:
    # Repo-root path, like the rest of the harness: works from any cwd.
    config = load_config(REPO_ROOT / "backend/configs/runs/baseline_text.yaml")
    client = AnthropicClient(config)

    resp = client.complete(
        LLMRequest(
            prompt="1 tô phở tái nạm",
            system_prompt="Bạn là PT giàu kinh nghiệm, có thể ước lượng calo trong món ăn một cách chính xác",
            output_schema=NutritionEstimate,
        )
    )

    print(f"model   : {config.model} (effort={config.effort})")
    print(f"ok      : {resp.ok}  error={resp.error}")
    print(f"text    : {resp.text}")
    print(f"tokens  : in={resp.input_tokens} out={resp.output_tokens}")
    print(f"latency : {resp.latency_ms:.0f} ms")
    print(f"parsed  : {resp.parsed.model_dump_json() if resp.parsed else None}")
    print(f"parse error  : {resp.parse_error}")


if __name__ == "__main__":
    main()
