# Requirements to executable evidence

The property-by-property mapping for INV-01 through INV-14 is in [INVARIANTS.md](INVARIANTS.md). This matrix locates the complementary ingestion, service, semantic and execution checks. Commands assume the pinned Python environment.

| Capability | Test file and check |
|---|---|
| Schema, UTC normalization and role consistency | `tests/unit/test_engine.py` — `test_bad_event_rejected` |
| Extensible and versioned policy configuration | `tests/unit/test_engine.py` — `test_policy_loading_and_custom_predicates` |
| Safe speech recognition and quote regression | `tests/unit/test_engine.py` — `test_speech_context` |
| Independent bounded state exploration | `tests/unit/test_engine.py` — `test_exhaustive_short_traces` |
| Generated isolation, fail-safe, duplicate, ordering and evidence properties | `tests/property/test_engine_properties.py` |
| Real journal interleaving, retries and batching | `tests/property/test_stream.py` |
| Storage, restart, transcript protection and replay | `tests/integration/test_pipeline.py` — `test_jsonl_restart_and_encrypted_evidence` |
| Partial failure recovery | `tests/integration/test_pipeline.py` — `test_failed_transaction_rolls_back_all_calls_then_retries` |
| Backpressure, cancellation and worker failure | `tests/integration/test_pipeline.py` — `test_shard_interruption_saturation_and_drain`, `test_worker_failure_visible_and_retryable` |
| Concurrent updates and conflict quarantine | `tests/integration/test_pipeline.py` — `test_concurrent_connections_merge_same_call`, `test_ambiguous_ids_incomplete_evidence_and_atomic_validation` |
| Reorder limits, oversized calls and profile binding | `tests/integration/test_pipeline.py` — `test_late_event_and_call_cap`, `test_files_and_profile_binding` |
| HTTP provenance, bounded input, dashboard and arbitrary CLI files | `tests/integration/test_api.py` |
| Role/Unicode context, split isolation, unseen generated scenarios | `tests/adversarial/test_semantic.py` |
| Benchmark artifact and acknowledged processing | `tests/performance/test_benchmark.py` |

```sh
python -m pytest tests/unit/test_engine.py tests/property/test_engine_properties.py --cov=voxguard.domain --cov=voxguard.invariants --cov=voxguard.policies --cov-branch --cov-report=term-missing
python -m pytest tests/integration tests/property tests/adversarial tests/performance
```

Coverage measures execution of source and branches. The bounded independent oracle, explicit adverse cases, fault injection and mismatched-provenance checks supply distinct correctness evidence.
