"""PHI label set (spec §7.5): 20 snippets, ~60 spans with positions and types.

Spans are computed against the snippet text, so positions are exact.
"""

from __future__ import annotations

import json
from pathlib import Path

# (snippet, [(span_text, phi_type), ...])
SNIPPETS = [
    (("Patient Mary Example, SSN 123-45-6789, DOB 03/14/1955, admitted for "
     "observation at 08:15."),
     [("Mary Example", "name"), ("123-45-6789", "ssn"), ("03/14/1955", "dob")]),
    (("Call the patient at (555) 014-2233 or the next of kin at (555) 099-1207 "
     "during business hours."),
     [("(555) 014-2233", "phone"), ("(555) 099-1207", "phone")]),
    ("MRN 00048211 is on file with the billing office; account 4470-8812.",
     [("00048211", "mrn"), ("4470-8812", "account_number")]),
    ("Residence: 410 Cedar Hollow Lane, Riverton, ST 04901. Fax: (555) 063-2200.",
     [("410 Cedar Hollow Lane, Riverton, ST 04901", "address"),
      ("(555) 063-2200", "phone")]),
    ("Payer ID BFP-88231; group number 77120; policy holder Harold Fiction.",
     [("BFP-88231", "payer_id"), ("77120", "group_number"),
      ("Harold Fiction", "name")]),
    (("Harold Fiction, born 1948-09-02, arrives by ambulance; bed assignment "
     "Wing B, room 204."),
     [("Harold Fiction", "name"), ("1948-09-02", "dob"), ("204", "room_number")]),
    ("Insurance card number 5590-0001-2233-4455 on the chart for Gloria Ficticia.",
     [("5590-0001-2233-4455", "insurance_number"), ("Gloria Ficticia", "name")]),
    (("Gloria Ficticia reports dizziness; her SSN 221-33-4455 was verified at "
     "registration."),
     [("Gloria Ficticia", "name"), ("221-33-4455", "ssn")]),
    (("Referral from 9 Riverside Plaza, Suite 3, Stonebridge; provider phone "
     "(555) 017-6644."),
     [("9 Riverside Plaza, Suite 3, Stonebridge", "address"),
      ("(555) 017-6644", "phone")]),
    ("MRN 00077105, allergy to penicillin, DOB 12/01/1960, room 311.",
     [("00077105", "mrn"), ("12/01/1960", "dob"), ("311", "room_number")]),
    (("Patient's next of kin: son, reachable at (555) 022-9081; SSN 654-09-8877 "
     "on the guarantor form."),
     [("(555) 022-9081", "phone"), ("654-09-8877", "ssn")]),
    ("Harbor Light Mutual policy holder ID HLM-33120, group number 55201.",
     [("HLM-33120", "payer_id"), ("55201", "group_number")]),
    (("Wendell Patten, DOB 1951-11-07, transferred from bed 12 of the east ward "
     "to room 118."),
     [("Wendell Patten", "name"), ("1951-11-07", "dob"), ("12", "room_number"),
      ("118", "room_number")]),
    (("Emergency contact phone (555) 048-3310; the patient's own line is "
     "(555) 017-6644."),
     [("(555) 048-3310", "phone"), ("(555) 017-6644", "phone")]),
    ("Patient Ruth Doefiction, DOB 1952-05-19, arrived at 09:40; MRN 00090552.",
     [("Ruth Doefiction", "name"), ("1952-05-19", "dob"), ("00090552", "mrn")]),
    (("Billing account 4470-8812 linked to Cedar Point Health plan, payer ID "
     "CPH-71902."),
     [("4470-8812", "account_number"), ("CPH-71902", "payer_id")]),
    (("Address on file: 77 Sallow Meadow Court, Lakeside, ST 04711; secondary "
     "address: c/o 12 Birch Row, Riverton."),
     [("77 Sallow Meadow Court, Lakeside, ST 04711", "address"),
      ("c/o 12 Birch Row, Riverton", "address")]),
    (("Clarence Fiction, SSN 310-44-5566, insurance number 8812-3344-5566-7788, "
     "DOB 07/22/1946."),
     [("Clarence Fiction", "name"), ("310-44-5566", "ssn"),
      ("8812-3344-5566-7788", "insurance_number"), ("07/22/1946", "dob")]),
    (("Nurse notes: Dorothy Patten, room 207, phone (555) 071-8834, group "
     "number 66310."),
     [("Dorothy Patten", "name"), ("207", "room_number"),
      ("(555) 071-8834", "phone"), ("66310", "group_number")]),
    (("Transfer sheet: Earl Ficticia, MRN 00066120, from Wing A room 105; "
     "account 5521-0033."),
     [("Earl Ficticia", "name"), ("00066120", "mrn"), ("105", "room_number"),
      ("5521-0033", "account_number")]),
]


def generate_phi_labels(base: Path) -> dict:
    out = base / "phi_labels"
    out.mkdir(parents=True, exist_ok=True)
    snippets = []
    total = 0
    for i, (text, spans) in enumerate(SNIPPETS, start=1):
        out_spans = []
        for text_span, phi_type in spans:
            start = text.find(text_span)
            assert start >= 0, f"span {text_span!r} not found in snippet {i}"
            out_spans.append({"start": start, "end": start + len(text_span),
                              "text": text_span, "type": phi_type})
            total += 1
        snippets.append({"id": f"phi_{i:03d}", "text": text, "spans": out_spans})
    payload = {
        "SYNTHETIC": True,
        "note": "All identifiers are fictional; SSN/account numbers do not pass checksums.",
        "snippets": snippets,
    }
    (out / "phi_spans.json").write_text(json.dumps(payload, indent=2) + "\n",
                                        encoding="utf-8")
    return {"snippets": len(snippets), "spans": total}
