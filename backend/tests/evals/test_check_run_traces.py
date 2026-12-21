"""ISC-8: the trace check flags every way a run's traces can disagree with Langfuse."""

from evals.check_run_traces import compare


def test_clean_run_has_no_problems():
    assert compare({"a", "b"}, {"a": 1, "b": 1}) == []


def test_missing_trace_is_flagged():
    problems = compare({"a", "b"}, {"a": 1})
    assert problems == ["missing: trace b has no generation on Langfuse"]


def test_duplicate_generation_is_flagged():
    problems = compare({"a"}, {"a": 2})
    assert problems == ["duplicate: trace a has 2 generations (expected 1)"]


def test_stray_trace_is_flagged():
    problems = compare({"a"}, {"a": 1, "z": 1})
    assert problems == [
        "stray: trace z is in the run's session but not in predictions.jsonl"
    ]
