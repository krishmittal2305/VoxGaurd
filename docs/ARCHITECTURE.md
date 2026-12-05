# Architecture and failure boundaries

VoxGuard consumes observations of an existing agent. It runs locally from source with a pinned Python environment. A trace is scoped by the ordered pair (tenant ID, call ID). The same call ID may appear under another tenant.

```mermaid
flowchart LR
  A[JSONL or JSON file] --> B[Bounded parser]
  H[Loopback HTTP] --> Q[Admission and keyed worker queues]
  Q --> B2[Validate and normalize]
  B --> B2
  B2 --> C[Load receipts and quarantine conflicts]
  C --> D[Ordered call trace]
  D --> E[Typed policy transitions]
  D --> F[Utterance risk detector]
  E --> G[Aggregate evidence]
  F --> G
  G --> W[Atomic WAL transaction]
  W --> R[Masked report, explorer and metrics]
```

## A call through the system

1. The adapter assigns provenance independently of payload fields. The default CLI and unauthenticated HTTP channel accept observations. An operator can attest a local input file, or a runtime producer can use the configured bearer token. These choices assume the operator has already verified the producer.
2. File adapters enforce byte and JSON framing limits. The API limits concurrent admission and event counts. Pydantic checks types, timezone, event-specific metadata and role consistency. Malformed records with valid routing IDs become durable quality warnings. Unroutable records return an error.
3. The store calculates an authenticated fingerprint of normalized payload and provenance. Accepted receipts and sticky quarantine reasons are partitioned by tenant and call. Changing the channel on a retry is a conflict. Within the admission window, sequence order takes precedence over delivery order.
4. For a trace prefix, the evaluator computes (S_{j+1}=T(S_j,e_j)). State contains lifecycle, scoped grants, most recent changes, deadlines and evidence references. Requirements inspect the state preceding the triggering event. A confirmed violation accumulates permanently for that canonical trace. A late correction within the supported window can legitimately change a provisional report.
5. Sparse character and word features add category-specific review signals. The aggregator records deterministic violations, unresolved obligations, semantic flags and integrity warnings separately. It chooses FAIL first, REVIEW second and PASS last.
6. A short write transaction verifies the read revision, appends encrypted receipts, replaces the projection and indexes findings. Conflicts lead to a new snapshot and bounded retry. The HTTP future resolves after the store reports a commit. The reports store no runtime clocks that could change replay equality.
7. Read endpoints return summaries and a masked event timeline. CLI export streams paginated results. For a consistent export across many calls, quiesce writers or export from a consistent SQLite backup. A healthy process can have zero audited calls.

## Costs and capacity

For (n) accepted events, ordering costs (O(n\log n)). For a fixed profile and bounded transcript size the forward pass is approximately linear. Rule lookup is indexed by type. Each temporal obligation is opened and removed once. Model inference is proportional to sparse features times the fixed label count. Active grants and pending obligations depend on scope and deadlines. Output evidence grows with the number of relevant events.

In single-event delivery the store rebuilds the bounded trace for each accepted prefix. Over one long call this can take quadratic cumulative work. Batching complete calls amortizes the reconstruction and fsync costs. The active store default caps each call at 2,048 events, with 32 sequence positions of reordering. The benchmark includes the long-call case. Total disk use grows until a retention purge. Rolling timing windows retain at most 4,096 observations.

SQLite WAL gives useful reader/writer overlap. The process serializes database transactions on its shared connection. Threads can validate and evaluate independent call snapshots between transactions. CPU-bound Python competes for the interpreter and SQLite still has one writer. The benchmark compares actual worker choices. Do not multiply one-worker throughput by the available cores.

## Recovery and future deployment

An acknowledged call projection can be rebuilt from the encrypted events and persisted quality warnings with the same evaluator and policy. Back up the matching key and a consistent database snapshot together. Write failures surface to callers. An unacknowledged in-memory request must be resubmitted with the same IDs. Ordered shard queues and an idempotent database projection implement an at-least-once retry contract when the producer retries.

At ten times the demand, start with the measured arrival mix, peak factor and tail latency. Isolate expensive utterances, limit evidence payloads, and measure the single writer under sustained load. A future deployment could partition a durable log by tenant and call, checkpoint the state machine and classifier version, and transactionally write findings into sharded storage. Multiple workers would then scale across partitions. The present submission uses a single host so a reviewer can reproduce every stage offline.

See [event schema](DATA_SCHEMA.md), [invariants](INVARIANTS.md), [storage](STORAGE.md), [measurements](BENCHMARKS.md) and [threat model](THREAT_MODEL.md).
