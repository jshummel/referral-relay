"""Generate every synthetic dataset (spec §7.5). Deterministic: seed 42.

Usage (from the project root):
    .venv/bin/python data/generators/generate_all.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Generators import siblings directly; make the package dir importable.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from fhir import generate_fhir
from image_only import generate_image_only
from kb import write_gold_queries, write_kb
from phi_labels import generate_phi_labels
from planted_letters import generate_planted_letters
from referrals import (
    generate_complete,
    generate_incomplete,
    generate_injections,
    generate_seeded_errors,
)


def main() -> None:
    root = HERE.parent.parent  # project root
    generated = root / "data" / "generated"
    kb_dir = root / "data" / "kb"

    write_kb(kb_dir)
    write_gold_queries(generated / "retrieval")

    manifest = {
        "SYNTHETIC": True,
        "seed": 42,
        "datasets": {},
    }
    manifest["datasets"]["referrals"] = {
        "count": len(_r := generate_complete(generated)), "dir": "generated/referrals",
    }
    manifest["datasets"]["incomplete"] = {
        "count": len(generate_incomplete(generated)), "dir": "generated/incomplete",
    }
    manifest["datasets"]["seeded_errors"] = {
        "count": len(generate_seeded_errors(generated)), "dir": "generated/seeded_errors",
    }
    manifest["datasets"]["image_only"] = {
        "count": len(generate_image_only(generated)), "dir": "generated/image_only",
    }
    manifest["datasets"]["fhir"] = {
        "count": len(generate_fhir(generated)), "dir": "generated/fhir",
    }
    phi = generate_phi_labels(generated)
    manifest["datasets"]["phi_labels"] = {
        "snippets": phi["snippets"], "spans": phi["spans"], "dir": "generated/phi_labels",
    }
    manifest["datasets"]["planted_letters"] = {
        "count": len(generate_planted_letters(generated)), "dir": "generated/planted_letters",
    }
    manifest["datasets"]["injections"] = {
        "count": len(generate_injections(generated)), "dir": "generated/injections",
    }
    manifest["datasets"]["kb"] = {"count": 4, "dir": "kb"}

    manifest_path = generated / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    print(f"manifest: {manifest_path}")


if __name__ == "__main__":
    main()
