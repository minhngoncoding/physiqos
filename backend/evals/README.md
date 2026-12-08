# Eval harness: design decisions

Decisions made before writing the runner (W1, 2026-12-01). Each section states
the decision and why. Change a decision here before changing the code.

## Flow of one run

```
run:   config.yaml → freeze inputs (prompt hash, dataset hash, git SHA) → run_id
       → runs/<run_id>/ exists? → write runs/<run_id>/config.yaml
       → for each sample: predictor → LLMClient → 1 line in predictions.jsonl
score: predictions.jsonl + gold labels → metrics.json   (never calls the model)
```

## 1. Run id

**Decision:** `run_id = sha256(model, effort, max_tokens, predictor, prompt_hash,
dataset_hash, split, max_samples, git_sha)[:8]`.

- Same inputs → same id. Any change that can affect the output (one comma in the
  prompt, one edited label, a new commit) → new id.
- Every input enters the hash **by content, not by name**. `text_v0.1.jsonl`
  already holds v0.1.1 content, so a filename-based id would silently reuse
  stale results.
- **Re-running an existing config:** the runner stops and points to the existing
  `runs/<run_id>/` instead of calling the model again. Measuring run-to-run
  variance (Opus 5.5 has no temperature control) is a separate, explicit
  repeated run, deferred to week-01 §8.
- `git_sha` only covers committed code. The runner refuses to run on a dirty
  working tree (`git status --porcelain` not empty), otherwise uncommitted code
  changes would reuse an old run id. Exception: `backend/configs/` may be
  dirty, since a run config is recorded in full in the run id and in
  `runs/<id>/config.yaml` (`blocks_run` in `run_id.py`). A docs-only commit also changes the id:
  an unneeded re-run is cheaper than silently reusing stale results.
- Known trade-off: hashing the whole dataset file means a label-only fix also
  forces a re-run. Acceptable at 75 samples and a few cents per run; split into
  input hash + label hash later if it matters.

## 2. Prompt version

**Decision:** filename for humans, content hash for the machine.

- Config points to `prompts/<predictor>/v1.txt`. The harness computes
  `prompt_hash = sha256(file)[:8]`, puts it in the run id and in
  `runs/<run_id>/config.yaml`.
- Hash the **template**, not the rendered prompt. Rendered prompt = template
  (`prompt_hash`) + sample input (`dataset_hash`, `split`) + rendering code
  (`git_sha`), all already in the run id. Hashing the rendered prompt would give
  one hash per sample, so it cannot serve as a version.
- Editing `v1.txt` without renaming it is not blocked: the run id changes anyway,
  so old results can never be reused by mistake.
- Rule: **version identifies, logs debug.** The rendered prompt is not part of
  the version. It is also not stored per sample (§5): it can be rebuilt from the
  template and the sample input. The trace keeps it for debugging.

## 3. Output format

**Decision:** structured outputs (`output_config.format`), schema defined as a
Pydantic class.

| Option                          | Verdict                                                                              |
| ------------------------------- | ------------------------------------------------------------------------------------ |
| Prompt + parse JSON ourselves   | Rejected: the first real call (30/11) returned markdown and a range ("400–500 kcal") |
| Forced tool use (`tool_choice`) | Not possible: returns 400 on Opus 5.5                                                |
| Structured outputs              | **Chosen**: the API constrains the output to the schema                              |

- `LLMRequest` carries the Pydantic class (provider-neutral). Only
  `AnthropicClient` translates it into `output_config.format`, so nothing
  Anthropic-specific leaks into predictors.
- The API enforces **structure**; Pydantic on our side enforces **values**
  (e.g. calories ≥ 0). Do not assume the API enforces every schema constraint.
- The schema must let the model ask for clarification (`needs_clarification`)
  instead of forcing it to invent a number. Asking is the correct answer for
  samples with `expected_needs_clarification: true`.
- `LLMResponse` keeps both `text` (raw) and `parsed` (object or `None`).

Two layers of "parsing":

| Layer        | Turns         | Into                | Can fail with                           |
| ------------ | ------------- | ------------------- | --------------------------------------- |
| 1 · API call | SDK `Message` | `LLMResponse`       | api_error, timeout, refusal, max_tokens |
| 2 · Content  | `text`        | `NutritionEstimate` | validation_error                        |

Layer 1 succeeding does not mean layer 2 succeeds.

## 4. Retries

**Decision:**

- **Layer 1** (429, 5xx, timeout, connection): retry with exponential backoff +
  jitter, bounded concurrency. Infrastructure noise, not model quality.
  Implementation comes from Practical Coding P1.
- **Layer 2** (`validation_error`): at most **1** retry.
- Record `attempts` and `first_attempt_ok` on every line.
- Schema validity is reported on the **first attempt**, so retries cannot make
  it look better. Accuracy metrics use the final answer.
- A sample that still fails after retries is a **fail** in every metric. Never
  dropped from the denominator.

Not a validation error: a valid but inaccurate answer (450 vs label 520, the
metrics' job) and a valid request for clarification.

## 5. predictions.jsonl

One line per sample. Store exactly what can only be obtained by calling the
model. Failed samples get a line too.

| Group    | Fields                                                                                                                                   |
| -------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| Identity | `sample_id` (the dataset `id`: `t012`, `i034`)                                                                                           |
| Layer 1  | `status_l1` (ok / api_error / timeout / refusal / max_tokens), `error_detail`, `attempts`, `input_tokens`, `output_tokens`, `latency_ms` |
| Layer 2  | `text`, `parsed` (object or null), `status_l2` (ok / validation_error), `first_attempt_ok`                                               |
| Link     | `trace_id` (Langfuse trace of this sample, see §7)                                                                                       |

Deliberately **not** stored:

- Gold labels and scores: joined at `score` time, so a label fix never requires
  calling the model again.
- Cost in USD: computed from tokens at `score` time, so a price change never
  requires a re-run.
- model / prompt_hash / dataset_hash: already in `runs/<run_id>/config.yaml`.
- Rendered prompt: rebuilt from the template (`prompt_path`) + the sample
  `input`, both already pinned by the run id. Decided 2/12.
- Image base64: large and must never reach git (`runs/` is gitignored).

Why this file exists: it separates the expensive step (calling the model) from
the cheap one (scoring). With outputs frozen, a change in the score can only
come from the metric code.

## 6. Slices

A sample can belong to several slices (e.g. a group D sample that is also
"needs clarification"). Which subset each metric uses is decided when writing
`metrics.py` (W1 Wed, 2/12), against eval-spec §5–6.

## 7. Tracing (Langfuse)

- **Langfuse Cloud** (3/12): eval data is public, setup takes minutes. Revisit
  in W5 with real user data (mask it, or self-host).
- One run = session (`run_id`), one sample = trace (`sample_trace`), one model
  call = generation (`TracedClient`, a Decorator around `LLMClient`).
- Anthropic SDK spans are dropped (`init_tracing`): otherwise each call is
  counted twice.
- Langfuse down does not break a run (checked 3/12), so no `try/except`.
