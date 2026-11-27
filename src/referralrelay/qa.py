"""FR-7 deterministic QA gate.

STUB (Phase 3, test-first): always passes, no failures. Replaced by the real
implementation in Phase 7 (spec §9). The stub exists so that
tests/test_qa.py fails on behavioral assertions rather than ImportError
(owner-approved, Phase 3 plan).
"""

from __future__ import annotations

from referralrelay.schemas import DraftLetter, IntakeRecord, ProvenanceField, QAReport

# FR-6.2 required sections, in order.
REQUIRED_SECTIONS = (
    "Request",
    "Clinical Summary",
    "Medical Necessity Criteria",
    "Requested Setting",
    "Closing",
)


def run_qa(
    letter: DraftLetter,
    record: IntakeRecord,
    source_text: str,
    provenance: dict[str, ProvenanceField] | None = None,
) -> QAReport:
    """Run the deterministic QA gate (QA-1 trace, QA-2 verbatim, QA-3 sections).

    Args:
        letter: draft letter with claims.
        record: intake record; QA-1 resolves field-path sources against it.
        source_text: full pre-redaction source document text; QA-2 checks
            provenance spans verbatim against it (whitespace-normalized).
        provenance: provenance under test; defaults to record.provenance.
            Planted-letter fixtures carry their own, tampered provenance.
    """
    del letter, record, source_text, provenance
    # STUB: no checks implemented yet (Phase 7).
    return QAReport(status="pass", failures=[])
