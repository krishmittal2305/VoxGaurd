"""Command-line entry points for local, reproducible audits."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from voxguard.policies.rules import load_policy
from voxguard.ingestion.files import InputError

ROOT = Path(__file__).resolve().parents[2]


def serialize(row):
    return json.dumps(row, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def protect_output(output, inputs):
    if output == "-":
        return
    target = Path(output).resolve()
    for name in inputs:
        if name is None:
            continue
        source = Path(name).resolve()
        if target == source or (target.exists() and source.exists() and target.samefile(source)):
            raise InputError("output overlaps an input file or database; choose another path")


@contextmanager
def output_stream(output):
    if output == "-":
        yield sys.stdout
        return
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, delete=False)
    try:
        with handle:
            yield handle
        os.replace(handle.name, target)
    finally:
        Path(handle.name).unlink(missing_ok=True)


def audit_file(store, path, output, trusted=False):
    from voxguard.ingestion.files import read_json, read_jsonl
    reader = read_json(path) if Path(path).suffix.lower() == ".json" else read_jsonl(path)
    batch = []
    events = 0
    for record in reader:
        batch.append(record)
        events += 1
        if len(batch) == 256:
            store.ingest(batch, trusted=trusted)
            batch = []
    if batch:
        store.ingest(batch, trusted=trusted)
    exported = export(store, output)
    return {"input_events": events, "exported_calls": exported, "decisions": store.metrics()["decisions"]}


def export(store, output, tenant=None):
    with output_stream(output) as stream:
        offset = 0
        while True:
            rows = store.calls(tenant_id=tenant, limit=100, offset=offset)
            if not rows:
                return offset
            for row in rows:
                result = store.detail(row["tenant_id"], row["call_id"])
                result.pop("timeline", None)
                print(serialize(result), file=stream)
            offset += len(rows)


def build_parser():
    parser = argparse.ArgumentParser(prog="voxguard", description=__doc__)
    cmds = parser.add_subparsers(dest="command", required=True)
    audit = cmds.add_parser("audit", help="Ingest JSONL or a JSON array, export current calls from this database")
    audit.add_argument("input", type=Path)
    audit.add_argument("--trusted-runtime", action="store_true", help="Operator vouches for this file's runtime records")
    audit.add_argument("--output", default="-", help="JSONL result destination")
    gen = cmds.add_parser("generate", help="Generate a reproducible synthetic JSONL stream")
    gen.add_argument("--count", type=int, default=20)
    gen.add_argument("--seed", type=int, default=17)
    gen.add_argument("--category", action="append", dest="categories")
    gen.add_argument("--output", type=Path, required=True)
    gen.add_argument("--unsafe-rate", type=float)
    gen.add_argument("--events-per-call", type=int, default=0)
    gen.add_argument("--duplicate-rate", type=float, default=0)
    gen.add_argument("--reorder-rate", type=float, default=0)
    gen.add_argument("--max-text", type=int, default=256)
    bench = cmds.add_parser("benchmark", help="Measure the evaluation baselines")
    bench.add_argument("--calls", type=int, default=60)
    bench.add_argument("--seed", type=int, default=17)
    bench.add_argument("--repeats", type=int, default=3)
    bench.add_argument("--workers", type=int, default=2)
    bench.add_argument("--suite", action="store_true")
    bench.add_argument("--clients", type=int, default=12)
    bench.add_argument("--arrival-rate", type=float)
    bench.add_argument("--output", type=Path, default=ROOT / "benchmarks/results")
    cmds.add_parser("validate-policy", help="Validate a declarative policy profile")
    replay = cmds.add_parser("replay", help="Replay durable evidence for one call")
    replay.add_argument("tenant")
    replay.add_argument("call")
    report = cmds.add_parser("export", help="Export masked JSONL evidence reports")
    report.add_argument("--tenant")
    report.add_argument("--output", default="-")
    purge = cmds.add_parser("purge", help="Apply an explicit local retention cutoff")
    purge.add_argument("--older-than-days", type=int, required=True)
    serve = cmds.add_parser("serve", help="Launch the local operations console")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--host", default="127.0.0.1")
    for command in (audit, replay, report, purge, serve):
        command.add_argument("--db", type=Path, default=os.getenv("VOXGUARD_DB"))
    for name in ("audit", "replay", "export", "purge", "serve", "validate-policy"):
        cmds.choices[name].add_argument("--policy", type=Path)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            from voxguard.evaluation.scenarios import FAMILIES, generate_calls
            if args.count < 1 or (args.categories and set(args.categories) - set(FAMILIES)):
                parser.error("Provide a positive count and known categories: " + ", ".join(FAMILIES))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with output_stream(args.output) as stream:
                for case in generate_calls(args.count, seed=args.seed, categories=args.categories,
                                           unsafe_rate=args.unsafe_rate, events_per_call=args.events_per_call,
                                           duplicate_rate=args.duplicate_rate, reorder_rate=args.reorder_rate,
                                           max_text=args.max_text):
                    for event in case.events:
                        print(serialize(event), file=stream)
        elif args.command == "benchmark":
            from voxguard.evaluation.benchmark import run_benchmarks
            if min(args.calls, args.repeats, args.workers) < 1:
                parser.error("calls, repeats and workers must be positive")
            run_benchmarks(args.output, calls=args.calls, seed=args.seed, repeats=args.repeats,
                           workers=args.workers, suite=args.suite, clients=args.clients, arrival_rate=args.arrival_rate)
            print(args.output.resolve())
        elif args.command == "serve":
            import uvicorn
            from voxguard.api.app import create_app
            uvicorn.run(create_app(args.db, args.policy), host=args.host, port=args.port,
                        access_log=False, timeout_keep_alive=5, limit_concurrency=48)
        else:
            policy = load_policy(args.policy)
            if args.command == "validate-policy":
                print(serialize({"version": policy.version, "rules": len(policy.rules)}))
                return 0
            from voxguard.persistence.store import Store, demo_database
            from voxguard.semantic.model import detect
            args.db = args.db or demo_database(ROOT / "artifacts", policy)
            if args.command in {"audit", "export"}:
                protect_output(args.output, [getattr(args,"input",None),args.policy,args.db,
                                             *(str(args.db)+s for s in (".key","-wal","-shm","-journal"))])
            if args.command == "audit":
                protect_output(args.db, [args.input, args.policy])
            args.db.parent.mkdir(parents=True, exist_ok=True)
            with closing(Store(args.db, policy, detect)) as store:
                if args.command == "audit":
                    print(serialize(audit_file(store, args.input, args.output, args.trusted_runtime)), file=sys.stderr)
                elif args.command == "export":
                    export(store, args.output, args.tenant)
                elif args.command == "replay":
                    row = store.replay(args.tenant, args.call)
                    if row is None:
                        parser.exit(3, "No record for that tenant and call.\n")
                    print(serialize(row))
                elif args.command == "purge":
                    if args.older_than_days < 1:
                        parser.error("Retention must be at least one day.")
                    print(serialize({"removed_calls": store.purge(datetime.now(UTC) - timedelta(days=args.older_than_days))}))
        return 0
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        # Validation details may include raw transcript inputs.
        print(f"Could not complete {args.command} ({type(exc).__name__}). Check input format, policy and file access.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
