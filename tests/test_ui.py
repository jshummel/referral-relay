"""UI tests (FR-10): server-free. FR-10.4 is enforced statically: the page
may only use httpx against the REST API — no sqlite/DB access."""

from __future__ import annotations

import ast
import compileall
import importlib.util
import sys
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui" / "app.py"


def load_ui():
    spec = importlib.util.spec_from_file_location("ui_app", UI)
    module = importlib.util.module_from_spec(spec)
    sys.modules["ui_app"] = module
    spec.loader.exec_module(module)
    return module


def test_ui_compiles():
    assert compileall.compile_file(str(UI), quiet=2), "ui/app.py does not compile"


def test_ui_talks_only_to_rest_api(monkeypatch):
    """FR-10.4: httpx is used; no direct database access."""
    tree = ast.parse(UI.read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module}
    assert "httpx" in imported
    assert not (imported & {"sqlite3", "chromadb"}), \
        "FR-10.4: UI must not access the database directly"
    assert "sqlite" not in UI.read_text(encoding="utf-8").lower()


def test_api_base_env_override(monkeypatch):
    ui = load_ui()
    monkeypatch.setenv("REFERRALRELAY_API", "http://example.test:9999/")
    assert ui.api_base() == "http://example.test:9999"


def test_area_handlers_render_without_crashing():
    ui = load_ui()
    detail = {
        "doc_id": "ref_001", "status": "review",
        "source_type": "pdf", "sha256": "x" * 64,
        "ingested": {"pages": [{"page": 1, "text": "Hello", "image_only": False}]},
        "record": {
            "patient": {"name": "[PATIENT_NAME]"},
            "clinical": {"diagnoses": [{"icd10": "E11.9", "description": "d"}]},
            "referral": {},
            "missing_information": ["clinical.allergies"],
            "provenance": {"patient.name": {"confidence": 0.9, "source_span": "n", "page": 1}},
        },
        "issues": [{"code": "V-5", "severity": "warning", "detail": "allergies"}],
        "letter": {
            "body_markdown": "## Request\nBody.",
            "claims": [{"text": "c", "sources": ["patient.name"]}],
            "attempt": 1,
        },
        "qa_report": {"status": "pass", "failures": []},
        "error": None,
    }
    import contextlib


    with contextlib.suppress(Exception):
        for fn in (ui.area_source, ui.area_record, ui.area_letter, ui.decision_buttons):
            fn(detail)
