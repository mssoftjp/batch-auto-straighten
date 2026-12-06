"""Reference payload of the native image-analysis helper, which Lightroom runs."""
from __future__ import annotations

from pathlib import Path
from time import perf_counter

SCHEMA = "batch-auto-straighten.horizon.v2"
# Weak vanishing-point fits must agree with the robust vertical-line center.
# Two degrees is a conservative disagreement bound, not a desired output angle.
WEAK_GEOMETRY_MAX_MEDIAN_DISAGREEMENT_DEG = 2.0
MODEL = Path(__file__).with_name("models") / "image-analysis-v1.json"


def conflicting_weak_geometry(result: dict) -> bool:
    geometry = result["geometry"]
    if geometry["status"] != "abstain":
        return False
    features = result.get("features")
    if features is None:
        return True
    # v20_median is stored relative to the vanishing-point diagnostic angle.
    return abs(features["v20_median"]) > WEAK_GEOMETRY_MAX_MEDIAN_DISAGREEMENT_DEG

def analyze(photo_id: str, image: Path) -> dict:
    started = perf_counter()
    timing = {}
    payload = {"schema": SCHEMA, "id": photo_id, "source": "image_analysis"}
    try:
        from batch_auto_straighten.image_analysis import load_model, predict_image

        timing["imports_seconds"] = perf_counter() - started
        loaded = perf_counter()
        model = load_model(MODEL)
        timing["model_load_seconds"] = perf_counter() - loaded
        predicting = perf_counter()
        result = predict_image(model, image)
        timing["predict_seconds"] = perf_counter() - predicting
        payload["model_id"] = model["name"]
        if result["status"] == "abstain":
            payload.update(kind="none", detail="insufficient_image_analysis_evidence")
        elif conflicting_weak_geometry(result):
            payload.update(kind="none", detail="conflicting_weak_geometry")
        else:
            # The model predicts the UI correction of this already-upright preview.
            # Lightroom adds this correction to its current UI angle.
            payload.update(kind="horizon", correction_degrees=result["ui_angle_deg"],
                           elapsed_seconds=result["elapsed_seconds"])
    except Exception as exc:
        payload.update(kind="error", detail="image_analysis_failed", error=str(exc))
    timing["total_seconds"] = perf_counter() - started
    payload["timing"] = timing
    return payload

