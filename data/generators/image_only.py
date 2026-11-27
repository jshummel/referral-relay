"""Image-only PDFs (spec §7.5): 2 PDFs with no text layer.

Expected routing: image_only_unsupported. The image is generated in pure
Python (PNG via zlib) so no extra dependency is needed.
"""

from __future__ import annotations

import json
import struct
import zlib
from datetime import datetime
from pathlib import Path

from fpdf import FPDF


def make_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(rgb) * width
    idat = zlib.compress(row * height)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


CASES = [
    ("img_001", (200, 120), (230, 220, 200)),
    ("img_002", (180, 100), (210, 225, 235)),
]


def generate_image_only(base: Path) -> list[dict]:
    out = base / "image_only"
    out.mkdir(parents=True, exist_ok=True)
    (out / "expected_route.json").write_text(
        json.dumps(
            {
                "SYNTHETIC": True,
                "cases": [
                    {"ref_id": ref_id, "expected_route": "image_only_unsupported"}
                    for ref_id, _, _ in CASES
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    results = []
    for ref_id, (w, h), rgb in CASES:
        png_path = out / f"{ref_id}_page.png"
        png_path.write_bytes(make_png(w, h, rgb))
        pdf = FPDF()
        pdf.set_creation_date(datetime(2026, 1, 1))
        pdf.add_page()
        pdf.image(str(png_path), x=20, y=20, w=120)
        pdf_path = out / f"{ref_id}.pdf"
        pdf.output(str(pdf_path))
        results.append({"ref_id": ref_id, "expected_route": "image_only_unsupported"})
    return results
