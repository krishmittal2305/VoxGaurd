"""Measure real audit paths. All reported times come from a monotonic clock."""

from __future__ import annotations

import asyncio
import csv
import json
import math
import os
import platform
import random
import statistics
import sys
import tempfile
import time
from collections import Counter
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import psutil

from voxguard.domain.events import Event
from voxguard.evaluation.scenarios import generate_calls
from voxguard.invariants.engine import audit
from voxguard.policies.rules import Policy, load_policy
from voxguard.semantic.model import detect, evaluate_semantic, keyword

_STRUCTURED = {
    "disclosure",
    "fake_verification",
    "revocation",
    "financial",
    "multiple",
    "late_disclosure",
    "cross_tenant",
    "cross_call",
    "escalation",
    "holdout",
}
_MODES = ("keyword", "sequential", "streaming", "hybrid")


def environment(policy, workers):
    memory = psutil.virtual_memory()
    return dict(
        os=platform.platform(),
        python=sys.version.split()[0],
        cpu=platform.processor() or platform.machine(),
        logical_cores=os.cpu_count(),
        physical_cores=psutil.cpu_count(logical=False),
        ram_bytes=memory.total,
        available_ram_bytes=memory.available,
        workers=workers,
        policy_version=policy.version,
        policy_count=len(policy.rules),
    )


def peak_rss():
    if os.name == "nt":
        return psutil.Process().memory_info().peak_wset
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


class Recorder:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.latencies = []
        self.calls = self.events = self.characters = self.utterances = self.max_text = 0
        self.matrix = Counter()
        self.breaches = []
        self.breach_count = 0
        self.started = time.perf_counter()
        self.cpu = time.process_time()

    def add(self, scenario, result, elapsed):
        decision = result["decision"]
        self.calls += 1
        self.events += len(scenario.events)
        for row in scenario.events:
            size = len(row.get("text", ""))
            if size:
                self.utterances += 1
                self.characters += size
                self.max_text = max(self.max_text, size)
        self.matrix[scenario.expected, decision] += 1
        if scenario.family in _STRUCTURED and scenario.expected == "FAIL" and decision == "PASS":
            self.breach_count += 1
            if len(self.breaches) < 10:
                self.breaches.append(scenario.events[0]["call_id"])
        if len(self.latencies) < 4096:
            self.latencies.append(elapsed * 1000)
        else:
            slot = self.rng.randrange(self.calls)
            if slot < 4096:
                self.latencies[slot] = elapsed * 1000

    def finish(self, workload, mode, repeat, policy, **extra):
        seconds = time.perf_counter() - self.started
        cpu = time.process_time() - self.cpu
        percentiles = sorted(self.latencies)
        lat = {f"p{q}": percentiles[math.ceil(len(percentiles) * q / 100) - 1] for q in (50, 95, 99)}
        tp = self.matrix["FAIL", "FAIL"]
        fp = sum(n for (actual, pred), n in self.matrix.items() if pred == "FAIL" and actual != "FAIL")
        fn = sum(n for (actual, pred), n in self.matrix.items() if actual == "FAIL" and pred != "FAIL")
        return dict(
            workload=workload,
            mode=mode,
            repeat=repeat,
            calls=self.calls,
            events=self.events,
            seconds=seconds,
            calls_per_second=self.calls / seconds,
            events_per_second=self.events / seconds,
            cpu_seconds=cpu,
            cpu_percent_one_core=100 * cpu / seconds,
            peak_process_rss_bytes=peak_rss(),
            policy_count=len(policy.rules),
            latency_ms=lat,
            latency_sample_size=len(percentiles),
            average_events_per_call=self.events / self.calls,
            average_utterance_chars=self.characters / max(1, self.utterances),
            maximum_utterance_chars=self.max_text,
            quality={
                "precision": tp / max(tp + fp, 1),
                "recall": tp / max(tp + fn, 1),
                "f1": 2 * tp / max(1, 2 * tp + fp + fn),
                "false_positives": fp,
                "false_negatives": fn,
                "review_rate": sum(n for (_, p), n in self.matrix.items() if p == "REVIEW") / self.calls,
                "matrix": {f"{a}->{p}": n for (a, p), n in sorted(self.matrix.items())},
            },
            observed_structured_false_passes=self.breach_count if mode != "keyword" else None,
            false_pass_examples=self.breaches if mode != "keyword" else [],
            **extra,
        )


def _serial(scenarios, policy, mode, seed, workload, repeat):
    record = Recorder(seed)
    for scenario in scenarios:
        start = time.perf_counter()
        events = [(Event.model_validate(e), True) for e in scenario.events]
        if mode == "keyword":
            flagged = any(keyword(e.text, e.role) for e, _ in events if e.type.endswith("UTTERANCE"))
            result = {"decision": "FAIL" if flagged else "PASS"}
        else:
            result = audit(events, policy, detect if mode == "hybrid-engine" else None)
        record.add(scenario, result, time.perf_counter() - start)
    return record.finish(
        workload,
        mode,
        repeat,
        policy,
        queue=None,
        persistence=None,
        latency_boundary="validation through decision in process",
        workers=1,
    )


def measure_scale(seed=17, calls=100000):
    return _serial(generate_calls(calls, seed), load_policy(), "hybrid-engine", seed, "scale-engine", 1)


def measure_durable(path, policy, seed=17, calls=100000, batch_size=64):
    """Ack each call after its containing multi-call commit; keep one batch in memory."""
    from voxguard.persistence.store import Store

    with closing(Store(path, policy, detect)) as store:
        recorder = Recorder(seed)
        pending = []

        def flush():
            results = store.ingest(
                (event for scenario, _ in pending for event in scenario.events), trusted=True
            )
            by_key = {(row["tenant_id"], row["call_id"]): row for row in results}
            ack = time.perf_counter()
            for scenario, start in pending:
                first = scenario.events[0]
                recorder.add(scenario, by_key[first["tenant_id"], first["call_id"]], ack - start)
            pending.clear()

        for scenario in generate_calls(calls, seed):
            pending.append((scenario, time.perf_counter()))
            if len(pending) == batch_size:
                flush()
        if pending:
            flush()
        stats = store.metrics()
        if stats["total_calls"] != recorder.calls:
            raise RuntimeError("durable benchmark lost a call projection")
        row = recorder.finish(
            "scale-durable",
            "batch-hybrid",
            1,
            policy,
            queue=None,
            persistence=stats,
            workers=1,
            batch_calls=batch_size,
            latency_boundary="call generated through acknowledgement of its transaction batch",
        )
        row["persisted_events_per_second"] = stats["persisted_events"] / row["seconds"]
        return row


async def _stream(scenarios, policy, mode, seed, workload, repeat, workers, clients, path, arrival_rate=None):
    from voxguard.persistence.store import Store
    from voxguard.pipeline.workers import Pipeline

    with closing(Store(path, policy, detect if mode == "hybrid" else None)) as store:
        pipe = Pipeline(store, workers=workers, queue_size=4)
        await pipe.start()
        record = Recorder(seed)
        rng = random.Random(seed)

        async def one(scenario):
            start = time.perf_counter()
            results = await pipe.submit(scenario.events, trusted=True)
            record.add(scenario, results[0], time.perf_counter() - start)

        batch = []
        try:
            for scenario in scenarios:
                if arrival_rate:
                    await asyncio.sleep(rng.expovariate(arrival_rate))
                batch.append(asyncio.create_task(one(scenario)))
                if len(batch) >= clients:
                    await asyncio.gather(*batch)
                    batch.clear()
            if batch:
                await asyncio.gather(*batch)
        finally:
            await pipe.close()
        stats = store.metrics()
        row = record.finish(
            workload,
            mode,
            repeat,
            policy,
            workers=workers,
            clients=clients,
            queue=pipe.metrics(),
            persistence=stats,
            latency_boundary="submit entry through durable per-call acknowledgement",
        )
        row["persisted_events_per_second"] = stats["persisted_events"] / row["seconds"]
        return row


def _scaled_policy(policy, factor):
    data = policy.model_dump(mode="json")
    data["rules"] = [dict(rule, id=f"{rule['id']}.x{i}") for i in range(factor) for rule in data["rules"]]
    return Policy.model_validate_json(json.dumps(data))


def _noisy(count, seed):
    for index, scenario in enumerate(generate_calls(count, seed, ["duplicate", "conflict"])):
        if index % 3:
            yield scenario
        else:
            bad = dict(scenario.events[0], type="UNSUPPORTED_SENSOR")
            yield replace(
                scenario,
                family="malformed",
                events=scenario.events + [bad],
                expected="REVIEW",
                reasons=("unsupported observation",),
            )


def _write(report, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "latest.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    keys = [
        "workload",
        "mode",
        "repeat",
        "calls",
        "events",
        "seconds",
        "calls_per_second",
        "events_per_second",
        "cpu_percent_one_core",
        "peak_process_rss_bytes",
        "p50_ms",
        "p95_ms",
        "p99_ms",
        "precision",
        "recall",
        "f1",
        "review_rate",
        "false_positives",
        "false_negatives",
        "observed_structured_false_passes",
    ]
    with (output / "latest.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        for row in report["runs"]:
            writer.writerow({**row, **row["quality"], **{k + "_ms": v for k, v in row["latency_ms"].items()}})
    lines = [
        "# Measured synthetic workload",
        "",
        f"Seed {report['seed']}. {report['environment']['os']}. "
        f"Python {report['environment']['python']}. Wall time includes workload generation. "
        "Per-call latency excludes generation.",
        "",
        "| Workload | Method | Run | Calls | Events | Calls/s | Events/s | p95 ms |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in report["runs"]:
        lines.append(
            f"| {r['workload']} | {r['mode']} | {r['repeat']} | {r['calls']} | {r['events']} | "
            f"{r['calls_per_second']:.1f} | {r['events_per_second']:.1f} | {r['latency_ms']['p95']:.2f} |"
        )
    lines += [
        "",
        "The JSON report includes classification, calibration, memory, run variability and the "
        "latency boundaries for each path. Zero observed false passes applies only to the sampled traces.",
    ]
    if report.get("projection"):
        lines += [
            "",
            f"One million calls project to {report['projection']['seconds']:.1f} seconds at the "
            "measured durable batch rate. This extrapolation excludes network and growth effects.",
        ]
    (output / "latest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_benchmarks(
    output_dir,
    calls=60,
    seed=17,
    repeats=3,
    workers=2,
    suite=False,
    *,
    clients=12,
    arrival_rate=None,
    scale_calls=100000,
):
    if (
        min(calls, repeats, workers, clients, scale_calls) <= 0
        or arrival_rate is not None
        and arrival_rate <= 0
    ):
        raise ValueError("benchmark counts and rates must be positive")
    policy = load_policy()
    semantic = evaluate_semantic()
    report = {
        "environment": environment(policy, workers),
        "seed": seed,
        "runs": [],
        "semantic": semantic,
        "configuration": {
            "repeats": repeats,
            "sample_calls": calls,
            "max_clients": clients,
            "arrival_rate_per_second": arrival_rate,
            "queue_per_worker": 4,
            "arrival_model": "bounded batches offered immediately"
            if not arrival_rate
            else "exponential gaps",
        },
        "variability": [],
        "projection": None,
    }
    with tempfile.TemporaryDirectory(prefix="voxguard-bench-") as directory:

        def run_stream(workload, scenarios, mode, trial, p=policy, n=clients, w=workers):
            db = Path(directory) / f"{workload}-{mode}-{trial}-{w}.sqlite"
            return asyncio.run(_stream(scenarios, p, mode, seed, workload, trial, w, n, db, arrival_rate))

        for trial in range(1, repeats + 1):
            for mode in _MODES:
                trace = generate_calls(calls, seed)
                row = (
                    run_stream("sample", trace, mode, trial)
                    if mode in {"hybrid", "streaming"}
                    else _serial(trace, policy, mode, seed, "sample", trial)
                )
                report["runs"].append(row)
        if suite:
            for w in sorted({1, workers, 4}):
                report["runs"].append(
                    run_stream("burst", generate_calls(calls, seed), "hybrid", 1, n=64, w=w)
                )
            report["runs"].append(
                run_stream("long", generate_calls(12, seed, events_per_call=256), "hybrid", 1)
            )
            report["runs"].append(
                run_stream(
                    "policies-x4", generate_calls(calls, seed), "hybrid", 1, p=_scaled_policy(policy, 4)
                )
            )
            report["runs"].append(run_stream("duplicates-malformed", _noisy(calls, seed), "hybrid", 1))
            scale = measure_scale(seed, scale_calls)
            report["runs"].append(scale)
            output = Path(output_dir)
            output.mkdir(parents=True, exist_ok=True)
            (output / "scale-measurement.json").write_text(
                json.dumps({"environment": report["environment"], "seed": seed, "run": scale}, indent=2),
                encoding="utf-8",
            )
            durable = measure_durable(Path(directory) / "scale.sqlite", policy, seed, scale_calls)
            report["runs"].append(durable)
            report["projection"] = {
                "calls": 1000000,
                "seconds": 1000000 / durable["calls_per_second"],
                "basis": "64-call durable batch workload; extrapolation only",
            }
    for mode in _MODES:
        values = [
            r["calls_per_second"] for r in report["runs"] if r["workload"] == "sample" and r["mode"] == mode
        ]
        report["variability"].append(
            dict(
                mode=mode,
                median_calls_per_second=statistics.median(values),
                min=min(values),
                max=max(values),
                sample_stdev=statistics.stdev(values) if len(values) > 1 else None,
            )
        )
    _write(report, output_dir)
    return report
