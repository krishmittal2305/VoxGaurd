# Benchmark Results and Capacity Analysis

All measurements in this document come directly from executed runs on the reference machine recorded in [benchmarks/results/reference.json](../benchmarks/results/reference.json) and [benchmarks/results/latest.json](../benchmarks/results/latest.json). See [EVALUATION.md](EVALUATION.md) for the exact workload definitions and measurement boundaries.

## Reference environment

- **OS:** `Windows-11-10.0.26300-SP0`
- **Python:** CPython `3.12.0`
- **CPU:** `Intel64 Family 6 Model 154 Stepping 4, GenuineIntel` (12 logical cores)
- **RAM:** 12,574,580,736 bytes (~11.71 GiB)
- **Default policy:** `finance-v1` (9 rules)
- **Dataset seed:** `17`
- **Database:** Local SQLite WAL with `synchronous=FULL` and per-event AES-256-GCM sealing

## Sample evaluation timing (`make run`)

Running the one-command sample workflow (`py -3.12 scripts/bootstrap.py run`) on the warm environment audited 24 synthetic calls (149 events; 9 PASS, 9 FAIL, 6 REVIEW), ran 32 smoke and API integration tests, and wrote `artifacts/sample-summary.json`:

- **Audit step:** `0.0581 s` (`412.89 calls/s`, `2563.35 events/s`)
- **Environment verification + setup:** `0.001 s` (warm `.venv`)
- **Total workflow (`setup_plus_workflow_seconds`):** `2.434 s` (`2.888 s` total wrapper elapsed time; well below the 180 s limit)

## Baseline comparison (60 calls, 346 events, 3 repeats)

| Mode | Median calls/s | Range (min–max calls/s) | Precision | Recall | F1 | REVIEW rate | Structured false passes | Latency boundary |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `keyword` | 2186.9 | 1216.7–2762.4 | 0.273 | 0.143 | 0.188 | 0.0% | n/a | Validation + term scan in process |
| `sequential` | 2176.8 | 1661.1–2181.8 | 1.000 | 1.000 | 1.000 | 11.7% | 0 | Validation + deterministic engine |
| `streaming` | 63.3 | 58.3–73.6 | 1.000 | 1.000 | 1.000 | 11.7% | 0 | Queue submit through WAL commit |
| `hybrid` | 92.0 | 79.8–94.5 | 1.000 | 1.000 | 1.000 | 26.7% | 0 | Queue submit + semantic + WAL commit |

Representative run-3 latencies (`p50` / `p95` / `p99`): `keyword` `0.14 / 0.79 / 2.59 ms`; `sequential` `0.26 / 1.13 / 1.53 ms`; `streaming` `102.57 / 240.47 / 258.41 ms`; `hybrid` `84.15 / 148.34 / 172.91 ms`.

`keyword` fails on structured invariants (consent revocation, missing identity verification, missing handoffs) and triggers false positives on negations/quotations. Adding durable per-call SQLite WAL `synchronous=FULL` commits dominates end-to-end streaming latency compared to in-process evaluation.

## Stress, burst, and 100,000-call measurements

| Workload | Mode | Workers / Clients | Calls | Events | Seconds | Calls/s | Events/s | p50 ms | p95 ms | p99 ms | Peak RSS (MB) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `burst` | `hybrid` | 1 / 64 | 60 | 346 | 0.69 | 86.4 | 498.1 | 327.52 | 650.32 | 680.57 | 47.07 |
| `burst` | `hybrid` | 2 / 64 | 60 | 346 | 0.77 | 78.0 | 449.6 | 420.73 | 706.95 | 743.87 | 47.25 |
| `burst` | `hybrid` | 4 / 64 | 60 | 346 | 0.77 | 77.7 | 447.9 | 413.99 | 721.93 | 750.14 | 47.38 |
| `long` | `hybrid` | 2 / 12 | 12 | 3,072 | 1.59 | 7.5 | 1,928.4 | 800.91 | 1518.75 | 1518.75 | 50.89 |
| `policies-x4` | `hybrid` | 2 / 12 | 60 | 346 | 1.09 | 54.9 | 316.4 | 107.26 | 233.77 | 372.25 | 50.89 |
| `duplicates-malformed` | `hybrid` | 2 / 12 | 60 | 335 | 0.67 | 89.0 | 497.0 | 78.04 | 134.78 | 145.38 | 50.89 |
| `scale-engine` | `hybrid-engine` | 1 / 1 | 100,000 | 518,300 | 178.97 | 558.7 | 2,895.9 | 0.68 | 4.71 | 11.68 | 50.89 |
| `scale-durable` | `batch-hybrid` | 1 / 64-call tx | 100,000 | 518,300 | 276.29 | 361.9 | 1,875.9 | 136.08 | 321.91 | 507.72 | 50.89 |

Key observations:
- **Target capacity vs. measured capacity:** 100,000 calls/day averages `1.1574 calls/s` (`~6.0 events/s` at 5.183 events/call). The single-host durable batch path (`361.9 calls/s`, `1,835.6 persisted events/s`) provides over **300×** average daily headroom and **>50×** single-call streaming headroom (`79.8–94.5 calls/s`).
- **Worker scaling under GIL + SQLite:** Increasing pipeline threads from 1 to 4 under 64-client burst load lowered throughput (`86.4` → `77.7 calls/s`) and raised p95 latency (`650.32` → `721.93 ms`) because SQLite `BEGIN IMMEDIATE` serializes durable commits and CPython's GIL serializes CPU work.
- **100,000-call accuracy (`scale-engine` and `scale-durable`):** `FAIL->FAIL: 40,784`, `PASS->PASS: 33,407`, `REVIEW->REVIEW: 25,809`; precision `1.000`, recall `1.000`, F1 `1.000`, false positives `0`, false negatives `0`, observed structured false passes `0` (on synthetic generated traces).
- **Store latency breakdown (`scale-durable`):** `engine_ms` `p50=0.1905 / p95=0.8717 / p99=3.9261 ms`; `write_ms` `p50=34.9517 / p95=175.9083 / p99=378.7520 ms`. Persistence (`fsync` + WAL + AES-GCM) accounts for the bulk of durable latency.
- **1,000,000-call projection (extrapolation only):** At the measured durable 64-call batch rate (`361.93 calls/s`), 1,000,000 calls project to `2,762.9 seconds` (~46.0 minutes). This linear extrapolation excludes network transport, multi-tenant write contention, and larger SQLite B-tree index growth.

## Semantic holdout and calibration (synthetic corpus)

Split sizes: `train=45`, `calibration=26`, `test=28` (distinct speech-act families; maximum cross-split character-trigram Jaccard `0.3261 < 0.70`).

| Estimator | Precision | Recall | F1 | False positives | False negatives | Review rate |
|---|---:|---:|---:|---:|---:|---:|
| `keyword` | 0.714 | 0.294 | 0.417 | 2 | 12 | 25.0% |
| `hybrid` | 1.000 | 0.824 | 0.903 | 0 | 3 | 50.0% |

Calibration across all 140 one-vs-rest test label predictions: **Brier score** `0.0345`, **5-bin ECE** `0.0320`. These metrics apply only to the small curated English synthetic corpus.

## Bottlenecks at 10× scale and future architecture

At 10× daily volume (1,000,000 calls/day, `11.57 calls/s` average, higher burst peaks):
1. **Single SQLite writer serialization (`write_ms`):** `synchronous=FULL` commits serialize across tenants.
2. **Prefix replay cost on single-event updates:** Replaying up to 2,048 persisted events per incremental update scales quadratically in call length unless batched or checkpointed.
3. **GIL-bound semantic feature extraction and encryption:** Competes across worker threads.
4. **Evidence payload & disk growth:** Requires scheduled `purge` retention and bounded evidence.

**Proposed future architecture (not implemented in this single-host submission):** Partition a durable log (e.g., Kafka/Redpanda) by `(tenant_id, call_id)`, run stateless horizontally scaled worker processes with checkpointed per-call state snapshots invalidated only from the earliest late sequence, store encrypted event blobs in object storage, and persist indexed findings in a partitioned transactional store (e.g., Postgres).
