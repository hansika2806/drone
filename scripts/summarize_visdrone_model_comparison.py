from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIRST = ROOT / "docs/evidence/visdrone_model_comparison_results.json"
ADDITIONAL = ROOT / "docs/evidence/visdrone_additional_sequences_results.json"
OUTPUT = ROOT / "docs/evidence/visdrone_paired_model_comparison_955.json"
ALTERNATIVE_KEY = "mshamrai/yolov8n-visdrone@bc6c08293d86a8002ccf671d2149cb8ea83aee83"


def merge_counts(first: dict, second: dict) -> dict:
    fields = (
        "frames_evaluated", "prediction_boxes", "annotation_boxes",
        "true_positives", "false_positives", "false_negatives",
    )
    result = {field: int(first.get(field, 0)) + int(second.get(field, 0)) for field in fields}
    tp, fp, fn = result["true_positives"], result["false_positives"], result["false_negatives"]
    result["precision"] = tp / (tp + fp) if tp + fp else 0.0
    result["recall"] = tp / (tp + fn) if tp + fn else 0.0
    result["f1"] = (
        2 * result["precision"] * result["recall"] / (result["precision"] + result["recall"])
        if result["precision"] + result["recall"] else 0.0
    )
    return result


def main() -> None:
    if OUTPUT.exists():
        raise FileExistsError(f"Refusing to overwrite comparison summary: {OUTPUT}")
    first = json.loads(FIRST.read_text(encoding="utf-8"))
    additional = json.loads(ADDITIONAL.read_text(encoding="utf-8"))
    first_results = first["results"]
    additional_comparison = additional["comparison"]
    yolos = merge_counts(
        first_results["hustvl/yolos-tiny"]["metrics"],
        additional_comparison["yolos_tiny_baseline_existing_runs"],
    )
    alternative = merge_counts(
        first_results[ALTERNATIVE_KEY]["metrics"],
        additional_comparison["alternative_model_new_runs"],
    )
    sequence_metrics = [
        {
            "sequence": entry["sequence"],
            "frames": int(entry["metrics"]["frames_evaluated"]),
            "yolos_f1": float(entry["yolos_tiny_baseline"]["f1"]),
            "alternative_f1": float(entry["metrics"]["f1"]),
        }
        for entry in additional_comparison["per_sequence"]
    ]
    sequence_metrics.append({
        "sequence": additional["manifest"]["excluded_prior_comparison_sequence"],
        "frames": int(first_results["hustvl/yolos-tiny"]["metrics"]["frames_evaluated"]),
        "yolos_f1": float(first_results["hustvl/yolos-tiny"]["metrics"]["f1"]),
        "alternative_f1": float(first_results[ALTERNATIVE_KEY]["metrics"]["f1"]),
    })
    total_frames = sum(row["frames"] for row in sequence_metrics)
    if total_frames != yolos["frames_evaluated"] or total_frames != alternative["frames_evaluated"]:
        raise ValueError("Paired sequence sample counts do not match the combined metrics")
    output = {
        "sample_count": total_frames,
        "sequences": sequence_metrics,
        "evaluation": {
            "class_aware": True,
            "iou_threshold": 0.5,
            "confidence_threshold": 0.35,
            "class_mapping": "Project's fixed VisDrone-to-coarse-label mapping",
            "yolos_tiny": yolos,
            "alternative_model": alternative,
            "alternative_f1_gain": alternative["f1"] - yolos["f1"],
        },
        "provenance": {
            "source_manifests": [
                str(FIRST.relative_to(ROOT)),
                str((ROOT / additional["manifest_path"]).relative_to(ROOT))
                if Path(additional["manifest_path"]).is_absolute()
                else additional["manifest_path"].replace("\\", "/"),
            ],
            "alternative_model": first.get("manifest", {}).get("model_comparison", [None, None])[1],
            "alternative_model_revision": additional["manifest"]["alternative_model_revision"],
            "alternative_weights_sha256": additional["weights_sha256"],
            "scope": "The same 955 source JPGs and annotation rows were scored by both models across all seven sequences. The sequence uav0000305_00000_v uses a complementary predeclared frame phase; the other six use the prior phase-0 step-3 sample.",
        },
        "limitations": [
            "All frames come from the local VisDrone validation archive; this is not an independently sourced dataset split.",
            "The alternative checkpoint's training split and overlap with these frames have not been independently established; this result is not leakage-free validation or a deployment guarantee.",
            "The comparison uses the same project evaluator, but its fixed coarse label mapping is not a fine-grained ten-class VisDrone score.",
        ],
    }
    OUTPUT.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(OUTPUT.relative_to(ROOT)), "sample_count": total_frames, "yolos_f1": yolos["f1"], "alternative_f1": alternative["f1"], "alternative_f1_gain": output["evaluation"]["alternative_f1_gain"]}, indent=2))


if __name__ == "__main__":
    main()
