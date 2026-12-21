"""Score one run: runs/<id>/predictions.jsonl + gold labels -> metrics.json.

Usage (from backend/):
    uv run python -m evals.score ../runs/<run_id>

Never calls the model. Gold labels are read now, not at run time, so a label
fix only needs a re-score, never a re-run (README §5).
"""

import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

from evals import metrics as m
from evals.config import resolve
from evals.run import load_samples
from evals.run_id import file_hash

MACROS = ("protein", "carb", "fat")
GROUPS = ("A", "B", "C", "D", "image_single", "image_multi")

# Image samples have no text group (eval-spec §7.1): the slice comes from the
# image source. A Nutrition5k photo is one cafeteria plate (single dish); an
# IFPRI atlas photo is a tray of several dishes. This also keeps the IFPRI
# meals, labeled with Claude's help, reported apart (eval-spec §4).
IMAGE_SLICE = {"nutrition5k": "image_single", "ifpri_atlas": "image_multi"}


def sample_group(sample: dict) -> str:
    if "group" in sample:
        return sample["group"]
    source = sample["images"][0]["source"]
    if source not in IMAGE_SLICE:
        raise ValueError(f"{sample['id']}: no slice for image source {source!r}")
    return IMAGE_SLICE[source]


@dataclass
class Record:
    """One sample: what the gold says next to what the model answered.

    Predicted fields are None when the sample failed (layer 1 or layer 2).
    """

    sample_id: str
    group: str
    gold: dict  # calories, protein, carb, fat
    is_non_food: bool
    expected_clarification: bool
    first_attempt_ok: bool
    pred_total: dict | None
    pred_is_food: bool | None
    pred_asked: bool | None
    pred_confidence: float | None

    @property
    def calorie_eligible(self) -> bool:
        """Calorie/macro metrics only for real food with a clear input.

        A sample that should be clarified has no honest number to compare:
        asking is the right answer there, and §5.5 scores it.
        """
        return not self.is_non_food and not self.expected_clarification

    def pair(self, nutrient: str) -> m.Pair:
        y_hat = self.pred_total[nutrient] if self.pred_total else None
        return self.gold[nutrient], y_hat


def build_records(predictions: list[dict], gold_by_id: dict[str, dict]) -> list[Record]:
    records = []
    for line in predictions:
        sample = gold_by_id[line["sample_id"]]
        parsed = line["parsed"] if line["status_l2"] == "ok" else None
        records.append(
            Record(
                sample_id=line["sample_id"],
                group=sample_group(sample),
                gold=sample["label"],
                is_non_food="non_food" in sample["tags"],
                expected_clarification=sample["expected_needs_clarification"],
                first_attempt_ok=line["first_attempt_ok"],
                pred_total=parsed["total"] if parsed else None,
                pred_is_food=parsed["is_food"] if parsed else None,
                pred_asked=parsed["needs_clarification"] if parsed else None,
                pred_confidence=parsed["confidence"] if parsed else None,
            )
        )
    return records


def passed(r: Record) -> bool:
    return m.passes(*r.pair("calories"), m.TOLERANCE[r.group])


def share(flags: list[bool]) -> float | None:
    """Fraction of True flags. Pass rate is bootstrapped over per-sample flags,
    not (y, y_hat) pairs, because each sample carries its own group's τ."""
    return sum(flags) / len(flags) if flags else None


def calorie_block(records: list[Record]) -> dict:
    """§5.1–5.3 for one slice. Each sample uses its own group's tolerance."""
    pairs = [r.pair("calories") for r in records]
    pass_flags = [passed(r) for r in records]
    return {
        "n": len(records),
        "n_failed": sum(r.pred_total is None for r in records),
        "mdape": m.mdape(pairs),
        "mdape_ci95": m.bootstrap_ci(pairs, m.mdape),
        "mape": m.mape(pairs),
        "mspe": m.mspe(pairs),
        "mspe_ci95": m.bootstrap_ci(pairs, m.mspe),
        "pass_rate": share(pass_flags),
        "pass_rate_ci95": m.bootstrap_ci(pass_flags, share),
        "mae_g": {macro: m.mae([r.pair(macro) for r in records]) for macro in MACROS},
    }


def score(records: list[Record]) -> dict:
    # Real food with a clear input: calorie metrics and "no false rejection".
    eligible = [r for r in records if r.calorie_eligible]
    return {
        "calories": {
            "all": calorie_block(eligible),
            **{g: calorie_block([r for r in eligible if r.group == g]) for g in GROUPS},
        },
        "input_handling": {
            "non_food_detection": m.non_food_detection(
                [r.pred_is_food for r in records if r.is_non_food]
            ),
            "no_false_rejection": m.no_false_rejection(
                [r.pred_is_food for r in eligible]
            ),
            "clarification_recall": m.clarification_recall(
                [r.pred_asked for r in records if r.expected_clarification]
            ),
            "over_ask_rate": m.over_ask_rate(
                [r.pred_asked for r in records if r.group in ("A", "B")]
            ),
            "schema_validity": m.schema_validity([r.first_attempt_ok for r in records]),
        },
        "calibration": m.calibration(
            [(r.pred_confidence, passed(r)) for r in eligible]
        ),
    }


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def main(run_dir: str) -> None:
    run = Path(run_dir)
    config = yaml.safe_load((run / "config.yaml").read_text(encoding="utf-8"))
    dataset_path = resolve(Path(config["dataset_path"]))

    # Labels may have been fixed since the run: allowed (that is the point of
    # re-scoring), but say so, and record which labels were used.
    dataset_hash = file_hash(dataset_path)
    if dataset_hash != config["pinned"]["dataset_hash"]:
        print(
            f"Note: dataset changed since the run "
            f"({config['pinned']['dataset_hash']} -> {dataset_hash})."
        )

    gold_by_id = {s["id"]: s for s in read_jsonl(dataset_path)}
    predictions = read_jsonl(run / "predictions.jsonl")

    # A partial run would drop its missing samples from every denominator
    # (README §4) and look like a full one. Compare with what the config chose.
    expected = load_samples(dataset_path, config["split"], config["max_samples"])
    got = {p["sample_id"] for p in predictions}
    missing = [s["id"] for s in expected if s["id"] not in got]
    if missing:
        sys.exit(
            f"Run {config['pinned']['run_id']} is partial: {len(missing)} of "
            f"{len(expected)} samples have no prediction ({', '.join(missing[:5])}"
            f"{', ...' if len(missing) > 5 else ''}). Re-run it complete before scoring."
        )

    records = build_records(predictions, gold_by_id)

    result = {
        "run_id": config["pinned"]["run_id"],
        "scored_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset_hash": dataset_hash,
        "n_samples": len(records),
        **score(records),
    }
    # json writes inf as Infinity: not strict JSON, but Python reads it back.
    (run / "metrics.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"run {result['run_id']}: {len(records)} samples → {run / 'metrics.json'}")
    print(f"{'slice':<14}{'n':>4}{'fail':>6}{'MdAPE':>9}{'MSPE':>9}{'pass':>7}")
    for name, block in result["calories"].items():
        if block["n"] == 0:
            continue
        print(
            f"{name:<14}{block['n']:>4}{block['n_failed']:>6}"
            f"{_pct(block['mdape']):>9}{_pct(block['mspe']):>9}"
            f"{_pct(block['pass_rate']):>7}"
        )


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{x:+.1%}" if x < 0 else f"{x:.1%}"


if __name__ == "__main__":
    main(sys.argv[1])
