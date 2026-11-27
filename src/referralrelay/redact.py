"""FR-2 PHI redaction.

STUB (Phase 3, test-first): detects nothing, masks nothing, never blocks.
Replaced by the real implementation in Phase 4 (spec §9). The stub exists so
that tests/test_redact.py fails on behavioral assertions rather than
ImportError (owner-approved, Phase 3 plan).
"""

from __future__ import annotations

from referralrelay.schemas import RedactedDoc

# Typed replacement tokens (FR-2.3); tests pin this contract.
TOKENS = {
    "ssn": "[SSN]",
    "mrn": "[MRN]",
    "dob": "[DOB]",
    "phone": "[PHONE]",
    "email": "[EMAIL]",
    "address": "[ADDRESS]",
    "name": "[PATIENT_NAME]",
    # Extended label-set types (measured, not gating):
    "room_number": "[ROOM]",
    "account_number": "[ACCOUNT]",
    "payer_id": "[PAYER_ID]",
    "group_number": "[GROUP]",
    "insurance_number": "[INSURANCE]",
}


def _find_phi(text: str) -> list[dict]:
    """Return PHI spans as {start, end, type} dicts. STUB: none yet (Phase 4)."""
    return []


def _mask(text: str) -> tuple[str, int]:
    """Apply typed tokens to all PHI spans. STUB: text unchanged (Phase 4)."""
    return text, 0


def redact_text(text: str, doc_id: str = "test", rescan: bool = True) -> RedactedDoc:
    """Redact PHI from `text` (FR-2.1..FR-2.3, FR-2.5).

    After masking, a residual rescan runs (config pipeline.redaction_rescan):
    if any PHI pattern still matches the redacted text, the doc is blocked
    with reason `residual_phi` (FR-2.5).
    """
    redacted, count = _mask(text)
    blocked = rescan and bool(_find_phi(redacted))
    return RedactedDoc(
        doc_id=doc_id,
        redacted_text=redacted,
        redaction_count=count,
        blocked=blocked,
    )
