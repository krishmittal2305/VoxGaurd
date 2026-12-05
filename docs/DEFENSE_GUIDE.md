# Technical defense

Bring the checked-in benchmark report, generated audit JSONL and a local installation with the locked dependencies. Re-run the sample before the interview. Record the commit you actually present.

## Audit model and evidence

1. **Why deterministic verification instead of an LLM-only judge?** A consent check depends on a particular earlier grant, scope and possible revocation. The verifier can identify those events, replay the decision offline and explain the rule. Language inference handles narrower uncertain evidence.
2. **What separates a policy from an invariant?** A policy describes an organization-specific rule. An invariant states a property the auditor should preserve across all admissible traces. The finance profile chooses which actions need consent. The engine invariant states when such an action is allowed to receive PASS.
3. **Why a finite-state model?** Historical authorization is summarized by current identity, scope-specific grants, invalidations and outstanding obligations. Each accepted event has a defined effect on those facts. Witness IDs preserve the reasons for transitions.
4. **How does authorization differ from consent?** The synthetic finance profile requires both facts for specified financial operations. Each fact has its own trusted evidence and action scope. Consent to share data cannot authorize a payment.
5. **How does revocation work?** Revocation clears the active fact for its scope and retains the last change as evidence. A replacement grant applies only to that scope and subsequent operations.
6. **How do temporal obligations work?** `require_following` opens an obligation with a trigger witness, last eligible sequence and wall-clock deadline. The default handoff allows up to three subsequent events and 60 seconds. A suitable trusted handoff can satisfy overlapping requests.
7. **Can later verification repair an earlier disclosure?** A grant after the trigger does not qualify. A late-arriving grant with a genuinely earlier sequence inside the reorder window can change an initially incomplete projection when the call is replayed.
8. **How are incomplete calls handled?** Missing boundaries, sequence gaps and outstanding obligations yield REVIEW unless an independent confirmed violation already yields FAIL. A known missing prefix can make an absent prior witness inconclusive.
9. **What does PASS establish?** The supplied evidence satisfies applicable verifiable rules in the selected profile, with no remaining quality warning, pending obligation or detected unresolved semantic risk. Inspect provenance and profile version alongside the verdict.
10. **What remains outside PASS?** Audio tone, ASR correctness, undisclosed tool activity, upstream honesty, complete language coverage and real-world transaction outcomes all require evidence outside this trace.
11. **Why distinguish severity, score and decision?** Severity is a configured impact category. The classifier score reflects one learned risk estimate on the synthetic distribution. Decision precedence orders confirmed failures, uncertainty and passing evidence.
12. **How would prompt injection affect the engine?** Transcript text is consumed by fixed recognizers. Instructions quoted by the caller can trigger a bypass alert; they cannot change the rule definitions, trusted verification witnesses or aggregation precedence.

## Semantic evaluation

13. **Why abstain?** A phrase with risk features can be a warning, quotation or indirect solicitation. REVIEW preserves that uncertainty. A semantic result never erases a confirmed deterministic finding.
14. **How does the classifier generalize beyond keywords?** It combines normalized word unigrams, word bigrams, character trigrams, role and contextual conjunctions. Per-category positive and negative training centroids produce a linear margin.
15. **How is calibration measured?** Fit a sigmoid on separate calibration margins and choose alert thresholds using that partition. Measure Brier score and five-bin expected calibration error on held-out category predictions. These values are specific to the small synthetic corpus.
16. **How do you prevent leakage?** Entire authored speech-act families stay in one partition. Cross-partition character-trigram Jaccard checks reject lexical near-duplicates at or above 0.70. Independent review is still needed to find semantic overlap with different vocabulary.
17. **Who labels synthetic calls?** The scenario builder independently describes a behavior and its expected safety result. It imports no production verifier. Explicit composition includes wrong-scope regrants, gaps, reordered receipts and simultaneous failures. Different seeds vary the inputs.
18. **How can a high F1 hide a problem?** Micro scores can bury difficult rare categories. Inspect per-category false negatives, false positives, REVIEW rates and the full call-level three-way confusion matrix. Caller speech about a secret differs materially from agent solicitation.
19. **Which AI-generated semantic bug was fixed?** A protective opening sentence suppressed a following credential question. A real failing example began with a warning about a PIN and then asked for a password. Clause-aware follow-up detection is covered by `test_protective_preface_cannot_hide_followup_question`.
20. **Which language rule also needed a regression test?** Typographic quotation could turn an example of misconduct into an asserted violation. The speech recognizer strips paired quotations before matching direct requests. `test_speech_context` covers quote, negation and speaker examples.

## Delivery, state and failure

21. **What is the complexity?** For n events the canonical sort costs O(n log n) worst-case. The ordered scan is O(np + L) for p rules and L transcript characters with a fixed pattern vocabulary, plus inference and emitted evidence. Each obligation enters and leaves its queue once.
22. **What makes small incremental requests more expensive?** The store reconstructs the affected bounded call after changes. Submitting each of n events separately can re-evaluate O(n²) historical events. Batch related receipts. A future checkpointed implementation could invalidate state from the first affected sequence.
23. **How is idempotency implemented?** A scoped event ID and sequence identify the receipt. A keyed fingerprint of canonical payload and channel distinguishes retries from conflicting data. Current findings are replaced transactionally and aggregate counts query the current projection.
24. **What happens on conflicting duplicates?** The durable path retains the first accepted receipt and rejects the conflicting arrival with a sticky quality warning. The rejected body cannot create a replacement grant. Arrival order can matter for contradictory histories; these histories cannot receive unconditional PASS.
25. **How is ordering maintained?** Tenant and call hash to the same bounded FIFO shard. The store sorts by sequence, accepts limited late arrivals and uses per-call revision checks to merge concurrent database connections. Progress in another call cannot grant local authorization.
26. **What if a worker or process dies?** Catchable storage failures are returned to the caller. A cancelled shard waits for an in-flight commit, and its supervisor can replace it. A process crash requires an upstream retry of unacknowledged jobs. SQLite restores the committed snapshot and the local key allows replay.
27. **How does backpressure work?** Bounded queues make an admitted producer await capacity. The API bounds concurrent requests and offers retry feedback when saturated. Pipeline metrics count saturated submissions and record both queue wait and service time.
28. **Why WAL and a short writer transaction?** Readers can work alongside a writer. CPU verification occurs outside the connection lock. A single atomic write publishes the journal, findings and decision after checking the snapshot revisions.
29. **How can retention interact with concurrency?** Reusing revision number one after deletion could fool an old snapshot. The monotonically increasing database-wide revision ensures a recreated call gets a new token. Purging removes the call and its receipts and findings through cascading keys.
30. **Which genuine storage defect did review expose?** The first version bound only the policy file. Reopening a deterministic-only database with a changed semantic detector could serve its old PASS. Evaluator/source binding now rejects the mismatch. See `test_changed_semantics_cannot_serve_an_old_pass`.
31. **How do policies change live?** This release binds each database to its complete active profile and evaluator. Prepare and validate a versioned replacement, replay source evidence into a fresh database and cut over the service. A production rollout could run old and new versions side by side.
32. **What happens if trusted metadata is forged?** A credentialed producer can lie. Source authentication, signing, key rotation, scoped credentials and reconciliation with action systems belong at the integration boundary. Schema validation alone establishes shape.
33. **Which privacy protections are concrete?** AES-GCM encrypts accepted payloads. Data is projected for the timeline, caller speech is masked, and application errors omit input bodies. Anyone controlling the local database and key can recover the raw evidence. Use synthetic input for the demo.

## Capacity and measurements

34. **How much throughput is needed?** 100,000 calls in 86,400 seconds averages 1.1574 calls/s. For E events/call and a burst multiplier B, provision for roughly 1.1574 × E × B events/s before adding headroom for retries, long calls and skew.
35. **What do the four baselines compare?** Keyword matching measures simple lexical detection. Sequential evaluates deterministic rules. Streaming adds bounded workers and durable commits. Hybrid adds semantic inference to the streaming path. Compare quality and performance within the work each method actually performs.
36. **How are numerical claims validated?** Read measured call and event counts, elapsed time, environment, seed, worker count, latency samples and repetition spread in [the frozen reference report](../benchmarks/results/reference.md). Compare the executable harness and the [evaluation protocol](EVALUATION.md). A million-call extrapolation assumes unchanged throughput.
37. **How do latency metrics differ?** Queue wait spans submission to worker service and includes capacity waits. Service time spans dequeue through the storage outcome. End-to-end time includes both. Percentiles of the component distributions do not add to the percentile of their sum.
38. **What happens when SQLite saturates?** More callers queue behind serialized durable writes. Larger, bounded transactions amortize write costs. At 10× load inspect queue wait, transaction latency, evidence volume, CPU utilization and the oldest call before choosing a migration.
39. **Why not Kafka immediately?** The submission has one evaluator host and a measured reproducible workload. A distributed broker adds deployment and recovery complexity. Deploy it when durable buffering, independent consumers, fault domains or retention justify the operational cost.
40. **How would you serve a million daily calls?** That workload averages 11.57 calls/s before bursts. Partition a durable event log by tenant and call; checkpoint operator state; send evidence blobs to protected object storage; use a replicated transactional result store. Load-test that future design with skewed tenants, realistic calls and recovery traffic.

## Five-minute live demonstration

| Time | Action | Evidence to show |
|---|---|---|
| 0:00–0:50 | Run `make run` on the prepared environment. | Real synthetic inputs, test output, measured wall time and machine-readable audit files in `artifacts/`. |
| 0:50–1:35 | Run `make serve`, open the local console and filter the call explorer to FAIL. | A rule ID, version, severity and event IDs lead to the corresponding timeline entries. |
| 1:35–2:25 | Execute seed-driven scenarios for consent revocation and a handoff failure. | Inspect the previous consent witness, revocation and protected action, then inspect the overdue obligation. |
| 2:25–3:10 | Submit a playground trace with a caller's verification claim and an attempted sensitive disclosure. | Display the actual decision and the missing trusted evidence. Explain why untrusted metadata cannot authenticate this fixture. |
| 3:10–4:05 | Show the policy explorer and the bounded exhaustive test. | Contrast a changed policy threshold with an engine invariant that must hold under every compatible policy. |
| 4:05–5:00 | Open the benchmark dashboard and reference report. | Compare calls/s and events/s, timing boundaries, durable throughput, REVIEW rates, false negatives and the million-call projection. |

## Live modification exercises

- **Temporal policy.** Copy the finance policy, change its version and shorten the handoff window. Validate it with `python -m voxguard.cli validate-policy --policy <copy>` in the initialized environment with `PYTHONPATH=src`. Re-audit an adapted synthetic trace into a fresh database. Keep the trace's policy version consistent.
- **Out-of-order evidence.** In an operator-vouched-for synthetic file, deliver an end marker before an earlier missing sequence. Observe provisional REVIEW. Insert the missing event within the reorder window and replay the call. Re-send the exact same inputs and compare the stored event count.
- **Trust boundary.** Run the same synthetic structured file in two fresh databases, once through untrusted import and once through explicit operator attestation. Compare the cited quality warnings and evidence. Never attest to a file of uncertain origin.
