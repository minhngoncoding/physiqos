"""Langfuse check (smoke test): one trace with a span and a child generation.

No model call: the generation carries fake output and usage. This only checks
keys, base URL and how a trace looks in the UI.

Run from backend/:
    uv run --env-file .env python -m evals.check_langfuse
"""

from langfuse import get_client, propagate_attributes


def main() -> None:
    # Reads LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_BASE_URL from env.
    langfuse = get_client()

    # Fail early with a clear message on wrong keys or wrong region.
    if not langfuse.auth_check():
        raise SystemExit("Langfuse auth failed: check keys and LANGFUSE_BASE_URL")

    # Root span = the trace. Everything opened inside becomes its child.
    with langfuse.start_as_current_observation(as_type="span", name="hello") as span:
        # Trace-level labels, applied to this span and every child below.
        with propagate_attributes(
            session_id="smoke-session",
            tags=["smoke"],
            metadata={"sample_id": "t000", "prompt_version": "test"},
        ):
            span.update(input={"text": "1 tô phở tái nạm"})

            with langfuse.start_as_current_observation(
                as_type="generation", name="llm", model="claude-opus-5-5"
            ) as generation:
                generation.update(
                    output={"calories": 450},
                    usage_details={"input": 120, "output": 40},
                )

            span.update(output={"calories": 450})

        trace_id = langfuse.get_current_trace_id()

    # Spans are sent in background batches: without this the script may exit
    # before the last batch leaves.
    langfuse.flush()

    print(f"trace id : {trace_id}")
    print(f"open     : {langfuse.get_trace_url(trace_id=trace_id)}")


if __name__ == "__main__":
    main()
