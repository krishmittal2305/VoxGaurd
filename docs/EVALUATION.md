# Evaluation protocol

## Independent synthetic targets

`evaluation/scenarios.py` imports the standard library only. Each authored behaviour adds observations and an independent expected outcome with a reason. For example, a transfer after revocation is labelled FAIL when constructed. The oracle never calls a production predicate. Sequence numbers, timestamps, wording, action scope, grant history, tenant keys and transport perturbations are generated from the supplied seed. The compound holdout family grants replacement consent for the wrong scope. It is absent from the semantic corpus. A fixed family is a regression fixture. New seeds and independently supplied files exercise the same public event boundary.

The generator exposes `categories`, `unsafe_rate`, `events_per_call`, `max_text`, `utterance_chars`, `compose_rate`, `duplicate_rate` and `reorder_rate`. Set `utterance_chars` to control the length of filler utterances. A positive composition rate appends an independently labelled secret request or completed escalation to selected calls. The event floor includes lifecycle events. Conflict and duplication inject extra arrivals, and missing evidence can remove one. `unsafe_rate` controls the share of requested unsafe *families*. For the isolation families half of the constructed traces have a locally valid grant. Arrival order is optionally permuted by one adjacent swap. The default selects uniformly from families with the chosen pseudorandom seed. The hand-authored scenarios and synthetic wording place a limit on generalization.

## Semantic experiment

The training corpus contains 45 utterances. Its 26 calibration utterances and 28 test utterances belong to distinct speech-act families. The corpus loader checks for family overlap and rejects cross-split character-trigram Jaccard similarity of 0.70 or higher. This check detects close lexical reuse. Human inspection is still needed to detect semantic similarity. Clear English-language warning, quotation and negation examples are included alongside paraphrases, misspellings and Unicode variants.

Each one-vs-rest classifier uses the difference between positive and negative feature centroids. Its features include normalized word unigrams, word bigrams, character trigrams, speaker and lexical-context conjunctions. The calibration split fits an affine sigmoid to each classifier margin and chooses the alert threshold that maximizes calibration F1. Held-out Brier score and five-bin expected calibration error use every positive and negative category prediction. Policy-authored role and contextual checks can independently send a call to review. The fitted scores measure evidence on this curated synthetic distribution. A trained English classifier cannot establish that an arbitrary real utterance is benign.

The lexical baseline flags isolated keywords with a speaker filter. Corpus metrics treat each category as a separate binary target and report micro-averaged precision, recall and F1. Whole-call metrics define a positive as an oracle FAIL and include the full three-way confusion matrix so that missed REVIEW targets stay visible. Zero observed structured false passes applies only to checked traces and does not prove absence of implementation defects.

## Benchmark protocol

Run the full suite from an initialized environment.

```shell
python -m voxguard.cli benchmark --calls 60 --seed 17 --repeats 3 --workers 2 --suite --output benchmarks/results
```

Sample repetitions regenerate identical call sequences. Every durable run uses a newly initialized encrypted SQLite database on local storage with WAL and FULL synchronous writes. Wall time includes generating each call, validating it and producing a result. It also includes queue draining and the final metrics read for the streaming modes. Process startup, initial database creation, corpus fitting and calibration are outside the timer. Portray setup cost separately in the timed one-command demo. CPU utilization divides process CPU time by elapsed time, so 100% means one full core. RSS is the process lifetime high-water mark, shared across runs in the same benchmark invocation.

| Method | Work and latency boundary |
|---|---|
| Keyword | Validate each event and search transcript terms. Any hit flags the research baseline's call label. |
| Sequential | Validate and evaluate the deterministic engine, from input of an already generated call to decision. |
| Streaming | Submit a complete call to bounded async workers, validate, run deterministic rules and commit. |
| Hybrid | Same streaming boundary plus the semantic detector. |
| Hybrid engine at scale | Generate and validate 100,000 unique synthetic traces and evaluate both engines. Each call is released once summarized. This experiment excludes persistence. |
| Durable batches at scale | Generate the same 100,000 calls and commit encrypted evidence, findings and projections in transactions containing up to 64 calls. An acknowledgement completes the entire batch. Starting the latency timer when each call is generated includes its wait while the batch fills. |

The two in-process methods and the two durable methods share input, seed and oracle. Compare their latencies within their respective boundaries. User-visible streaming latency includes admission blocking, queue residence, processing and durable commit. Queue wait runs from submit to the beginning of shard service. Service runs from dequeue to acknowledgement. Store engine timing covers per-call planning. Write timing covers transaction execution, including contention. Latencies use nearest-rank p50, p95 and p99 on a seeded reservoir of at most 4,096 call completions. The queue and store expose their own bounded timing samples.

The default load driver offers closed batches of 12 clients and awaits all acknowledgements before offering the next batch. The burst sweep increases this to 64 clients and varies workers between one, two and four. A Python caller can set `clients` and `arrival_rate` to evaluate different concurrency and exponential interarrival gaps. Burst factor is the maximum offered client count divided by the sample configuration's count. Additional runs hold calls open to a 256-event floor, replicate rules fourfold under unique policy IDs and mix duplicates, contradictory arrivals and unsupported event types. The one-million-call estimate uses measured elapsed time at the same durable batch workload mix. It assumes unchanged CPU contention, transcript lengths, policy complexity, storage performance and arrival distribution.

The exported JSON includes environment, repetition variability, worker counts, events and calls per second, timing boundaries, queue saturation, persistence throughput, peak process RSS, CPU time, classification errors and calibration. The CSV contains the scalar results for independent plotting and the Markdown table lists the sample sizes and measured throughput for each run.
