"""FR-4 validation and triage.

STUB (Phase 3, test-first): returns a baseline result (no issues, no template,
route review). Replaced by the real implementation in Phase 5 (spec §9). The
stub exists so that tests/test_validate.py fails on behavioral assertions
rather than ImportError (owner-approved, Phase 3 plan).
"""

from __future__ import annotations

from datetime import date

from referralrelay.schemas import IntakeRecord, Route, ValidatedRecord


def validate(record: IntakeRecord, referral_date: date | None = None) -> ValidatedRecord:
    """Validate an intake record against V-1..V-6 and select a letter template.

    Args:
        record: extracted intake record.
        referral_date: reference date from the letter's "Date:" line; V-1
            (DOB vs stated age) and V-4 (admit date on/after referral date)
            need it. Skips those checks when absent.
    """
    # STUB: no checks implemented yet (Phase 5).
    del referral_date
    return ValidatedRecord(record=record, issues=[], template_id=None, route=Route.REVIEW)
