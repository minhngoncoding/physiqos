# M1 baseline eval report

**Date:** 2026-12-21 · **Model:** `claude-opus-5-5`, effort low, zero-shot, structured output · **Split:** dev · **Data:** text `f61846e6` (data-v0.1.5), image `e4feca80` (data-v0.1.3, unchanged since)

The zero-shot baseline every later change (M2 retrieval first) is measured against. Metrics are defined in [`eval-spec.md`](eval-spec.md) §5; slices, tolerances and ship criteria in §6. Intervals are percentile bootstrap 95% CIs (1,000 resamples, fixed seed). Error analysis of the 20 worst misses: [`error-analysis-m1.md`](error-analysis-m1.md).

| Run        | Predictor         | Prompt | Samples                 | Cost  |
| ---------- | ----------------- | ------ | ----------------------- | ----- |
| `5d8e20db` | `zero_shot_text`  | v2     | 54 (47 scored for kcal) | $0.60 |
| `c592dd61` | `zero_shot_image` | v1     | 36                      | $0.54 |

Both runs were made on earlier data versions and re-scored on the current gold. Since those runs only labels changed (data-v0.1.4 bowl weights, data-v0.1.5 t006), never a model input, so a re-score is exact and no re-run was needed (`evals/README.md` §5).

## Headline

| Modality | n   | kcal MdAPE [95% CI] | Pass rate [95% CI] | MSPE [95% CI]      |
| -------- | --- | ------------------- | ------------------ | ------------------ |
| Text     | 47  | 9.8% [8.1, 14.9]    | 72.3% [59.6, 85.1] | +7.2% [1.0, 13.4]  |
| Image    | 36  | 27.2% [21.8, 36.4]  | 36.1% [22.2, 52.8] | +15.2% [2.2, 29.8] |

Text is close to the bar; image is far from it. Both over-estimate on average (MSPE > 0, CI above zero).

## Per slice vs ship criteria

Ship criteria apply to the **test** split (§6); this is dev, so the columns show distance to the bar, not a ship decision.

| Slice                    | n   | τ   | MdAPE [95% CI]     | Bar     | Pass rate [95% CI] | Bar     |
| ------------------------ | --- | --- | ------------------ | ------- | ------------------ | ------- |
| Text A · grams           | 17  | 10% | 8.6% [1.9, 10.2]   | ≤ 10% ✓ | 82.4% [64.7, 100]  | ≥ 80% ✓ |
| Text B · household units | 12  | 15% | 8.3% [1.7, 22.4]   | ≤ 15% ✓ | 75.0% [50.0, 100]  | ≥ 70% ✓ |
| Text C · multi-item      | 15  | 20% | 18.9% [10.7, 32.0] | ≤ 20% ✓ | 60.0% [33.3, 86.7] | ≥ 65% ✗ |
| Text D · hard cases      | 3   | 25% | 9.9% [0.4, 50.6]   | ≤ 25% ✓ | 66.7% [0, 100]     | ≥ 60% ✓ |
| Image · single dish      | 22  | 20% | 24.4% [17.2, 37.2] | ≤ 20% ✗ | 36.4% [18.2, 59.1] | ≥ 65% ✗ |
| Image · multi-dish       | 14  | 25% | 31.4% [21.8, 36.7] | ≤ 25% ✗ | 35.7% [14.3, 57.1] | ≥ 60% ✗ |

Every ✓ on text has a CI that crosses its bar, so none is a clear pass. Text D (n = 3) says nothing on its own. Image misses every bar, and the upper end of each pass-rate CI is still below its bar.

## Other §5 metrics

| Metric                  | Text            | Image              | Target                          |
| ----------------------- | --------------- | ------------------ | ------------------------------- |
| Schema validity         | 100%            | 100%               | 100%                            |
| No false rejection      | 100%            | 100%               | 100%                            |
| Non-food detection      | 100%            | n/a                | 100%                            |
| Clarification recall    | 83%             | n/a                | (§5.5)                          |
| Over-ask rate           | 10%             | n/a                | (§5.5)                          |
| Macro MAE P / C / F (g) | 4.5 / 9.0 / 3.1 | 13.7 / 18.3 / 10.0 | (§5.3)                          |
| Latency p50 / p95       | 2.2 / 5.5 s     | 4.3 / 5.6 s        | text ≤ 3 / 5 s, image ≤ 5 / 8 s |
| Cost per sample         | $0.011          | $0.015             | ≤ $0.01 (ISC-23)                |

Text p95 latency (5.5 s) and cost per sample on both modalities are just over budget.

Calibration (text): stated confidence 0.8–1.0 passes 81% (n = 26), 0.5–0.8 passes 65% (n = 20), so confidence ranks errors. Image confidence is almost all 0.5–0.8 (35 of 36) and carries no signal.

## Reproducibility

Text run `5d8e20db` was re-run from its config at its commit (2026-12-21): same run id, every slice's MdAPE inside the original CI, overall pass rate 72.3% → 63.8%, inside its CI [59.6, 85.1]. On ~47 samples, a single-run pass-rate change under ~10 points is noise. Details in eval-spec §7.5. Image has not been repeated.

## What the errors say

From the 20 worst misses ([`error-analysis-m1.md`](error-analysis-m1.md)):

- **Portion** is the main cause, tagged on 17 of 20. Image portions regress to one typical serving: predicted IFPRI trays stay near 660–800 kcal while gold runs 464 → 1123 kcal from size S to XL. The model ignores the size reference in the photo. Retrieval does not fix this.
- **Assumed fat** (4 image cases): browned or charred food is read as cooked in oil, raising its kcal per 100 g by 60–140% (i002, i010, i020, the broccoli in i028).
- **Literal reading** (text): the model adds ingredients the user did not name (t025) or shrinks an implausible amount (t072).
- **Labels**: two gold errors found and fixed (i026 swapped, data-v0.1.3; t006 relabelled, data-v0.1.5). One Nutrition5k row (`caesar dressing`) is wrong but unused in the golden set.

## What this means for M2

- Retrieval targets `density` and `wrong-food` misses: kcal per 100 g from FDC and the Vietnamese table instead of model memory. Expected to move text C and the image density cases, not image portions.
- Image portion estimation needs its own work (size reference in the prompt, or a portion step); without it image cannot reach its bar whatever retrieval does.
- The `assumptions` field (ISC-30) lets the next error analysis count `assumed-fat` from the output rather than by hand.
- The test split has not been run. It is run once for the M2 release candidate (§7.2).
