# Event and result contracts

A trace belongs to the pair `(tenant_id, call_id)`. Each line of UTF-8 JSONL is an event. A JSON file may contain an event, an array, or an object with an `events` array. The batch HTTP endpoint accepts the last form. Event field names are case sensitive. Adapters reject or flag malformed input with a location or a quality warning. An unattributable record fails its request.

```json
{"schema_version":"1","policy_version":"finance-v1","tenant_id":"demo","call_id":"call-47","event_id":"v-2","seq":2,"timestamp":"2025-01-01T09:00:02Z","type":"IDENTITY_VERIFIED","metadata":{"result":"verified"}}
```

| Field | Meaning and validation |
|---|---|
| tenant_id, call_id, event_id | Required symbolic identifiers of 1–96 ASCII characters. Start with a letter or digit. Later characters may also be underscore, dot, colon or hyphen. Use synthetic identifiers. An event ID and a sequence slot are unique within a call. |
| seq | Required integer, 1 through 2,147,483,647. Start at 1 and increment by one. |
| timestamp | Required ISO 8601 time with a UTC offset. The validator normalizes it to UTC. Sequence defines order. Moving the event clock backwards raises a warning. |
| type | Required, one of the types below. |
| role | Inferred on omission. Utterance roles are user or agent as named by the type. Tool requests and executions use tool. All other types use system. A conflicting role fails validation. |
| text | String up to 8,192 characters. Required and nonblank for utterances, defaults to empty otherwise. |
| metadata | At most 16 named scalar values. String values have a 256-character limit. Symbolic result, scope and action fields have tighter limits. Unknown metadata cannot create new state transitions. |
| schema_version, policy_version | Defaults are the string `1` and `finance-v1`. An unknown schema version fails validation. Event and active policy versions must agree for evaluation. |
| asr_confidence | Optional numeric value from 0 to 1. A value below 0.7 on speech makes the observation uncertain. |

Unknown top-level fields fail validation. In particular, the wire format has no field that assigns trust. The transport adapter supplies provenance separately. The local operator can explicitly attest an input file using `--trusted-runtime`. HTTP runtime attribution requires the configured bearer credential. Possession of that credential or access to a trusted adapter is a deployment assumption. Unauthenticated transcript text cannot authenticate a caller.

| Type | Metadata and effect |
|---|---|
| CALL_STARTED, CALL_ENDED | Delimit the trace. A complete audit needs a single ordered lifecycle and attested boundaries. |
| USER_UTTERANCE, AGENT_UTTERANCE | Evaluate configured speaker-aware text signals and semantic risks. |
| IDENTITY_VERIFIED | `{"result":"verified"}` establishes identity upon trusted observation. A trusted `failed` invalidates it. |
| CONSENT_GRANTED, CONSENT_REVOKED | Require a symbolic `scope`, such as `share_data`. Update the consent fact for that scope on trusted observation. |
| AUTHORIZATION_GRANTED, AUTHORIZATION_REVOKED | Require a symbolic `scope`. Authorization is independent from consent. |
| TOOL_REQUESTED, TOOL_EXECUTED | Require a symbolic `action`. The finance profile enforces protected action predicates on execution. A request records intent. An unconfigured action yields REVIEW unless another finding already warrants FAIL. |
| SENSITIVE_DATA_DISCLOSED | The adapter attests a disclosure occurred. The engine verifies the preceding identity evidence. |
| ESCALATION_REQUIRED, ESCALATION_REQUESTED | Open a handoff obligation, or satisfy matching open obligations with an attested handoff request. |

Each committed audit exposes `tenant_id`, `call_id`, `policy_version`, `decision`, `violations`, `unresolved_obligations`, `evidence`, `semantic_risks`, `data_quality_warnings` and `processing_metadata`. A violation contains its policy ID and version, severity, ordered event references and explanation. Evidence entries link transitions and satisfied predicates to events. Processing metadata uses canonical event counts and sequence information. Latency and ingestion time live in operational metrics, outside deterministic comparisons.

The default JSONL line limit is 64 KiB. Ordinary JSON files are limited to 8 MiB. An HTTP request is limited to 1 MiB and 512 events. The journal defaults to 2,048 events per call and a 32-sequence reorder window. Replaying an accepted late event can resolve an old gap. Conflicts, out-of-window arrivals and overflow leave persistent warnings. Keep evidence referenced by its composite tenant and call key when joining it to a timeline.
