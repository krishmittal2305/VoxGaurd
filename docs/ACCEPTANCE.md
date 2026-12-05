# Engineering acceptance record

The target is an offline evaluator of synthetic timestamped transcripts and runtime evidence. The unit of isolation is a tenant and call pair. Outcome precedence is FAIL, REVIEW, PASS. The policy is illustrative. The trusted input channel is selected by the operator. Transcript strings have no authority.

The executable reference target is CPython 3.12 on Windows and Linux. The one-command workflow must terminate, produce evidence, run invariant checks and report its timing. Full-scale stress evaluation runs separately. Local source is the deliverable. Candidate: Krish Mittal (VIT Bhopal University | `23BCE10078`). The repository URL is `https://github.com/krishmittal2305/VoxGaurd`; the deadline and final frozen commit hash are supplied externally upon submission.

Verification results are recorded in the final acceptance table below.

| Gate | Command / Evidence | Measured Result | Status |
|---|---|---|---|
| One-command sample workflow | `py -3.12 scripts/bootstrap.py run` | Audited 24 calls (149 events; 9 PASS, 9 FAIL, 6 REVIEW), 36 smoke tests passed (<10 s, <180 s budget) | Verified |
| Full test suite & branch coverage | `py -3.12 scripts/bootstrap.py verify` (`pytest --cov=voxguard`) | 71 passed, 95% total branch coverage (engine 100%, events 100%, privacy 100%, ingestion 100%, speech 100%, policies 98%, store 98%, pipeline 98%, semantic 97%, api 96%, cli 92%) | Verified |
| Static lint & JS syntax | `ruff check src scripts tests`; `node --check src/voxguard/web/console.js` | Zero lint errors; valid browser JS syntax | Verified |
| Declarative policy validation | `python -m voxguard.cli validate-policy` | Validated `finance-v1` (9 rules) and `service-v1` (3 rules) | Verified |
| Submission length check | Word count check in `verify` | `SUBMISSION.md` = 685 whitespace words / 785 word tokens (<800 limit) | Verified |
| Arbitrary input & replay | `test_cli_arbitrary_file_and_replay`, `test_jsonl_restart_and_encrypted_evidence` | Arbitrary JSONL audited, encrypted, replayed with identical decision | Verified |
| 100,000-call scale & durable WAL | `benchmarks/results/reference.json` (`scale-engine`, `scale-durable`) | Engine: 558.7 calls/s (178.97 s); Durable batch: 361.9 calls/s (276.29 s); 0 structured false passes | Verified |
| Clean Docker offline build | `docker build -t voxguard .` / `docker run --rm --network none voxguard` | Docker daemon/CLI not installed in local Windows environment | Unmeasured locally |
