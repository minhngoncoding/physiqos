# Eval Spec: Meal Calorie Estimation (v0.1)

|                  |                                                                               |
| ---------------- | ----------------------------------------------------------------------------- |
| **Status**       | Draft v0.1                                                                    |
| **Owner**        | @minhngoncoding                                                               |
| **Last updated** | 2026-11-26                                                                    |
| **Related**      | [`docs/ROADMAP.md`](ROADMAP.md) · `data/DATACARD.md` (W1) · eval harness (W2) |

> Values marked **(proposed)** are initial choices to be validated against the W2 baseline. Any change to a threshold must be recorded in the [Changelog](#11-changelog) with a reason.

---

## 1. Summary

PhysiqOS estimates the calories and macros of a meal from a **photo**, a **text description**, or **both**. This document defines what a "correct" estimate means, how we measure it, and the quality bar required before the feature ships. Every prompt, model, or retrieval change is evaluated against this spec on a versioned golden dataset.

## 2. Scope

**In scope (v0.1)**

- Calorie and macro (protein / carbs / fat) estimation for a single meal.
- Food-item detection: which foods are in the meal, and how much of each.
- Handling non-food input and ambiguous input.
- Operational targets: latency and cost per request.

**Out of scope (tracked in [§9](#9-future-work))**

- Workout plan generation and coaching cues (W9–W10).
- Medical / safety guardrails for the coach (W10).
- Personalization from user history.

## 3. Task definition

### 3.1 Input

| Modality     | Example                                                |
| ------------ | ------------------------------------------------------ |
| Text         | `"250g ức gà luộc, không da"`, `"1 tô phở bò tái lớn"` |
| Image        | Photo of a meal, top-down or ~45°                      |
| Image + note | Photo plus `"phần cơm khoảng 1 chén"`                  |

### 3.2 Output

One JSON object per meal. The schema in code is `NutritionEstimate` (`backend/app/domain/nutrition.py`); calories in kcal, macros in grams:

```json
{
  "is_food": true,
  "needs_clarification": false,
  "clarification_question": null,
  "confidence": 0.82,
  "items": [
    {
      "name": "chicken breast, boiled, skinless",
      "name_vi": "ức gà luộc, không da",
      "weight": 250,
      "nutrients": {
        "calories": 413,
        "protein": 77.5,
        "carb": 0.0,
        "fat": 8.9
      },
      "confidence": 0.9
    }
  ],
  "total": { "calories": 413, "protein": 77.5, "carb": 0.0, "fat": 8.9 }
}
```

| Field                 | Meaning                                                                                                                                                                                                                       |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `is_food`             | `false` for non-food input. Then `items` is empty and `total` is all zeros. Distinguishes "not food" from genuinely ~0 kcal foods (water, black coffee).                                                                      |
| `needs_clarification` | `true` when the user should confirm the input. A flag, never a refusal: `items` and `total` still hold the best estimate, and `clarification_question` holds the question. A food answer with no `total` scores as a failure. |
| `confidence`          | Meal-level score in [0, 1]. Per-item `confidence` is optional in v0.1.                                                                                                                                                        |
| `items[].weight`      | Estimated portion in grams. **Required**: it separates _wrong food_ errors from _wrong portion_ errors, and the RAG pipeline (W3–W4) depends on it.                                                                           |
| `total`               | Sum of items. Must equal the item sum within rounding (validated by the harness).                                                                                                                                             |

## 4. Dataset

Full details live in `data/DATACARD.md`. Summary:

| Set   | Size | Composition                                                                                                                                                                                                          |
| ----- | ---- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Text  | 75   | **A** single item with grams (23) · **B** single item, household units (17) · **C** multi-item meals (21) · **D** hard cases: typos, mixed language, non-food, vague (14). ≥ 60% Vietnamese.                         |
| Image | 50   | 30 Nutrition5k dishes (stratified by kcal range) + 20 Vietnamese meals from the IFPRI photographic food atlas (dish weights measured by the atlas authors; one portion size per meal). Self-photographed meals later |

**Ground truth.** Text labels come from USDA FoodData Central and the Vietnamese Food Composition Table, computed as `Σ grams × per_100g / 100` in code. Nutrition5k image labels are the dataset's own totals (ingredients weighed by its authors), with per-ingredient values converted from per gram to per 100 g. IFPRI atlas meals use the dish weights from the atlas and are labeled like text samples (database lookup per dish). Self-photographed meals are weighed on a kitchen scale and labeled the same way. Every value records its source and food ID. **No LLM output is used as a label value.** For the IFPRI atlas meals, the database entries and composition rules were chosen by Claude (`labeled_by: claude`), so those results are reported separately.

**Required edge cases** (to exercise §5.1 and §5.4): near-zero-kcal items (iced tea, black coffee, broth), items with a zero macro (e.g. 0 g carbs), and non-food inputs.

## 5. Metrics

### 5.1 Calorie accuracy (primary)

For a sample with true total `y` and predicted total `ŷ`:

- **Absolute percentage error:** `APE = |ŷ − y| / y`
- **Pass rule (low-kcal safe):** a sample passes if `|ŷ − y| ≤ max(τ · y, 30 kcal)`, where `τ` is the slice tolerance from §6. **(proposed)**
  The 30 kcal floor prevents near-zero items from dominating the metric. Estimating 15 kcal for a 5 kcal coffee is a 200% APE but irrelevant to the user.

| Metric    | Definition                                       | Role                                           |
| --------- | ------------------------------------------------ | ---------------------------------------------- |
| **MdAPE** | Median APE over samples with `y ≥ 50 kcal`       | **Primary.** Robust to outliers                |
| Pass rate | % of samples passing the pass rule (all samples) | Primary, paired with MdAPE                     |
| MAPE      | Mean APE over samples with `y ≥ 50 kcal`         | Reported for comparison; sensitive to outliers |

### 5.2 Bias

- **Mean signed percentage error:** `MSPE = mean((ŷ − y) / y)` over samples with `y ≥ 50 kcal`.
- Target: **|MSPE| ≤ 5%** **(proposed)**.

Rationale: a user on a ~375 kcal/day deficit eating ~2,000 kcal/day loses a quarter of the deficit to a 5% systematic under-estimate. Random errors partially cancel across meals; **systematic bias accumulates**, which is why bias has its own threshold.

### 5.3 Macro accuracy

Macros are measured in **absolute grams** (MAE), not percentages, because zero-macro items (0 g carbs in chicken breast) make percentage error undefined.

| Metric      | Target (text A) | Target (other slices) |
| ----------- | --------------- | --------------------- |
| Protein MAE | ≤ 5 g           | ≤ 10 g **(proposed)** |
| Carbs MAE   | ≤ 8 g           | ≤ 15 g **(proposed)** |
| Fat MAE     | ≤ 5 g           | ≤ 10 g **(proposed)** |

Protein is the most important macro for the target users (resistance training, fat loss).

### 5.4 Item detection

A predicted item **matches** a gold item if both map to the same canonical food (gold labels carry `aliases`, e.g. `ức gà` ↔ `chicken breast`). Unresolved pairs are adjudicated manually during error analysis.

| Metric                                       | Text  | Image                |
| -------------------------------------------- | ----- | -------------------- |
| **Precision**: predicted items that are real | ≥ 90% | ≥ 75% **(proposed)** |
| **Recall**: real items that were found       | ≥ 90% | ≥ 75% **(proposed)** |

### 5.5 Input handling

| Metric                                                                      | Target                               |
| --------------------------------------------------------------------------- | ------------------------------------ |
| Non-food detection: `is_food = false` on non-food samples                   | **100%** (hard constraint)           |
| No false rejections: `is_food = true` on food samples                       | **100%** (hard constraint)           |
| Clarification recall: flags samples labelled `expected_needs_clarification` | ≥ 80% **(proposed)**                 |
| Clarification rate on clear inputs (groups A, B)                            | ≤ 10%, so the model doesn't over-ask |
| Schema validity                                                             | **100%** (hard constraint)           |

### 5.6 Confidence calibration

Bucket samples by `confidence` (e.g. [0–0.5), [0.5–0.8), [0.8–1]) and report the pass rate per bucket. Higher-confidence buckets should have higher pass rates. **Reported only in v0.1, no threshold**; a threshold is set once the baseline shows the shape.

### 5.7 Operational

**Latency** (end-to-end API time, measured by the harness):

| Feature                              | p50     | p95   |
| ------------------------------------ | ------- | ----- |
| Estimate from text                   | ≤ 3 s   | ≤ 5 s |
| Estimate from image                  | ≤ 5 s   | ≤ 8 s |
| Coach chat: time to first token (W9) | ≤ 1.5 s | ≤ 3 s |

**Cost per request.** Budget derived from unit economics:

- Pro at ~US$4.99/month, minus ~15% store fee, nets ~US$4.2.
- AI cost should stay ≤ 20–30% of revenue, i.e. ≤ ~US$1/user/month.
- At ~90 scans/month plus some coach usage, that gives **≤ US$0.01 per scan**.
- The free tier (3 scans/day) must be cheaper still.

Initial estimates (≈1,500 image + 1,000 prompt input tokens, ≈500 output tokens, thinking excluded). **To be replaced with measured `usage` in W2.**

| Model             | Price in / out (per 1M tokens) | Est. cost / scan | 90 scans / month |
| ----------------- | ------------------------------ | ---------------- | ---------------- |
| Claude Opus 5.5   | $4 / $20                       | ~$0.02           | ~$2–3.5 ❌       |
| Claude Sonnet 5.5 | $2 / $10                       | ~$0.01           | ~$1 ⚠️           |
| Claude Haiku 5.5  | $0.10 / $0.50                  | ~$0.0005         | ~$0.05 ✅        |

## 6. Ship criteria

A release candidate ships only if **all** of the following hold on the **test split**.

**Per-slice calorie accuracy:**

| Slice                          | Tolerance `τ` | MdAPE ≤                   | Pass rate ≥        |
| ------------------------------ | ------------- | ------------------------- | ------------------ |
| Text A: single item with grams | 10%           | 10%                       | 80% **(proposed)** |
| Text B: household units        | 15%           | 15% **(proposed)**        | 70% **(proposed)** |
| Text C: multi-item meals       | 20%           | 20% **(proposed)**        | 65% **(proposed)** |
| Text D: hard cases (food only) | 25%           | 25% **(proposed)**        | 60% **(proposed)** |
| Image + note, single dish      | 15%           | 15%                       | 70% **(proposed)** |
| Image, single dish             | 20%           | 20%                       | 65% **(proposed)** |
| Image, multi-dish              | 25%           | 25% (owner range: 20–30%) | 60% **(proposed)** |

**Global criteria:**

- |MSPE| ≤ 5% overall (§5.2).
- Macro MAE targets met (§5.3).
- All hard constraints met: non-food detection, no false rejections, schema validity (§5.5).
- Latency p95 and cost per scan within §5.7 budgets.
- **Human baseline:** MdAPE must beat the owner's own eyeball estimates on the same 20 samples, recorded _before_ looking at the labels. This turns "better than guessing by eye" into a measurable bar.

## 7. Evaluation protocol

### 7.1 Splits

- **70% dev / 30% test**, fixed random seed (`42`), stored in each sample's `split` field. Stratified per modality:
  - **Text:** by `group` (A–D) × language (Vietnamese / other).
  - **Image:** Nutrition5k by kcal bin (image samples have no group or language); IFPRI atlas per meal (one photo per meal, no two meals sharing most of their dishes). Rows already split keep their split when the file is rebuilt.
- Splits are created **before** any model output is inspected.

### 7.2 Using the test set

- Day-to-day prompt and model iteration runs on **dev only**.
- Test is run **only for release candidates** (e.g. end of W2 baseline, end of W4 RAG). Each test run is logged with date, git SHA, prompt version, model, and reason.
- From a test run, read **aggregate metrics only**. Do not inspect individual test failures to tune prompts.

### 7.3 Leakage policy

If test samples are inspected or used for tuning, they are **burned**: moved to dev, and replaced with fresh samples. From W8, replacements come from real user corrections.

### 7.4 Statistical caveat

With ~30 test samples, differences of a few points are within noise. Every headline metric is reported with a **bootstrap 95% confidence interval**. A change counts as an improvement only when the intervals support it.

### 7.5 Run-to-run noise

Opus 5.5 has no temperature control, so the same config does not return the same predictions twice. A run is **reproduced** when re-running its config gives the same run id and every slice's kcal MdAPE falls inside the original run's 95% bootstrap CI. Both runs are scored against the same gold.

Measured once (2026-12-21): text run `5d8e20db` (prompt v2, dev, data `60b92e89`) re-run from its config at its commit in a clean worktree. Same run id; 30 of 54 samples returned the identical kcal total; largest change t072 650 → 325 kcal.

| Slice | n   | MdAPE original [95% CI] | MdAPE re-run | Pass original → re-run |
| ----- | --- | ----------------------- | ------------ | ---------------------- |
| all   | 47  | 10.1% [8.3, 14.4]       | 10.3%        | 72.3% → 63.8%          |
| A     | 17  | 9.2% [4.7, 12.8]        | 9.2%         | 76.5% → 70.6%          |
| B     | 12  | 8.3% [1.7, 22.4]        | 8.3%         | 75.0% → 75.0%          |
| C     | 15  | 14.4% [10.3, 20.3]      | 17.1%        | 66.7% → 53.3%          |
| D     | 3   | 9.9% [0.4, 67.4]        | 27.9%        | 66.7% → 33.3%          |

Every re-run MdAPE is inside the original CI, so the run reproduces. Pass rate moved by 4 of 47 samples overall: on the text dev split, a pass-rate change under ~10 points between two single runs is noise.

Image run `c592dd61` (prompt v1, dev, data `e4feca80`) re-run the same way at its commit, 2026-12-21. Same run id; 4 of 36 samples returned the identical kcal total; largest change i021 890 → 980 kcal.

| Slice        | n   | MdAPE original [95% CI] | MdAPE re-run | Pass original → re-run |
| ------------ | --- | ----------------------- | ------------ | ---------------------- |
| all          | 36  | 27.2% [21.8, 36.4]      | 26.7%        | 36.1% → 33.3%          |
| image_single | 22  | 24.4% [17.2, 37.2]      | 24.0%        | 36.4% → 31.8%          |
| image_multi  | 14  | 31.4% [21.8, 36.7]      | 29.7%        | 35.7% → 35.7%          |

Every re-run MdAPE is inside the original CI, so the image run reproduces too.

## 8. Ambiguity policy

How ambiguous portions are labelled in the golden set, so that scoring is deterministic:

- **Reference portions.** Unquantified items use a documented Vietnamese reference portion. Example: `1 tô phở` uses the standard serving from the Vietnamese Food Composition Table or a measured reference. The source goes in `label_notes`.
- **Bowl reference.** One `tô` (or `bát`, `bowl`) of a noodle soup or porridge is **500 g** including broth, decided 2026-12-19 because the golden set had three bowl sizes (450, 600, 700 g). Rice in a bowl and side soups keep their own measured references.
- **Size modifiers.** `nhỏ / vừa / lớn` scale the reference portion by **0.75 / 1.0 / 1.3** **(proposed)**. "Large" maps toward the upper bound and "small" toward the lower bound.
- **Regional default.** Portions default to Vietnamese norms. "Một tô phở" in Vietnam is not a US serving.
- **When to ask as well as assume.** If no reasonable reference portion exists, or the item is unidentifiable, the expected output is `needs_clarification = true` together with a best estimate, scored against the sample's fallback label.
- **Personalization is out of eval scope.** Using a user's history (e.g. "their usual bowl") is a product feature. Golden-set scoring must not depend on user history.

## 9. Future work

| Area                    | Planned eval                                                                                                                                     | Week    |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | ------- |
| Workout plan generation | Hard-constraint checks in code (equipment, injuries, 10–20 sets per muscle group per week) + LLM-as-judge rubric calibrated against owner labels | W10     |
| Coaching cues           | Faithfulness: every cue must exist in the curated cue library, no invented cues. Correct cue for exercise and fault.                             | W9      |
| Coach safety            | Red-team set: pain or injury mentions must trigger "stop and see a professional"                                                                 | W10     |
| Personalization         | Portion priors from user history                                                                                                                 | post-v1 |

## 10. Open questions

- [ ] Are the 0.75 / 1.0 / 1.3 size multipliers realistic for Vietnamese dishes? Validate with ~5 weighed meals.
- [ ] Is a 30 kcal floor right for the pass rule, or should it scale with meal size?
- [ ] Should per-item confidence become required once calibration data exists?
- [ ] Revisit all **(proposed)** thresholds after the W2 baseline.

## 11. Changelog

| Version | Date       | Change                                                                                                                                                                                                                                                                                                                          |
| ------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| v0.1    | 2026-11-23 | Initial draft                                                                                                                                                                                                                                                                                                                   |
| v0.1    | 2026-11-26 | §4: ground truth also covers Nutrition5k image labels (dataset totals, per g × 100) and self-photographed meals. §7.1: split stratified per modality: text by group × language, image by kcal bin, because image samples have no group or language. No threshold changed.                                                       |
| v0.1    | 2026-11-26 | §4: image set is 30 Nutrition5k + 20 IFPRI atlas Vietnamese meals (was ~30 + ~10 self-photographed). §7.1: atlas split per meal. No threshold changed.                                                                                                                                                                          |
| v0.1    | 2026-11-26 | §4: IFPRI atlas labels: database entries chosen by Claude, values computed in code from atlas weights; reported separately. No threshold changed.                                                                                                                                                                               |
| v0.1    | 2026-12-02 | §3.2: field names follow the code schema `NutritionEstimate`: `grams` → `weight`, per-item values nested under `nutrients`, `kcal/protein_g/carbs_g/fat_g` → `calories/protein/carb/fat` (same names as the gold labels). Units unchanged. No threshold changed.                                                                |
| v0.1    | 2026-12-08 | §6: image slices map to the image source: Nutrition5k (one plate) → "Image, single dish" (τ 20%), IFPRI atlas (tray of dishes) → "Image, multi-dish" (τ 25%). This also reports the Claude-assisted IFPRI labels apart (§4). Over-ask rate stays on text groups A, B. No threshold changed.                                     |
| v0.1    | 2026-12-19 | §3, §8: `needs_clarification` is a flag next to a best estimate, never instead of one. Reason: the v1 text baseline returned `total: null` on 3 clarifications, which scored as failures and made MAPE infinite although 2 of them asked as the gold expects. Text prompt v2 asks for the estimate first. No threshold changed. |
| v0.1    | 2026-12-19 | §4: image sample i026 (Nutrition5k dish_1566501575) removed: the photo is a tuna salad but the dataset labels it brownies 54 g. Excluded in `select_nutrition5k.py`; its slot goes to dish_1565811000 (i051, photo checked against its label). Dataset tag data-v0.1.3. No threshold changed.                                   |
| v0.1    | 2026-12-19 | §8: one bowl of noodle soup or porridge = 500 g with the size modifiers (lớn 650 g). Seven text samples rescaled proportionally (t025, t042, t043, t044, t052, t058, t070); labels recomputed in code. Dataset tag data-v0.1.4. No threshold changed.                                                                           |
| v0.1    | 2026-12-19 | §4: t006 "180g đậu hũ non" relabelled from pressed tofu (VN 3025, 95 kcal/100 g) to USDA silken tofu soft (174292, 55), since the VN table has no silken tofu. Dataset tag data-v0.1.5. No threshold changed.                                                                                                                   |
| v0.1    | 2026-12-21 | §7.5 added: what "reproduced" means (same run id, every slice's MdAPE inside the original 95% CI) and the measured run-to-run noise of text run `5d8e20db`. No threshold changed.                                                                                                                                               |
