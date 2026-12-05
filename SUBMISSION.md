**Submission Header:** Problem 4 – AI Voice Agent Safety & Invariant Verification
**Candidate Name:** Krish Mittal
**Institution & Roll Identifier:** VIT Bhopal University | 23BCE10078
**GitHub Repository Link:** https://github.com/krishmittal2305/VoxGaurd
**Target Commit Hash:** [TO BE FINALIZED]

## 1. Problem Definition

Autonomous voice agents handling 100,000 daily calls (~1.16 calls/s average, higher in bursts) risk disclosing customer data before verification, acting after consent revocation, soliciting OTPs or PINs, making abusive or guaranteed claims, and missing escalations. LLM-only judges lack temporal state tracking and deterministic replay. VoxGuard audits timestamped transcripts and provenance-tagged runtime events offline against formal invariants and declarative JSON policies.

## 2. Solution Approach with usecase

**User workflow (financial-support use case):**
1. Operators submit JSONL/JSON traces via CLI (`voxguard audit`) or HTTP (`POST /api/v1/audit`), separating untrusted speech from trusted runtime evidence (`--trusted-runtime` or `VOXGUARD_RUNTIME_TOKEN`).
2. VoxGuard verifies trusted `IDENTITY_VERIFIED` before `SENSITIVE_DATA_DISCLOSED`, checks action-scoped consent and authorization before `TOOL_EXECUTED`, invalidates consent upon `CONSENT_REVOKED`, and enforces 3-event/60s escalation deadlines.
3. Ambiguous speech (e.g., `"passw0rd"`) routes to human `REVIEW` while preserving deterministic `FAIL` precedence.

**Decision trade-off:** Hybrid deterministic finite-state verification plus calibrated linear semantic abstention avoids LLM latency/non-determinism while still catching lexical obfuscation.

## 3. User Interface Design wherever applicable

A loopback dark-navy console (`make serve`) offers six views backed by FastAPI and SQLite: **Overview** (verdict counts, critical violations, p95/p99 latency, queue depth), **Call Explorer** (filtered search, masked timelines, highlighted evidence IDs), **Policy Library** (`finance-v1` rules), **Adversarial Lab** (seeded scenarios), **Benchmarks**, and **Audit Playground** (live untrusted trace checks).

## 4. System Architecture & Technical Approach

Pipeline stages: bounded parsers (`read_jsonl` 64 KiB/line, `RequestBoundary` 1 MiB) → Pydantic v2 `Event` validation → HMAC-SHA256 deduplication and quarantine → `(tenant_id, call_id)` sequence sorting (`O(n log n)`) → finite-state verifier `S(j+1) = transition(S(j), event(j), trusted)` (`O(np + L)` for `p` rules and `L` chars) → calibrated centroid/sigmoid semantic abstention detector → `FAIL > REVIEW > PASS` aggregator → AES-256-GCM encrypted SQLite WAL (`synchronous=FULL`). Typed closed JSON rules (`require_prior`, `forbid`, `require_following`) prevent arbitrary expression execution.

## 5. Invariants, Concurrency & Edge Conditions

Fourteen invariants (`INV-01`–`INV-14`) enforce verification-before-disclosure, revocation-sensitive consent, dual financial authority, quote/negation-aware credential checks, temporal deadlines, prompt-injection isolation, idempotency, deterministic replay, fail-safe precedence, and tenant/call partitioning. Bounded keyed FIFO async shard queues (`Pipeline`) preserve per-call ordering with backpressure, optimistic revision checks, and at-least-once retries. Verified by 66 automated tests (93% branch coverage), including 1,296-trace exhaustive oracle enumeration, Hypothesis property checks, and fault-injection recovery.

## 6. Empirical Benchmarks & Performance Metrics

Reference measurements (`benchmarks/results/reference.json`, Windows 11, CPython 3.12.0, 12 logical cores, 11.71 GiB RAM, seed `17`, `finance-v1`):
- **60-call baselines (median of 3):** `keyword` 2186.9 calls/s (F1 0.188); `sequential` 2176.8 calls/s (F1 1.000); `streaming` 63.3 calls/s; `hybrid` 92.0 calls/s (p95 121.1–148.3 ms).
- **100,000-call engine (`scale-engine`):** 178.97 s (558.7 calls/s, 2895.9 events/s, p95 4.71 ms, RSS 50.89 MB, 0 structured false passes).
- **100,000-call durable WAL (`scale-durable`, 64-call batches):** 276.29 s (361.9 calls/s, 1875.9 events/s, p95 321.91 ms; 1M calls project to 2,762.9 s).
- **Semantic holdout (`train=45/cal=26/test=28`, Jaccard 0.3261):** `hybrid` F1 0.903 (Brier 0.0345, ECE 0.0320) vs. `keyword` F1 0.417.
- **One-command demo (`make run`):** completes 24 calls + 33 smoke tests in <10 s (budget: 180 s).

## 7. Trade-Off Analysis & Scalability Limits

SQLite WAL (`synchronous=FULL`) ensures durable single-host reproducibility exceeding 300× daily average demand, but serializes writes across tenants (1→4 burst workers dropped throughput 86.4→77.7 calls/s). Single-event updates replay bounded history (`O(n²)` over `max_events=2048`). Scaling 10× (1M calls/day) proposes (not implemented) a `(tenant_id, call_id)`-partitioned log, checkpointed stateless workers, object-stored encrypted blobs, and partitioned transactional persistence.

## 8. AI Assistance Audit Log (Mandatory)

OpenAI Codex and Antigravity (Gemini) assisted with implementation, documentation, and verification under candidate review (`docs/AI_ASSISTANCE_LOG.md`). Bugs caught and fixed:
1. `speech.py` normalized closing curly quotes before stripping quote pairs, leaving mismatched `‘` and causing false `FAIL`s; reordered quote stripping (`test_speech_context`).
2. `semantic/model.py` suppressed warnings across full utterances, masking follow-up secret requests; added clause-level inspection (`test_protective_preface_cannot_hide_followup_question`).
3. `Store` omitted evaluator/model fingerprints from DB binding, risking stale `PASS` reuse; added evaluator bundle binding (`test_changed_semantics_cannot_serve_an_old_pass`).
4. Initial 100k scenario generator omitted `TOOL_EXECUTED` in two branches (7,907 oracle mismatches); fixed generator alignment.

*(Target Commit Hash is provided externally after final freeze commit.)*
