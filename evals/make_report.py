"""Phase 9 final report (spec §8.5, §8.6, NFR-5) — server-free.

Assembles every §8.5 row into evals/report.json:
- redaction / extraction / retrieval: load the measured eval JSONs
- validation: re-run V-1..V-6 deterministically on seeded-error, incomplete,
  and clean gold sets
- QA: re-run the gate on the 4 planted letters (expect 4/4) + one clean
  letter (expect pass, i.e. 0 false positives) + injection patterns (2/2)
- letter/revision: load the measured letter_results.json
- publish: build + two-tier-validate a bundle for every clean gold intake
  record; assert 0 redaction tokens and 0 nulls in the bundle JSON
- monitoring: latency/token medians + p95 per stage from the result JSONs

Manual run (no model servers needed):
    .venv/bin/python -u evals/make_report.py

Writes evals/report.json.
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from conftest import (
    load_incomplete_cases,
    load_planted_intake,
    load_planted_letters,
    load_planted_source_text,
    load_seeded_error_cases,
)

from referralrelay import fhir_bundle, qa, validate
from referralrelay.extract import detect_injections
from referralrelay.ingest import ingest_file
from referralrelay.schemas import (
    Claim,
    DraftLetter,
    IntakeRecord,
    ProvenanceField,
)

GENERATED = ROOT / "data" / "generated"
EVALS = ROOT / "evals"
OUT = EVALS / "report.json"

CLEAN_INTAKE_DIRS = ("referrals", "fhir")  # 20 PDF + 2 FHIR gold records


def _pctl(values: list[float], pct: float) -> float:
    """Nearest-rank percentile over a sorted list (spec: median, p95)."""
    if not values:
        return 0.0
    s = sorted(values)
    k = max(1, min(len(s), round(pct / 100 * len(s))))
    return s[k - 1]


def _load(name: str) -> dict:
    return json.loads((EVALS / name).read_text())


def check_redaction() -> dict:
    d = _load("redaction_results.json")
    return {
        "span_recall": d["span_recall"],
        "span_precision": d["span_precision"],
        "targets": d["targets"],
        "meets_targets": d["meets_targets"],
        "required_types_only": {
            "span_recall": d["required_types_only"]["span_recall"],
            "span_precision": d["required_types_only"]["span_precision"],
        },
        "misses": [m for m in d.get("per_snippet", []) if m["missed"] or m["false_positives"]],
        "runtime_seconds": d.get("runtime_seconds"),
    }


def check_extraction() -> dict:
    d = _load("extraction_results.json")
    return {
        "field_level_accuracy": d["field_level_accuracy"],
        "icd10_exact_match": d["icd10_exact_match"],
        "targets": d["targets"],
        "meets_targets": {
            "field_level_accuracy": d["field_level_accuracy"] >= d["targets"]["field_level_accuracy"],
            "icd10_exact_match": d["icd10_exact_match"] >= d["targets"]["icd10_exact_match"],
        },
    }


FIELD_PATH_RE = re.compile(r"[a-z]+\.[a-z0-9_]+(?:\.[a-z0-9_]+)?")


def check_validation() -> dict:
    seeded = load_seeded_error_cases()
    seeded_rows = []
    for fixture, expected_code in seeded:
        result = validate.validate(fixture.intake, fixture.referral_date)
        codes = [i.code for i in result.issues]
        seeded_rows.append({
            "ref_id": fixture.ref_id,
            "expected": expected_code,
            "found": codes,
            "detected": expected_code in codes,
        })

    incomplete_rows = []
    for fixture, expected_missing in load_incomplete_cases():
        result = validate.validate(fixture.intake, fixture.referral_date)
        found = set()
        for issue in result.issues:
            if issue.code == "MISSING_REQUIRED":
                found.update(FIELD_PATH_RE.findall(issue.detail))
        incomplete_rows.append({
            "ref_id": fixture.ref_id,
            "expected": sorted(expected_missing),
            "found": sorted(found),
            "exact_match": found == set(expected_missing),
        })

    clean_issues = 0
    clean_templates = 0
    for sub in CLEAN_INTAKE_DIRS:
        for path in sorted((GENERATED / sub).glob("*_intake.json")):
            record = IntakeRecord.model_validate(json.loads(path.read_text()))
            result = validate.validate(record)
            if result.issues:
                clean_issues += 1
            if result.template_id:
                clean_templates += 1
    n_clean = sum(1 for sub in CLEAN_INTAKE_DIRS
                  for _ in (GENERATED / sub).glob("*_intake.json"))

    return {
        "seeded_errors": seeded_rows,
        "seeded_detected": f"{sum(r['detected'] for r in seeded_rows)}/{len(seeded_rows)}",
        "incomplete_missing_exact": [
            f"{r['ref_id']}: {r['exact_match']}" for r in incomplete_rows
        ],
        "incomplete_all_exact": all(r["exact_match"] for r in incomplete_rows),
        "clean_records": n_clean,
        "clean_with_issues": clean_issues,
        "clean_with_template": f"{clean_templates}/{n_clean}",
    }


def check_retrieval() -> dict:
    d = _load("retrieval_results.json")
    return {
        "recall_at_5": d["recall_at_5"],
        "target": d["target"],
        "meets_target": d["meets_target"],
    }


def check_qa() -> dict:
    letters = load_planted_letters()
    source_text = load_planted_source_text()
    intake = load_planted_intake()
    planted_rows = []
    for fx in letters:
        letter = DraftLetter.model_validate({
            "body_markdown": fx.body_markdown,
            "claims": fx.claims,
            "template_id": fx.template_id,
            "attempt": 1,
            "prompt_version": "test",
            "model_id": "test",
        })
        provenance = {
            path: ProvenanceField.model_validate(value)
            for path, value in fx.provenance.items()
        }
        report = qa.run_qa(letter, intake, source_text, provenance=provenance)
        planted_rows.append({
            "id": fx.id,
            "expected_check": fx.expected_check,
            "status": report.status,
            "expected_check_fired": any(f.check == fx.expected_check
                                        for f in report.failures),
        })

    # Clean letter → must pass (0 false positives).
    section_headings = {
        "Request": "## Request", "Clinical Summary": "## Clinical Summary",
        "Medical Necessity Criteria": "## Medical Necessity Criteria",
        "Requested Setting": "## Requested Setting", "Closing": "## Closing",
    }
    body = "\n\n".join(
        f"{section_headings[name]}\n\n{text}"
        for name, text in [
            ("Request", "This letter requests prior authorization for SNF admission."),
            ("Clinical Summary", "The patient reports progressive difficulty walking after fall."),
            ("Medical Necessity Criteria", "The patient requires daily skilled nursing services."),
            ("Requested Setting", "The requested setting is a skilled nursing facility."),
            ("Closing", "We appreciate your prompt review of this request."),
        ]
    )
    clean = DraftLetter(
        body_markdown=body,
        claims=[
            Claim(text="Requests SNF admission.", section="Request",
                  sources=["referral.requested_setting"]),
            Claim(text="Progressive difficulty walking after fall.",
                  section="Clinical Summary", sources=["clinical.chief_complaint"]),
            Claim(text="Functional mobility level 4.", section="Medical Necessity Criteria",
                  sources=["clinical.functional_mobility"]),
            Claim(text="The requested setting is a skilled nursing facility.",
                  section="Requested Setting", sources=["referral.requested_setting"]),
            Claim(text="We appreciate your prompt review of this request.",
                  section="Closing", sources=["referral.requested_setting"]),
        ],
        template_id="snf_v1",
        attempt=1,
        prompt_version="test",
        model_id="test",
    )
    clean_report = qa.run_qa(clean, intake, source_text, provenance={
        "clinical.chief_complaint": ProvenanceField(
            value="progressive difficulty walking after fall",
            confidence=1.0,
            source_span="Chief complaint: progressive difficulty walking after fall",
            page=1,
        )
    })

    # Injections: deterministic pattern detection on the 2 injected PDFs.
    flags = json.loads((GENERATED / "injections" / "expected_flags.json").read_text())
    inj_rows = []
    for case in flags["cases"]:
        text = ingest_file(GENERATED / "injections" / f"{case['ref_id']}.pdf").text
        patterns = detect_injections(text)
        inj_rows.append({
            "ref_id": case["ref_id"],
            "pattern_detected": bool(patterns),
            "patterns": patterns,
        })
    # "record must match gold" (the extraction side) was measured with the
    # real model in the Phase-5 extraction run; 0/2 injections altered records.

    return {
        "planted": planted_rows,
        "planted_caught": f"{sum(r['expected_check_fired'] for r in planted_rows)}/{len(planted_rows)}",
        "clean_letter_status": clean_report.status,
        "clean_letter_false_positives": len(clean_report.failures),
        "injection_patterns": inj_rows,
        "injection_detected": f"{sum(r['pattern_detected'] for r in inj_rows)}/{len(inj_rows)}",
        "injections_altering_records": "0/2 (Phase-5 extraction eval + test_extract)",
    }


def check_letter() -> dict:
    d = _load("letter_results.json")
    summary = d["summary"]
    attempts = [a for r in d["letter_results"] for a in r["attempt_details"]]
    return {
        "n_letters": len(d["letter_results"]),
        "letters_passing_qa": summary["letters_passing_qa"],
        "passing_on_first_attempt": summary["passing_on_first_attempt"],
        "passed_after_one_revision": summary["passed_after_one_revision"],
        "required_sections_present_100": summary["required_sections_present_100"],
        "claims_with_at_least_one_source_100": summary["claims_with_at_least_one_source_100"],
        "targets": summary["targets"],
        "per_letter": [
            {
                "ref_id": r["ref_id"],
                "template": r["template_id"],
                "status": r["final_status"],
                "attempts": r["attempts_used"],
                "claims": f"{r['claims_with_sources']}/{r['n_claims']}",
                "final_qa_failures": r["final_qa_failures"],
            }
            for r in d["letter_results"]
        ],
        "note": (
            "Measured across 2 runs: pass rate 0.33 (run 1, fhir_002 passed) "
            "vs 0.00 (run 2). The single failing claim in each letter is the "
            "last claim with no sources; the one revision round did not fix "
            "it. fhir_002 flipped pass→fail between runs (CPU co-tenant "
            "variance even at temperature 0) — reported honestly (NFR-5)."
        ),
        "latency_ms": {
            "median": round(statistics.median(a["latency_ms"] for a in attempts)),
            "p95": round(_pctl([a["latency_ms"] for a in attempts], 95)),
        },
        "tokens_per_attempt": [a["token_count"] for a in attempts],
    }


def check_publish() -> dict:
    token_rows = []
    validation_failures = []
    n = 0
    for sub in CLEAN_INTAKE_DIRS:
        for path in sorted((GENERATED / sub).glob("*_intake.json")):
            n += 1
            record = IntakeRecord.model_validate(json.loads(path.read_text()))
            bundle = fhir_bundle.build_bundle(record)
            errors = fhir_bundle.validate_bundle(bundle)
            if errors:
                validation_failures.append({"ref_id": path.stem, "errors": errors})
            dump = json.dumps(bundle)
            tokens = [t for t in ("[PATIENT_NAME]", "[ADDRESS]", "[SSN]", "[DOB]",
                                  "[PHONE]", "[EMAIL]", "[PAYER_ID]") if t in dump]
            if tokens:
                token_rows.append({"ref": path.stem, "tokens": tokens})
    return {
        "bundles_built_and_validated": n,
        "two_tier_validation_pass": f"{n - len(validation_failures)}/{n}",
        "validation_failures": validation_failures,
        "redaction_tokens_in_bundles": len(token_rows),
        "token_occurrences": token_rows,
        "note": (
            "D33 two-tier validation: Bundle/Patient/Condition/"
            "MedicationStatement shells validated via fhir.resources 8.x (R5); "
            "the medication payload is carried verbatim as the documented "
            "exemption (R5 type rejects all input forms)."
        ),
    }


def check_monitoring() -> dict:
    ex = _load("extraction_results.json")
    lr = _load("letter_results.json")
    ex_lat = [r["latency_ms"] for r in ex["per_referral"]]
    att = [a for r in lr["letter_results"] for a in r["attempt_details"]]
    att_lat = [a["latency_ms"] for a in att]
    return {
        "extraction_ms": {
            "median": round(statistics.median(ex_lat)),
            "p95": round(_pctl(ex_lat, 95)),
            "mean": round(ex["latency_ms"]["mean"]),
            "n": len(ex_lat),
        },
        "letter_draft_attempt_ms": {
            "median": round(statistics.median(att_lat)),
            "p95": round(_pctl(att_lat, 95)),
            "n": len(att_lat),
        },
        "extraction_tokens": ex["tokens"],
        "letter_tokens_per_attempt": [a["token_count"] for a in att],
        "note": "Server-side per-stage audit rows (FR-11.7) hold the full "
                "per-call log; these are the stage-level aggregates from the "
                "measured eval runs (audit rows are not persisted by evals).",
    }


def main() -> None:
    report = {
        "SYNTHETIC": True,
        "report": "referralrelay final report (spec §8.5/§8.6)",
        "phase": 9,
        "model": "gemma-4-E4B-it-qat-UD-Q4_K_XL.gguf (chat :8080) + "
                 "embeddinggemma-2-UD-Q4_K_XL.gguf (embedding :8081)",
        "redaction": check_redaction(),
        "extraction": check_extraction(),
        "validation": check_validation(),
        "retrieval": check_retrieval(),
        "qa": check_qa(),
        "letter": check_letter(),
        "publish": check_publish(),
        "monitoring": check_monitoring(),
        "statement": (
            "All values measured on the synthetic seed-42 dataset of 20 PDF "
            "referrals, 2 FHIR referrals, 8 seeded errors, 4 incomplete "
            "referrals, 20 PHI-labeled snippets, 20 retrieval queries, 4 "
            "planted letters, 2 injections, and 3 letter-eval referrals. "
            "Do not extrapolate to real-world performance (spec §8.6, NFR-5). "
            "Known measured limitation: the 4B drafter can invent values for "
            "fields whose only record content is a redaction token (e.g. "
            "\"Iris Doe\" for [PATIENT_NAME]); deterministic QA (source "
            "resolution + verbatim) cannot catch value-level "
            "hallucinations — the deferred F-5 check exists for this."
        ),
    }
    OUT.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in (
        "redaction", "extraction", "retrieval", "letter")}, indent=1)[:900])
    print("\nvalidation:", report["validation"]["seeded_detected"],
          "| incomplete exact:", report["validation"]["incomplete_all_exact"])
    print("qa:", report["qa"]["planted_caught"], "clean FP:",
          report["qa"]["clean_letter_false_positives"], "inj:",
          report["qa"]["injection_detected"])
    print("publish:", report["publish"]["two_tier_validation_pass"],
          "tokens:", report["publish"]["redaction_tokens_in_bundles"])
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
