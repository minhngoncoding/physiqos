"""Langfuse tracing for eval runs.

- TracedClient: wraps any LLMClient; each complete() call = 1 generation.
- sample_trace: one span (= one trace) per dataset sample, labelled with the run.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from langfuse import LangfuseSpan, get_client, propagate_attributes

from evals.llm.base import LLMClient, LLMRequest, LLMResponse


class TracedClient(LLMClient):
    def __init__(self, inner: LLMClient, model: str) -> None:
        self.inner = inner  # the client that does the real call
        self.model = model  # LLMRequest has no model name; Langfuse needs it
        self.langfuse = get_client()  # singleton: same object on every call

    def complete(self, request: LLMRequest) -> LLMResponse:
        with self.langfuse.start_as_current_observation(
            as_type="generation", name="llm", model=self.model
        ) as generation:
            generation.update(input=request.prompt)
            response = self.inner.complete(request)
            generation.update(
                output=response.text,
                usage_details={
                    "input": response.input_tokens,
                    "output": response.output_tokens,
                },
            )
            if response.error or response.parse_error:
                generation.update(
                    level="ERROR", status_message=response.error or response.parse_error
                )

        return response


@contextmanager
def sample_trace(
    run_id: str, sample_id: str, prompt_version: str
) -> Iterator[LangfuseSpan]:
    """One span per sample; it is the root, so it is the trace.

    Yields the span so the runner can record the sample's input/output on it
    and read `span.trace_id` for predictions.jsonl.
    """
    langfuse = get_client()

    with langfuse.start_as_current_observation(as_type="span", name=sample_id) as span:
        with propagate_attributes(
            session_id=run_id,
            tags=["eval"],
            metadata={"sample_id": sample_id, "prompt_version": prompt_version},
        ):
            yield span
