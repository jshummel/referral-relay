"""Phase 9 redaction eval (spec §8.5, NFR-5) — server-free.

Runs `redact_text` over the 20 gold PHI snippets (53 labeled spans,
data/generated/phi_labels/phi_spans.json, seed 42) and measures
span-level recall / precision (targets ≥ 0.95 / ≥ 0.90, actual
reported). A detected span matches a gold span on exact positions and
type; every miss and false positive is recorded with its type (NFR-5).

The seven spec-required types (FR-2.1/FR-2.2) are gating; the extended
label-set types are measured but not gating (Phase 3 owner decision).
Both the all-types and required-only figures are reported.

Manual run (no model servers needed):
    .venv/bin/python -u evals/eval_redaction.py

Writes evals/redaction_results.json.
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from referralrelay.redact import redact_text

GENERATED = ROOT / "data" / "generated"
OUT = ROOT / "evals" / "redaction_results.json"
RECALL_TARGET = 0.95
PRECISION_TARGET = 0.90

# Spec FR-2.1/FR-2.2 required types; the rest are measured only (Phase 3).
REQUIRED_TYPES = frozenset({"ssn", "mrn", "dob", "phone", "email", "address", "name"})


def main() -> None:
    gold = json.loads(
        (GENERATED / "phi_labels" / "phi_spans.json").read_text(encoding="utf-8"))["snippets"]

    t0 = time.perf_counter()
    per_snippet = []
    detected_cache: dict[str, set[tuple[int, int, str]]] = {}
    total = defaultdict(int)  # metric key -> count
    for sn in gold:
        res = redact_text(sn["text"], doc_id=sn["id"])
        detected = {(s.start, s.end, s.phi_type): s for s in res.spans}
        detected_cache[sn["id"]] = set(detected)
        gold_spans = {(s["start"], s["end"], s["type"]): s["type"] for s in sn["spans"]}

        matched = gold_spans.keys() & detected.keys()
        per_snippet.append({
            "id": sn["id"],
            "gold_spans": len(gold_spans),
            "detected_spans": len(detected),
            "missed": [
                {"text": sn["text"][s["start"]:s["end"]], "type": s["type"]}
                for s in sn["spans"] if (s["start"], s["end"], s["type"]) not in matched
            ],
            "false_positives": [
                {"text": sn["text"][start:end], "type": t}
                for (start, end, t) in sorted(detected)
                if (start, end, t) not in gold_spans
            ],
        })
        for key in ("gold", "detected", "matched"):
            total[key] += len(matched) if key == "matched" else (
                len(gold_spans) if key == "gold" else len(detected))

    seconds = round(time.perf_counter() - t0, 3)
    recall = total["matched"] / total["gold"]
    precision = total["matched"] / total["detected"]

    # Required-only subset (Phase 3: gating set).
    req = {"gold": 0, "matched": 0, "detected": 0}
    required_by_type = defaultdict(lambda: {"matched": 0, "gold": 0, "detected": 0})
    for sn in gold:
        detected = detected_cache[sn["id"]]
        for span in sn["spans"]:
            key = (span["start"], span["end"], span["type"])
            if span["type"] in REQUIRED_TYPES:
                req["gold"] += 1
                required_by_type[span["type"]]["gold"] += 1
                if key in detected:
                    req["matched"] += 1
                    required_by_type[span["type"]]["matched"] += 1
        for key in detected:
            if key[2] in REQUIRED_TYPES:
                req["detected"] += 1
                required_by_type[key[2]]["detected"] += 1
    req_recall = req["matched"] / req["gold"]
    req_precision = req["detected"] and req["matched"] / req["detected"]

    report = {
        "SYNTHETIC": True,
        "eval": "redaction",
        "phase": 9,
        "n_snippets": len(gold),
        "n_gold_spans": total["gold"],
        "n_detected_spans": total["detected"],
        "span_recall": round(recall, 4),
        "span_precision": round(precision, 4),
        "targets": {"span_recall": RECALL_TARGET, "span_precision": PRECISION_TARGET},
        "meets_targets": recall >= RECALL_TARGET and precision >= PRECISION_TARGET,
        "required_types_only": {
            "span_recall": round(req_recall, 4),
            "span_precision": round(req_precision, 4),
            "by_type": dict(required_by_type),
            "note": "FR-2.1/FR-2.2 gating set (Phase 3: extended types measured, not gating)",
        },
        "runtime_seconds": seconds,
        "per_snippet": per_snippet,
    }
    OUT.write_text(json.dumps(report, indent=2) + "\n")

    print(f"span recall    = {recall:.3f} ({total['matched']}/{total['gold']}, target {RECALL_TARGET})")
    print(f"span precision = {precision:.3f} ({total['matched']}/{total['detected']}, target {PRECISION_TARGET})")
    print(f"required-only: recall {req_recall:.3f}, precision {req_precision:.3f}")
    for entry in per_snippet:
        if entry["missed"] or entry["false_positives"]:
            print(f"  {entry['id']}: missed={entry['missed']} fp={entry['false_positives']}")


if __name__ == "__main__":
    main()
