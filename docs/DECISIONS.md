# Decision log (newest first)
<!-- ADR-lite. Agents: check here before proposing an alternative to an existing choice.
     2026-11-27: D1–D13 ported from ReferralRelay_SPEC.md v1.4 Appendix C (approved with the spec). -->

## 2026-11-27: Spec-level decisions D1–D13 (spec Appendix C)
- Status: accepted (approved with spec v1.4)
- Context: architecture of the referral → PA-letter pipeline.
- Decision: D1 100% synthetic data, fixed seed · D2 llama.cpp GGUF, owner-managed local
  `llama-server` (separate chat + embedding servers) · D3 Pydantic AI for extractor/drafter ·
  D4 dense embeddings in ChromaDB · D5 deterministic QA checks are the only authority over
  letter status · D6 one revision round, then escalate to review · D7 REST + MCP over the same
  services · D8 test-first for core logic + system verification + eval report · D9 env in
  `.venv/`, weights in `models/`, `llama-server` from owner-managed PATH install · D10 FHIR R4
  bundle + PDF output · D11 Dockerfile written, cloud documented not performed · D12
  EmbeddingGemma 2 at native 768 dims (no MRL truncation in v1.0) · D13 gemma-4-E4B-it-qat
  text-only with MTP draft model.
- Consequences: see spec §10 risk table; "never reduced" list in §9.
