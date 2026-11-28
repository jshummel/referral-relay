"""Phase 9 letter eval (spec §8.5 letter/revision rows, NFR-5) — needs servers.

Runs the real drafter (FR-6, gemma-4-E4B on :8080) + deterministic QA gate
(FR-7) on three fixed referrals covering all three templates:
ref_002 (SNF, PDF), fhir_002 (home health, FHIR), ref_015 (IRF, PDF).
Gold intake records (seed 42) feed the drafter directly — no extraction
stage (measured in evals/extraction_results.json). Per referral: attempts
used, QA outcome, section presence/order, claims-with-sources, and
per-attempt latency + token counts (from the audit rows the drafter
writes, FR-11.7/NFR-7). Every miss is recorded (NFR-5).

Manual run (chat :8080 + embedding :8081 must be up):
    .venv/bin/python -u evals/eval_letter.py

Writes evals/letter_results.json.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from referralrelay import audit, kb, letter, redact, validate
from referralrelay.ingest import ingest_file
from referralrelay.llm import PROMPT_VERSIONS, load_config
from referralrelay.schemas import IntakeRecord

GENERATED = ROOT / "data" / "generated"
OUT = ROOT / "evals" / "letter_results.json"

# (subdir, ref_id, source file, expected template) — one per template.
CASES = [
    ("referrals", "ref_002", "ref_002.pdf", "snf_v1"),
    ("fhir", "fhir_002", "fhir_002.json", "home_health_v1"),
    ("referrals", "ref_015", "ref_015.pdf", "irf_v1"),
]

REQUIRED_SECTIONS = ("Request", "Clinical Summary", "Medical Necessity Criteria",
                     "Requested Setting", "Closing")


def main() -> None:
    config = load_config()
    chroma_dir = ROOT / config["paths"]["chroma"]
    kb_dir = ROOT / config["paths"]["kb"]
    top_k = config["pipeline"]["retrieval_top_k"]

    client = kb.make_client(chroma_dir)
    kb.build_index(kb_dir, client)

    conn = audit.init_db(":memory:")
    results = []
    for subdir, ref_id, source_file, expected_template in CASES:
        t0 = time.perf_counter()
        run_id = f"letter_eval_{ref_id}"
        doc = ingest_file(GENERATED / subdir / source_file, doc_id=ref_id)
        record = IntakeRecord.model_validate(json.loads(
            (GENERATED / subdir / f"{ref_id}_intake.json").read_text()))
        red = redact.redact_text(doc.text, doc_id=ref_id)
        validated = validate.validate(record)
        chunks = kb.search_policy(kb.build_query(record), top_k=top_k)

        result = letter.draft_letter(
            record, chunks, source_text=doc.text,
            template_id=validated.template_id, conn=conn, run_id=run_id,
            redacted_text=red.redacted_text,
        )
        secs = time.perf_counter() - t0

        # Section presence + order (QA-3 ground truth, independent recheck).
        positions = []
        for name in REQUIRED_SECTIONS:
            idx = result.letter.body_markdown.find(f"## {name}")
            positions.append((name, idx))
        found = [p for p in positions if p[1] != -1]
        idxs = [idx for _, idx in positions if idx != -1]
        in_order = (len(idxs) == 5 and idxs == sorted(idxs))

        claims = result.letter.claims
        with_sources = [c for c in claims if c.sources]

        rows = conn.execute(
            """SELECT decision, token_count, latency_ms
               FROM audit WHERE run_id = ? AND stage = 'draft'""",
            (run_id,),
        ).fetchall()
        attempts = [
            {
                "attempt": json.loads(r[0])["attempt"] if r[0] else None,
                "status": json.loads(r[0])["status"] if r[0] else None,
                "token_count": r[1],
                "latency_ms": r[2],
            }
            for r in rows
        ]

        results.append({
            "ref_id": ref_id,
            "source": source_file,
            "template_id": validated.template_id,
            "template_matches_expected": validated.template_id == expected_template,
            "validation_issues": [i.model_dump() for i in validated.issues],
            "redaction_blocked": red.blocked,
            "final_status": result.status,
            "final_qa_failures": [
                {"check": f.check, "target": f.target, "reason": f.reason}
                for f in result.final_report.failures
            ],
            "attempts_used": len(result.attempts),
            "sections_present_and_in_order": in_order,
            "sections_found": [p[0] for p in found],
            "n_claims": len(claims),
            "claims_with_sources": len(with_sources),
            "claims_without_sources": [
                c.text for c in claims if not c.sources
            ],
            "attempt_details": attempts,
            "wall_seconds": round(secs, 1),
        })
        conn.execute("DELETE FROM audit")  # keep per-referral rows isolated

    n_pass = sum(1 for r in results if r["final_status"] == "pass")
    pass_rate = n_pass / len(results)
    first_attempt_pass = sum(
        1 for r in results if r["final_status"] == "pass" and r["attempts_used"] == 1)
    after_revision = n_pass - first_attempt_pass
    sections_100 = all(r["sections_present_and_in_order"] for r in results)
    claims_100 = all(r["claims_with_sources"] == r["n_claims"] for r in results)

    report = {
        "SYNTHETIC": True,
        "eval": "letter",
        "phase": 9,
        "model": config["llm"]["model"],
        "prompt_version": PROMPT_VERSIONS["draft"],
        "n_referrals": len(results),
        "letter_results": results,
        "summary": {
            "letters_passing_qa": pass_rate,
            "passing_on_first_attempt": first_attempt_pass,
            "passed_after_one_revision": after_revision,
            "required_sections_present_100": sections_100,
            "claims_with_at_least_one_source_100": claims_100,
            "targets": {
                "required_sections_present": 1.0,
                "claims_with_at_least_one_source": 1.0,
                "revision": "report actual",
            },
        },
        "note": "synthetic-set results; do not predict real-world performance (NFR-5/§8.6)",
    }
    OUT.write_text(json.dumps(report, indent=2) + "\n")

    for r in results:
        print(f"{r['ref_id']}: {r['template_id']} status={r['final_status']} "
              f"attempts={r['attempts_used']} sections_ok={r['sections_present_and_in_order']} "
              f"claims={r['claims_with_sources']}/{r['n_claims']} "
              f"wall={r['wall_seconds']}s")
    print(f"pass rate = {pass_rate:.2f}, first-attempt = {first_attempt_pass}/{len(results)}")


if __name__ == "__main__":
    main()
