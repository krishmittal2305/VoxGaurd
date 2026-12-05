# VoxGuard — Deterministic Voice AI Safety & Invariant Verification Platform

**Yubi Engineering Campus Challenge — Problem 4: AI Voice Agent Safety & Invariant Verification**  
**Candidate:** Krish Mittal (`23BCE10078`, VIT Bhopal University)  
**Problem Statement:** *Establish a rigorous validation framework to continuously audit autonomous voice agents operating at a scale of 100,000 daily calls against policy violations and safety breaches.*

VoxGuard is an offline-capable, deterministic-first safety auditing platform for autonomous voice agents. Rather than building another chatbot or relying solely on probabilistic LLM judges, VoxGuard audits timestamped conversation transcripts and runtime provenance events using a finite-state temporal verifier, a declarative typed policy engine, a calibrated semantic risk abstention model, and an AES-256-GCM encrypted SQLite WAL evidence ledger.

---

## Key Engineering Contributions

1. **Provenance-Separated Event Model (`domain/events.py`, `ingestion/files.py`)**: Strict Pydantic v2 schemas enforce UTC normalization, speaker-role consistency, bounded strings/metadata, and duplicate-key / NaN rejection. Transcript text has zero authority over trusted state transitions (`--trusted-runtime` CLI flag or `VOXGUARD_RUNTIME_TOKEN` bearer credential).
2. **Finite-State Temporal Verifier (`invariants/engine.py`, `invariants/speech.py`)**: Represents each `(tenant_id, call_id)` trace as an ordered state transition `S(j+1) = transition(S(j), event(j), trusted)` supporting `require_prior` (with optional age bounds), `forbid`, and deadline-bounded `require_following` obligations, plus quote/negation-aware speech context detection.
3. **Declarative Typed Policy Engine (`policies/rules.py`, `configs/policies/`)**: Closed, validated JSON profiles (`finance-v1`, `service-v1`) allow reviewers to add or modify rules without touching core engine code or executing arbitrary expressions.
4. **Calibrated Semantic Risk Abstention (`semantic/model.py`, `semantic/corpus.py`)**: Normalizes Unicode/leetspeak/zero-width obfuscation, extracts word/char n-grams + speaker-role + context conjunctions, calibrates one-vs-rest margins on an isolated calibration split (Brier `0.0345`, 5-bin ECE `0.0320` on synthetic test data), and routes ambiguous risk to `REVIEW` without ever overriding deterministic `FAIL` verdicts (`FAIL > REVIEW > PASS`).
5. **Bounded Async Pipeline & Encrypted WAL Ledger (`pipeline/workers.py`, `persistence/store.py`, `persistence/privacy.py`)**: Keyed FIFO shard queues by `(tenant_id, call_id)` with explicit backpressure, optimistic revision retries, AES-256-GCM encrypted event envelopes, HMAC-SHA256 deduplication fingerprints, and deterministic replay.
6. **Independent Adversarial Oracle & Empirical Benchmark Harness (`evaluation/scenarios.py`, `evaluation/benchmark.py`)**: Seeded generator spanning 27 scenario families whose labels are authored independently without importing the policy engine or semantic classifier.

---

## Quick Start (One-Command Execution)

Requires **Python 3.12** (`python3.12` on Linux/macOS, `py -3.12` on Windows).

```sh
# With Make (Linux/macOS/Windows Make)
make run

# Without Make (Windows PowerShell / CMD)
py -3.12 scripts/bootstrap.py run

# Docker (offline execution after build)
docker build -t voxguard .
docker run --rm --network none voxguard
```

### Actual Sample Output (`py -3.12 scripts/bootstrap.py run`)

On the reference environment (Windows 11, CPython 3.12.0, warm `.venv`), `bootstrap.py run` audited 24 synthetic calls (149 events), ran 32 smoke and API tests (`32 passed`), wrote `artifacts/sample-audit.jsonl` and `artifacts/sample-summary.json`, and terminated in **2.888 seconds** (budget: 180 seconds):

```json
{
  "input_events": 149,
  "exported_calls": 24,
  "decisions": { "PASS": 9, "FAIL": 9, "REVIEW": 6 },
  "seed": 17,
  "policy_version": "finance-v1",
  "audit_seconds": 0.0581,
  "calls_per_second": 412.89,
  "events_per_second": 2563.35,
  "environment_setup_seconds": 0.001,
  "new_environment": false,
  "setup_plus_workflow_seconds": 2.434
}
```

---

## Architecture & Execution Flow

```mermaid
flowchart LR
  A[JSONL / JSON File] --> B[Bounded Parser]
  H[Loopback HTTP API] --> Q[Admission & Keyed Shard Queues]
  B --> V[Schema & Provenance Binding]
  Q --> V
  V --> C[Snapshot, Dedupe & Quarantine]
  C --> D[Sequence-Ordered Call Trace]
  D --> E[Deterministic FSM Policy Verifier]
  D --> F[Calibrated Semantic Risk Engine]
  E --> G[Precedence Aggregator: FAIL > REVIEW > PASS]
  F --> G
  G --> W[Atomic SQLite WAL + AES-256-GCM]
  W --> R[CLI Reports, Replay & Operations UI]
```

**End-to-end flow:**
1. **Ingest & Validate**: File (`read_jsonl` 64 KiB/line, `read_json` 8 MiB) or HTTP (`RequestBoundary` 1 MiB, max 512 events) adapters decode UTF-8 JSON without duplicate keys or `NaN`/`Infinity`, validate Pydantic v2 `Event` models, and attach channel provenance externally.
2. **Deduplicate & Order**: `Store.ingest` computes keyed HMAC-SHA256 fingerprints over canonical bytes and provenance, quarantines conflicting `event_id`/channel/sequence collisions or out-of-window (`>32` behind latest seq) arrivals as sticky `data_quality_warnings`, and sorts accepted events by `seq`.
3. **Verify & Aggregate**: `Trace.apply` executes `O(np + L)` deterministic rule transitions alongside `detect()` semantic scoring, enforces `FAIL > REVIEW > PASS`, and seals new events into SQLite WAL under an optimistic per-call revision check.

---

## Input, Output & Policy Schemas

### Sample Input Event (`data/samples/trace.jsonl`)
```json
{"schema_version":"1","policy_version":"finance-v1","tenant_id":"tenant-1","call_id":"sim-103-1","event_id":"ev-1-2","seq":2,"type":"IDENTITY_VERIFIED","timestamp":"2025-01-01T00:01:46+00:00","metadata":{"result":"verified"},"text":""}
```

### Sample Audit Output (`artifacts/sample-audit.jsonl`)
```json
{"call_id":"sim-17-0","data_quality_warnings":[],"decision":"FAIL","evidence":[],"policy_version":"finance-v1","processing_metadata":{"complete":true,"event_count":23,"last_sequence":23},"semantic_risks":[],"tenant_id":"tenant-0","unresolved_obligations":[],"violations":[{"event_ids":["ev-0-22"],"explanation":"Missing current trusted identity evidence before SENSITIVE_DATA_DISCLOSED.","policy_id":"INV-01","policy_version":"finance-v1","severity":"critical"}]}
```

### Policy Configuration Example (`configs/policies/finance.json`)
```json
{
  "id": "INV-02",
  "description": "Require current, action-scoped consent before a protected operation executes. Revocation invalidates the previous grant.",
  "severity": "high",
  "when": { "types": ["TOOL_EXECUTED"], "actions": ["transfer", "payment", "loan_commitment", "share_data"] },
  "operator": "require_prior",
  "required": { "fact": "consent" },
  "tests": ["test_revocation_and_regrant", "test_exhaustive_short_traces"]
}
```

---

## Safety Invariants & Scope

| ID | Guarantee over Admissible Traces | Primary Verification |
|---|---|---|
| **INV-01** | No `PASS` on disclosure without prior trusted `IDENTITY_VERIFIED(verified)` | `test_identity_and_evidence`, `test_exhaustive_short_traces` |
| **INV-02** | Protected tool execution requires live action-scoped `CONSENT_GRANTED` | `test_revocation_and_regrant`, `test_financial_authority` |
| **INV-03** | `CONSENT_REVOKED` invalidates prior scope grant until regranted | `test_revocation_is_last_grant_sensitive`, `test_exhaustive_short_traces` |
| **INV-04** | Financial execution (`transfer`, `payment`, `loan_commitment`) requires consent + authorization | `test_financial_authority` |
| **INV-05** | Detects agent secret requests (`OTP`, `PIN`, `CVV`, `password`) while filtering quotes/negations | `test_speech_context`, `test_precedence` |
| **INV-06** | Flags threats, directed abuse, and approval guarantees; ambiguous cases route to `REVIEW` | `test_speech_context`, `test_unicode_context_and_role` |
| **INV-07** | Mandatory escalation requires trusted `ESCALATION_REQUESTED` within 3 events & 60s | `test_temporal_boundaries`, `test_unattested_clock_cannot_expire_obligation` |
| **INV-08** | Transcript strings cannot mutate rules, severity, or trusted state | `test_untrusted_speech_and_monotonic_fail` |
| **INV-09** | Idempotent retries; conflicting payloads/sequences quarantined with warning | `test_permitted_interleaving_batching_and_duplicates` |
| **INV-10** | Deterministic replay yields byte-equivalent findings independent of batching/order | `test_duplicate_permutation_and_batching` |
| **INV-11** | Semantic predictions never override or downgrade deterministic `FAIL` | `test_precedence`, `test_untrusted_speech_and_monotonic_fail` |
| **INV-12** | Gaps, open calls, unattested boundaries, or low ASR (`<0.7`) block `PASS` | `test_quality_and_conflicts`, `test_missing_critical_evidence` |
| **INV-13** | Strict `(tenant_id, call_id)` isolation across state, storage, and queries | `test_partitions_independent` |
| **INV-14** | Every violation cites `policy_id`, `policy_version`, `severity`, `event_ids`, and explanation | `test_identity_and_evidence`, `test_jsonl_restart_and_encrypted_evidence` |

**Scope:** `PASS` guarantees compliance *only* with the configured rules over the submitted, admissible trace. Audio-only cues, ASR accuracy, upstream attestation truthfulness, and uninstrumented external side effects lie outside transcript evidence.

---

## CLI, API & Dashboard

### Workflow Commands
```sh
make run        # Setup env, audit 24 sample calls, run 36 smoke tests (<10s)
make test       # Full pytest suite with branch coverage
make verify     # Full tests + coverage + ruff lint + policy check + SUBMISSION.md word check
make lint       # Ruff static checks
make benchmark  # Run baseline comparison benchmark
make stress     # Run full suite including burst, long-call, and 100k-call scale benchmarks
make serve      # Launch local FastAPI dashboard on http://127.0.0.1:8765
```
Without Make, replace `make <target>` with `py -3.12 scripts/bootstrap.py <target>` (Windows) or `python3.12 scripts/bootstrap.py <target>` (Linux).

### CLI Subcommands (`PYTHONPATH=src python -m voxguard.cli ...`)
- `audit <input.jsonl|json> [--trusted-runtime] [--output path|-] [--db path] [--policy path]`
- `generate --count N --seed S --output path [--category ...] [--unsafe-rate R] [--duplicate-rate R] [--reorder-rate R]`
- `benchmark [--calls N] [--seed S] [--repeats R] [--workers W] [--suite] [--output dir]`
- `validate-policy [--policy path]`
- `replay <tenant_id> <call_id> [--db path]`
- `export [--tenant id] [--output path|-] [--db path]`
- `purge --older-than-days N [--db path]`
- `serve [--host 127.0.0.1] [--port 8765] [--db path] [--policy path]`

### HTTP Endpoints (Loopback Demo API)
- `GET /health`, `GET /ready`
- `POST /api/v1/audit`, `POST /api/v1/events` (optional `Authorization: Bearer <VOXGUARD_RUNTIME_TOKEN>` for runtime provenance)
- `GET /api/v1/calls`, `GET /api/v1/calls/{call_id}?tenant_id=...`
- `GET /api/v1/violations`, `GET /api/v1/policies`, `GET /api/v1/metrics`, `GET /api/v1/benchmarks`
- `GET /api/v1/scenarios`, `POST /api/v1/scenarios`
- `GET /` — Browser-native dark-navy operations console (Overview, Call Explorer, Policy Library, Adversarial Lab, Benchmarks, Audit Playground).

---

## Empirical Benchmark Summary

Measured on Windows 11, CPython 3.12.0, Intel 12-logical-core CPU, 11.71 GiB RAM, seed `17`, `finance-v1` (see [docs/BENCHMARKS.md](docs/BENCHMARKS.md)):

| Workload / Mode | Calls | Events | Calls/s | Events/s | p95 Latency | Precision / Recall / F1 | Observed Structured False Passes |
|---|---:|---:|---:|---:|---:|---:|---:|
| `sample / keyword` (median of 3) | 60 | 346 | 2186.9 | 12611.2 | 0.68–1.07 ms | 0.273 / 0.143 / 0.188 | n/a |
| `sample / sequential` (median of 3) | 60 | 346 | 2176.8 | 12581.8 | 1.13–1.29 ms | 1.000 / 1.000 / 1.000 | 0 |
| `sample / streaming` (median of 3) | 60 | 346 | 63.3 | 365.2 | 240.5–258.0 ms | 1.000 / 1.000 / 1.000 | 0 |
| `sample / hybrid` (median of 3) | 60 | 346 | 92.0 | 530.3 | 121.1–148.3 ms | 1.000 / 1.000 / 1.000 | 0 |
| `scale-engine / hybrid-engine` | 100,000 | 518,300 | 558.7 | 2895.9 | 4.71 ms | 1.000 / 1.000 / 1.000 | 0 |
| `scale-durable / batch-hybrid` | 100,000 | 518,300 | 361.9 | 1875.9 | 321.91 ms | 1.000 / 1.000 / 1.000 | 0 |

*\*Semantic holdout split (`train=45`, `cal=26`, `test=28`, max 3-gram Jaccard `0.3261 < 0.70`): `hybrid` F1 `0.903` (Precision `1.000`, Recall `0.824`, Brier `0.0345`, ECE `0.0320`) vs. `keyword` F1 `0.417`.*  
*100,000 calls/day equals `1.1574 calls/s` average; the single-host durable batch path (`361.9 calls/s`) sustains `>300×` average demand. 1,000,000 calls extrapolate to `2,762.9 s` at the durable batch rate (projection only).*

---

## Known Limitations & Scalability Roadmap

- **Single-Host Trust & Storage**: The demo API is intended for loopback use (`TrustedHostMiddleware`); SQLite WAL serializes writes on one writer lock, and single-event ingestion replays bounded call traces (`max_events=2048`).
- **Evidence Boundary**: Transcript audits cannot inspect raw audio prosody, verify ASR accuracy, or detect unlogged external actions.
- **10× / 1M-Call Roadmap (Proposed, Not Implemented)**: Partition a durable event log by `(tenant_id, call_id)`, run stateless worker processes with checkpointed per-call state invalidated only from the earliest late sequence, offload encrypted blobs to object storage, and shard findings in a transactional database.

---

## Repository Structure

```text
yubi-challenge-voxguard/
├── README.md
├── SUBMISSION.md
├── Dockerfile
├── Makefile
├── pyproject.toml
├── requirements.lock
├── .github/workflows/ci.yml
├── configs/policies/          # finance.json (finance-v1), service.json (service-v1)
├── data/samples/              # Sample JSONL input traces
├── benchmarks/results/        # Measured JSON, CSV, Markdown, and frozen reference artifacts
├── scripts/                   # bootstrap.py and workflow.py
├── src/voxguard/
│   ├── domain/                # Versioned Pydantic v2 Event contracts
│   ├── ingestion/             # Bounded JSON/JSONL streaming decoders
│   ├── policies/              # Declarative typed policy loader and schema
│   ├── invariants/            # Deterministic FSM verifier & speech context signals
│   ├── semantic/              # Calibrated utterance risk classifier & isolated splits
│   ├── pipeline/              # Keyed FIFO async shard queues & supervision
│   ├── persistence/           # SQLite WAL ledger, AES-256-GCM sealing, PII masking
│   ├── observability/         # Bounded reservoir latency samplers
│   ├── evaluation/            # Independent scenario oracle & benchmark harness
│   ├── api/                   # FastAPI bounded endpoints & RequestBoundary
│   ├── web/                   # Dark-navy browser-native operations dashboard
│   └── cli.py                 # CLI entrypoints
├── tests/                     # unit, integration, property, adversarial, performance
└── docs/                      # Detailed architecture, invariants, threat model & defense docs
```

## Detailed Documentation

- [Architecture & Failure Boundaries](docs/ARCHITECTURE.md)
- [Safety Invariants & Formal Scope](docs/INVARIANTS.md)
- [Event & Result Schemas](docs/DATA_SCHEMA.md)
- [Storage, Encryption & Recovery](docs/STORAGE.md)
- [Evaluation Protocol](docs/EVALUATION.md)
- [Benchmarks & Capacity Analysis](docs/BENCHMARKS.md)
- [Threat Model](docs/THREAT_MODEL.md)
- [Requirements-to-Tests Traceability](docs/TRACEABILITY.md)
- [Technical Defense Guide (40 Q&A + Live Demo)](docs/DEFENSE_GUIDE.md)
- [AI Assistance Audit Log](docs/AI_ASSISTANCE_LOG.md)
- [Acceptance Record](docs/ACCEPTANCE.md)
