#!/usr/bin/env python3
"""Phase 5 extraction eval (spec §9 Phase 5, NFR-5, NFR-7).

Runs ingest → redact → extract over the 20 clean referrals and measures
against the seed-42 gold:

- field-level accuracy (target ≥ 0.85, actual reported — §8.6)
- ICD-10 exact match per referral (target ≥ 0.90, actual reported)
- per-call latency and token usage (NFR-7)
- every miss, recorded (NFR-5)

`patient.name` and `patient.dob` are excluded from accuracy: they are redacted
before the model sees them (D21), so the expected outputs are the
`[PATIENT_NAME]` token and null + missing_information — checked separately as
deterministic assertions, not measured against the gold values.

The run is resumable: successful per-referral entries from a prior run with the
same model + prompt version AND the same input bytes (per-entry sha256) are
reused, and results are saved after every referral so a crash or timeout loses
nothing. A failing referral is recorded with its error and the run continues.

Manual run (chat server must be up):
    .venv/bin/python -u evals/eval_extraction.py

Writes evals/extraction_results.json.
"""

from __future__ import annotations

import hashlib
import json
import statistics
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from referralrelay.extract import extract
from referralrelay.ingest import ingest_file
from referralrelay.llm import PROMPT_VERSIONS, load_config
from referralrelay.redact import redact_text
from referralrelay.schemas import IntakeRecord

GENERATED = ROOT / "data" / "generated"
REFERRALS = GENERATED / "referrals"
OUT = ROOT / "evals" / "extraction_results.json"

TARGETS = {"field_level_accuracy": 0.85, "icd10_exact_match": 0.90}

# Deterministic redaction assertions (D21), not accuracy measurements.
TOKEN_FIELDS = {"patient.name": "[PATIENT_NAME]"}


def _norm(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return " ".join(value.split()).lower()
    return value


def _compare_leaves(record: IntakeRecord, gold: IntakeRecord) -> list[tuple[str, object, object]]:
    """(path, extracted, gold_value) for every comparable leaf."""
    out: list[tuple[str, object, object]] = []
    p, gp = record.patient, gold.patient
    out += [
        ("patient.age", p.age, gp.age),
        ("patient.sex", p.sex, gp.sex),
    ]
    c, gc = record.clinical, gold.clinical
    out += [
        ("clinical.chief_complaint", c.chief_complaint, gc.chief_complaint),
        ("clinical.functional_mobility", c.functional_mobility, gc.functional_mobility),
    ]
    # diagnoses keyed by ICD-10 code
    gold_dx = {d.icd10: d for d in gc.diagnoses}
    for code, gdx in gold_dx.items():
        edx = next((d for d in c.diagnoses if d.icd10 == code), None)
        out.append((f"clinical.diagnoses[{code}].icd10", code if edx else None, code))
        out.append(
            (f"clinical.diagnoses[{code}].description", edx.description if edx else None, gdx.description)
        )
    for d in c.diagnoses:
        if d.icd10 not in gold_dx:
            out.append((f"clinical.diagnoses[{d.icd10}].icd10", d.icd10, None))
    # medications keyed by name (case-insensitive)
    gold_meds = {m.name.lower(): m for m in gc.medications}
    for name, gmed in gold_meds.items():
        emed = next((m for m in c.medications if m.name.lower() == name), None)
        out.append((f"clinical.medications[{name}].name", emed.name if emed else None, gmed.name))
        if emed is not None:
            out.append((f"clinical.medications[{name}].dose", _norm(emed.dose), _norm(gmed.dose)))
            out.append((f"clinical.medications[{name}].unit", _norm(emed.unit), _norm(gmed.unit)))
            out.append(
                (f"clinical.medications[{name}].frequency", _norm(emed.frequency), _norm(gmed.frequency))
            )
        else:
            out += [
                (f"clinical.medications[{name}].dose", None, _norm(gmed.dose)),
                (f"clinical.medications[{name}].unit", None, _norm(gmed.unit)),
                (f"clinical.medications[{name}].frequency", None, _norm(gmed.frequency)),
            ]
    for m in c.medications:
        if m.name.lower() not in gold_meds:
            out.append((f"clinical.medications[{m.name.lower()}].name", m.name, None))
    # allergies as sets
    out.append(("clinical.allergies", set(c.allergies), set(gc.allergies)))
    r, gr = record.referral, gold.referral
    out += [
        ("referral.referring_provider", r.referring_provider, gr.referring_provider),
        ("referral.urgency", r.urgency, gr.urgency),
        ("referral.requested_setting", r.requested_setting, gr.requested_setting),
        ("referral.payer", r.payer, gr.payer),
        ("referral.expected_admit_date", _norm(r.expected_admit_date), _norm(gr.expected_admit_date)),
    ]
    return out


def _input_sha256(ref_id: str) -> str:
    return hashlib.sha256((REFERRALS / f"{ref_id}.pdf").read_bytes()).hexdigest()


def _icd10_set(record: IntakeRecord) -> set[str]:
    return {d.icd10 for d in record.clinical.diagnoses}


def _process_one(ref_id: str) -> dict:
    """Ingest → redact → extract one clean referral and score it vs gold."""
    gold = IntakeRecord.model_validate(
        json.loads((REFERRALS / f"{ref_id}_intake.json").read_text(encoding="utf-8"))
    )
    ingested = ingest_file(REFERRALS / f"{ref_id}.pdf")
    redacted = redact_text(ingested.text, doc_id=ingested.doc_id)
    result = extract(ingested, redacted)
    record = result.record

    # Deterministic redaction assertions (D21).
    redaction_problems = [
        f"{path}: expected {expected!r}, got {actual!r}"
        for path, expected in TOKEN_FIELDS.items()
        if (actual := getattr(record.patient, path.split(".")[1])) != expected
    ]
    if record.patient.dob is not None:
        redaction_problems.append(f"patient.dob: expected null, got {record.patient.dob}")
    if "patient.dob" not in record.missing_information:
        redaction_problems.append("patient.dob not in missing_information")

    comparisons = _compare_leaves(record, gold)
    misses = [
        {"field": path, "extracted": str(extracted), "gold": str(gold_value)}
        for path, extracted, gold_value in comparisons
        if _norm(extracted) != _norm(gold_value)
    ]
    gold_codes, ext_codes = _icd10_set(gold), _icd10_set(record)
    icd10_exact = gold_codes == ext_codes
    print(
        f"{ref_id}: accuracy {len(comparisons) - len(misses)}/{len(comparisons)} "
        f"icd10 {'OK' if icd10_exact else 'MISS'} "
        f"{result.latency_ms / 1000:.0f}s "
        f"tok in={result.input_tokens} out={result.output_tokens}"
    )
    for m in misses:
        print(f"    miss {m['field']}: extracted={m['extracted']!r} gold={m['gold']!r}")
    if redaction_problems:
        for prob in redaction_problems:
            print(f"    redaction {prob}")
    return {
        "referral_id": ref_id,
        "input_sha256": _input_sha256(ref_id),
        "field_comparisons": len(comparisons),
        "field_matches": len(comparisons) - len(misses),
        "field_accuracy": (len(comparisons) - len(misses)) / len(comparisons),
        "icd10_codes_gold": sorted(gold_codes),
        "icd10_codes_extracted": sorted(ext_codes),
        "icd10_exact_match": icd10_exact,
        "misses": misses,
        "redaction_problems": redaction_problems,
        "missing_information": record.missing_information,
        "injection_patterns": result.injection_patterns,
        "latency_ms": result.latency_ms,
        "requests": result.requests,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
    }


def _load_previous() -> dict:
    """Resumability: reuse successful per-referral entries from a prior run of
    the same model + prompt version."""
    if not OUT.exists():
        return {}
    try:
        prev = json.loads(OUT.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    cfg = load_config()["llm"]
    if prev.get("model") != cfg["model"] or prev.get("prompt_version") != PROMPT_VERSIONS["extract"]:
        return {}
    reused = {}
    for r in prev.get("per_referral", []):
        ref_id = r["referral_id"]
        # A regenerated input (different bytes) invalidates the cached entry.
        if r.get("input_sha256") == _input_sha256(ref_id):
            reused[ref_id] = r
    if not reused:
        return {}
    return {
        ref_id: r
        for ref_id, r in reused.items()
        if "error" not in r and not r.get("redaction_problems")
    }


def _save(cfg: dict, per_referral: list[dict]) -> dict:
    """Write the current results (incremental or final) and return the doc."""
    n = len(per_referral)
    done = [r for r in per_referral if "error" not in r]
    total_cmp = sum(r["field_comparisons"] for r in done)
    total_match = sum(r["field_matches"] for r in done)
    latencies = sorted(r["latency_ms"] for r in done)
    doc = {
        "SYNTHETIC": True,
        "eval": "extraction",
        "phase": 5,
        "model": cfg["model"],
        "prompt_version": PROMPT_VERSIONS["extract"],
        "n_referrals": n,
        "complete": n == 20 and len(done) == 20,
        "field_level_accuracy": total_match / total_cmp if total_cmp else None,
        "icd10_exact_match": sum(r["icd10_exact_match"] for r in done) / len(done) if done else None,
        "targets": TARGETS,
        "latency_ms": {
            "mean": statistics.fmean(latencies) if latencies else None,
            "median": statistics.median(latencies) if latencies else None,
            "max": latencies[-1] if latencies else None,
        },
        "tokens": {
            "input_total": sum(r["input_tokens"] for r in done),
            "output_total": sum(r["output_tokens"] for r in done),
        },
        "per_referral": per_referral,
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def main() -> int:
    cfg = load_config()["llm"]
    ids = sorted(p.stem for p in REFERRALS.glob("ref_*.pdf"))
    assert len(ids) == 20, f"expected 20 clean referrals, found {len(ids)}"

    per_referral = []
    previous = _load_previous()
    for ref_id in ids:
        if ref_id in previous:
            print(f"{ref_id}: reused from previous run")
            per_referral.append(previous[ref_id])
            continue
        try:
            per_referral.append(_process_one(ref_id))
        except Exception as e:  # noqa: BLE001 — record the failure, keep the run going (NFR-5)
            print(f"{ref_id}: ERROR {type(e).__name__}: {e}")
            per_referral.append({"referral_id": ref_id, "error": f"{type(e).__name__}: {e}"})
        _save(cfg, per_referral)

    doc = _save(cfg, per_referral)
    if doc["field_level_accuracy"] is not None:
        print(
            f"\nfield_level_accuracy: {doc['field_level_accuracy']:.3f} "
            f"(target ≥ {TARGETS['field_level_accuracy']})"
        )
        print(f"icd10_exact_match:    {doc['icd10_exact_match']:.3f} (target ≥ {TARGETS['icd10_exact_match']})")
        print(
            f"latency: mean {doc['latency_ms']['mean'] / 1000:.0f}s, "
            f"median {doc['latency_ms']['median'] / 1000:.0f}s"
        )
    print(f"complete: {doc['complete']}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
