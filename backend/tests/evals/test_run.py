import json
from pathlib import Path

import pytest

from evals.llm.base import LLMResponse
from evals.predictors.base import Predictor
from evals.run import RunResult, read_status, run_samples, write_status

MODEL = "claude-test"
# $20 per 1M output tokens: 50_000 output tokens cost exactly $1.
PRICES = {MODEL: {"input_per_mtok": 4.00, "output_per_mtok": 20.00}}


class FakePredictor(Predictor):
    """Returns the same token counts on every call and counts the calls."""

    def __init__(self, input_tokens: int = 0, output_tokens: int = 50_000):
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.calls = 0

    def predict(self, sample: dict) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            text="{}",
            latency_ms=1.0,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
        )


def make_samples(n: int) -> list[dict]:
    return [{"id": f"s{i}", "input": "1 tô phở", "split": "dev"} for i in range(n)]


def test_stops_after_exceeding_cap(tmp_path: Path):
    predictor = FakePredictor()  # $1 per sample
    out_path = tmp_path / "predictions.jsonl"

    result = run_samples(
        predictor,
        make_samples(10),
        out_path,
        model=MODEL,
        prices=PRICES,
        max_cost_usd=2.5,
    )

    # $1 + $1 = $2 <= $2.5, the 3rd sample makes it $3 > $2.5: stop there.
    assert predictor.calls == 3
    lines = out_path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["sample_id"] for line in lines] == ["s0", "s1", "s2"]
    assert result.cost_usd == pytest.approx(3.0)
    assert result.stop_reason == "max_cost_usd"


def test_no_status_file_means_incomplete(tmp_path: Path):
    """Crash or Ctrl-C: the loop never returned, so nothing was written."""
    assert read_status(tmp_path) is None


@pytest.mark.parametrize(
    ("result", "n_expected", "complete"),
    [
        (RunResult(n_done=36, cost_usd=0.54, stop_reason=None), 36, True),
        (RunResult(n_done=20, cost_usd=1.02, stop_reason="max_cost_usd"), 36, False),
    ],
)
def test_status_says_if_the_run_is_complete(tmp_path: Path, result, n_expected, complete):
    write_status(tmp_path, result, n_expected)

    status = read_status(tmp_path)
    assert status["complete"] is complete
    assert status["n_done"] == result.n_done
    assert status["stop_reason"] == result.stop_reason
