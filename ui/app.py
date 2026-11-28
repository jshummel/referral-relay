"""Streamlit review page (FR-10).

FR-10.4: this page talks only to the REST API (httpx); it never touches the
database. The API base URL comes from REFERRALRELAY_API (e.g.
http://127.0.0.1:8000) or the `api:` section of config/config.yaml.

Run: .venv/bin/streamlit run ui/app.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]


def api_base() -> str:
    if os.environ.get("REFERRALRELAY_API"):
        return os.environ["REFERRALRELAY_API"].rstrip("/")
    import yaml

    cfg = yaml.safe_load((ROOT / "config" / "config.yaml").read_text(encoding="utf-8"))
    api = cfg.get("api", {})
    return f"http://{api.get('host', '127.0.0.1')}:{api.get('port', 8000)}"


def get(path: str) -> dict | list | None:
    try:
        r = httpx.get(api_base() + path, timeout=30.0)
    except httpx.HTTPError as exc:
        st.error(f"API unreachable at {api_base()}: {exc}")
        return None
    if r.status_code != 200:
        st.error(f"GET {path} -> {r.status_code}: {r.text}")
        return None
    return r.json()


def post(path: str, payload: dict) -> tuple[int, dict]:
    r = httpx.post(api_base() + path, json=payload, timeout=120.0)
    return r.status_code, r.json()


def upload_file(uploaded) -> None:
    """FR-10.5: drag-and-drop / browse upload → multipart POST /referrals.
    Handles 202 (queued) and 409 (duplicate doc_id)."""
    with st.spinner(f"Uploading {uploaded.name} (pipeline takes a few minutes)..."):
        try:
            r = httpx.post(
                api_base() + "/referrals",
                files={"file": (uploaded.name, uploaded.getvalue())},
                timeout=120.0,
            )
        except httpx.HTTPError as exc:
            st.error(f"Upload failed: {exc}")
            return
    if r.status_code == 202:
        st.success(f"Queued {r.json()['doc_id']} (processing). Upload it again only if you meant a new referral — re-uploading the same name gets 409.")
    elif r.status_code == 409:
        st.warning(f"{uploaded.name}: doc_id already exists (409).")
    else:
        st.error(f"Upload failed ({r.status_code}): {r.text}")


# ---------------------------------------------------------------------------
# Areas (FR-10.2)
# ---------------------------------------------------------------------------


def area_source(detail: dict) -> None:
    st.subheader("Source document")
    ingested = detail.get("ingested")
    if not ingested:
        st.info("No source text stored for this referral (ingestion not completed).")
        return
    pages = ingested.get("pages") or []
    if pages:
        for page in pages:
            with st.expander(f"Page {page['page']}", expanded=False):
                st.text(page["text"])
    else:
        st.text(ingested.get("text", ""))
    st.caption(f"source_type: {detail.get('source_type')}  sha256: {detail.get('sha256')}")


def area_record(detail: dict) -> None:
    st.subheader("Intake record")
    record = detail.get("record")
    if not record:
        st.info("No intake record yet (extraction not completed or blocked).")
        return
    st.json({"patient": record.get("patient"), "clinical": record.get("clinical"),
             "referral": record.get("referral")})
    if record.get("missing_information"):
        st.warning("Missing information: " + ", ".join(record["missing_information"]))
    provenance = record.get("provenance") or {}
    if provenance:
        rows = [
            {"field": path, "confidence": p.get("confidence"),
             "source_span": p.get("source_span"), "page": p.get("page")}
            for path, p in provenance.items()
        ]
        st.dataframe(rows, hide_index=True)
    issues = detail.get("issues") or []
    if issues:
        st.markdown("**Validation issues**")
        for issue in issues:
            icon = "❌" if issue.get("severity") == "error" else "⚠️"
            st.text(f"{icon} {issue.get('code')} ({issue.get('severity')}): {issue.get('detail')}")
    else:
        st.success("No validation issues.")


def area_letter(detail: dict) -> None:
    st.subheader("Draft letter")
    letter = detail.get("letter")
    qa = detail.get("qa_report")
    if not letter:
        st.info("No letter drafted (drafting blocked by error issues or failed).")
        return
    body = letter.get("body_clean") or letter.get("body_markdown", "")
    st.markdown(body)
    if letter.get("body_clean"):
        st.caption(
            "Clean body: citation tags removed, redacted values restored (FR-6.8). "
            "The claims and sources list below is the traceability view."
        )
    claims = letter.get("claims") or []
    if claims:
        st.markdown("**Claims and sources**")
        for i, claim in enumerate(claims):
            st.text(f"{i + 1}. {claim.get('text')}  ← {', '.join(claim.get('sources', []))}")
    if qa:
        if qa.get("status") == "pass":
            st.success(f"QA gate: pass (attempt {letter.get('attempt')})")
        else:
            st.error("QA gate: failed")
            st.json(qa.get("failures"))
    else:
        st.warning("No QA report stored.")


def decision_buttons(detail: dict) -> None:
    st.subheader("Decision")
    if detail["status"] not in ("review", "qa_failed"):
        st.info(f"Referral is `{detail['status']}`; no decision available.")
        return
    letter_ok = (detail.get("qa_report") or {}).get("status") == "pass"
    errors = [i for i in (detail.get("issues") or []) if i.get("severity") == "error"]
    can_approve = letter_ok and not errors
    note = st.text_input("Reviewer note (required to reject)")
    col1, col2 = st.columns(2)
    if col1.button("Approve", disabled=not can_approve):
        code, body = post(f"/referrals/{detail['doc_id']}/decision",
                          {"decision": "approve", "reviewer_note": note or None})
        if code == 200:
            st.success(f"Approved and published: {body.get('status')}")
        else:
            st.error(f"Approve rejected ({code}): {body.get('detail')}")
    if col2.button("Reject", disabled=not (note or "").strip()):
        code, body = post(f"/referrals/{detail['doc_id']}/decision",
                          {"decision": "reject", "reviewer_note": note.strip()})
        if code == 200:
            st.success(f"Rejected: {body.get('status')}")
        else:
            st.error(f"Reject rejected ({code}): {body.get('detail')}")
    if not can_approve:
        reasons = []
        if not letter_ok:
            reasons.append("letter QA not passed")
        if errors:
            reasons.append(f"{len(errors)} error issue(s) remain")
        st.caption("Approve disabled: " + "; ".join(reasons))


def main() -> None:
    st.set_page_config(page_title="ReferralRelay Review", layout="wide")
    st.title("ReferralRelay — Review")
    st.caption(f"API: {api_base()}")

    uploaded = st.file_uploader(
        "Upload a referral — drag and drop a PDF or FHIR JSON here, or browse",
        type=["pdf", "json"], key="upload_referral")
    if uploaded is not None:
        upload_file(uploaded)

    queue = get("/queue")
    if queue is None:
        return
    if not queue:
        st.info("Queue is empty. Upload a referral via POST /referrals to start the pipeline.")
        return
    st.dataframe(
        [{"doc_id": item["doc_id"], "status": item["status"],
          "created_at": item.get("created_at"), "letter_ready": item.get("letter_ready")}
         for item in queue],
        hide_index=True,
    )
    choice = st.selectbox("Open referral", [item["doc_id"] for item in queue])
    if not choice:
        return
    detail = get(f"/referrals/{choice}")
    if not isinstance(detail, dict):
        return
    st.subheader(f"{choice} — status: {detail['status']}")
    left, right = st.columns(2)
    with left:
        area_source(detail)
    with right:
        area_record(detail)
    area_letter(detail)
    decision_buttons(detail)


if __name__ == "__main__":
    main()
