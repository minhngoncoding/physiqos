"""End-to-end test of evals.score on a tiny fake run (no API, no real data).

Unit tests in test_metrics.py prove each formula. This one proves the wiring:
predictions + gold -> records -> metrics.json (the gap that hid the git_sha bug).
"""

import json

import pytest
import yaml

from evals.run_id import file_hash
from evals.score import main

ZERO = {"calories": 0.0, "protein": 0.0, "carb": 0.0, "fat": 0.0}


def gold(id_, group, kcal, tags=(), clarify=False):
    label = {"calories": kcal, "protein": 10.0, "carb": 5.0, "fat": 2.0}
    return {
        "id": id_,
        "group": group,
        "tags": list(tags),
        "expected_needs_clarification": clarify,
        "label": label if kcal else ZERO,
        "split": "dev",
    }


def prediction(id_, kcal=None, *, is_food=True, asked=False, ok=True):
    parsed = None
    if ok:
        total = (
            None
            if kcal is None
            else {"calories": kcal, "protein": 12.0, "carb": 5.0, "fat": 2.0}
        )
        parsed = {
            "is_food": is_food,
            "needs_clarification": asked,
            "confidence": 0.9,
            "total": total,
        }
    return {
        "sample_id": id_,
        "status_l2": "ok" if ok else None,
        "first_attempt_ok": ok,
        "parsed": parsed,
    }


@pytest.fixture
def run_dir(tmp_path):
    dataset = [
        gold("t1", "A", 100.0),  # predicted 105: APE 5%, pass (tau 10%)
        gold("t2", "A", 200.0),  # failed sample
        gold("t3", "D", 0.0, tags=["non_food"]),  # correctly rejected
        gold("t4", "D", 0.0, clarify=True),  # correctly asked
    ]
    predictions = [
        prediction("t1", 105.0),
        prediction("t2", ok=False),
        prediction("t3", 0.0, is_food=False),
        prediction("t4", None, asked=True),
    ]
    data_path = tmp_path / "data.jsonl"
    data_path.write_text("\n".join(json.dumps(s) for s in dataset), encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    (run / "predictions.jsonl").write_text(
        "\n".join(json.dumps(p) for p in predictions), encoding="utf-8"
    )
    config = {
        "dataset_path": str(data_path),  # absolute: resolve() keeps it
        "split": "dev",
        "max_samples": None,
        "pinned": {"run_id": "test1234", "dataset_hash": file_hash(data_path)},
    }
    (run / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return run


def test_score_writes_metrics_json(run_dir):
    main(str(run_dir))
    result = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))

    calories = result["calories"]["all"]
    # only t1, t2 are calorie-eligible (t3 non-food, t4 needs clarification)
    assert calories["n"] == 2
    assert calories["n_failed"] == 1
    assert calories["pass_rate"] == pytest.approx(1 / 2)  # the failure is a fail
    # one pass, one fail: resamples give 0, 1/2 or 1, so the 95% CI spans [0, 1]
    assert calories["pass_rate_ci95"] == [0.0, 1.0]
    assert result["calories"]["B"]["pass_rate_ci95"] is None  # empty slice
    assert calories["mspe"] == pytest.approx(0.05)  # failure left out of bias
    assert calories["mae_g"]["protein"] == pytest.approx(2.0)
    assert result["calories"]["B"]["n"] == 0

    handling = result["input_handling"]
    assert handling["non_food_detection"] == 1.0
    assert handling["clarification_recall"] == 1.0
    assert handling["no_false_rejection"] == pytest.approx(1 / 2)  # t2 failed
    assert handling["over_ask_rate"] == pytest.approx(1 / 2)  # t2 counts as asking
    assert handling["schema_validity"] == pytest.approx(3 / 4)
    assert result["run_id"] == "test1234"


@pytest.mark.parametrize(
    ("source", "slice_"), [("nutrition5k", "image_single"), ("ifpri_atlas", "image_multi")]
)
def test_image_samples_are_sliced_by_source(tmp_path, source, slice_):
    sample = {
        "id": "i1",
        "images": [{"path": "x.png", "source": source}],
        "tags": [],
        "expected_needs_clarification": False,
        "label": {"calories": 100.0, "protein": 10.0, "carb": 5.0, "fat": 2.0},
        "split": "dev",
    }
    data_path = tmp_path / "data.jsonl"
    data_path.write_text(json.dumps(sample), encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    (run / "predictions.jsonl").write_text(
        json.dumps(prediction("i1", 100.0)), encoding="utf-8"
    )
    config = {
        "dataset_path": str(data_path),
        "split": "dev",
        "max_samples": None,
        "pinned": {"run_id": "img12345", "dataset_hash": file_hash(data_path)},
    }
    (run / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")

    main(str(run))
    result = json.loads((run / "metrics.json").read_text(encoding="utf-8"))

    assert result["calories"][slice_]["n"] == 1
    assert result["calories"][slice_]["pass_rate"] == 1.0


def test_partial_run_is_not_scored(run_dir):
    """t4 never ran: scoring would drop it from every denominator."""
    predictions = (run_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    (run_dir / "predictions.jsonl").write_text("\n".join(predictions[:3]), encoding="utf-8")

    with pytest.raises(SystemExit, match="partial: 1 of 4"):
        main(str(run_dir))
    assert not (run_dir / "metrics.json").exists()
