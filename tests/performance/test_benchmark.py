import csv
import json

from voxguard.evaluation.benchmark import measure_durable, run_benchmarks
from voxguard.policies.rules import load_policy


def test_metrics_export_and_real_acknowledgements(tmp_path):
    report = run_benchmarks(tmp_path, calls=4, repeats=1, workers=2, seed=57)
    rows = report["runs"]
    assert [r["mode"] for r in rows] == ["keyword", "sequential", "streaming", "hybrid"]
    assert len({r["events"] for r in rows}) == 1
    for row in rows:
        assert row["seconds"] > 0 and row["calls"] == 4
        assert row["events_per_second"] == row["events"] / row["seconds"]
        assert 0 <= row["latency_ms"]["p50"] <= row["latency_ms"]["p99"]
        if row["queue"]:
            assert row["queue"]["completed"] == row["persistence"]["total_calls"] == 4
    assert json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))["runs"] == rows
    with (tmp_path / "latest.csv").open(encoding="utf-8") as stream:
        assert len(list(csv.DictReader(stream))) == len(rows)


def test_durable_scale_counts_final_partial_batch(tmp_path):
    row = measure_durable(tmp_path / "records.sqlite", load_policy(), seed=31, calls=13, batch_size=4)
    assert row["persistence"]["committed_batches"] == 4
    assert row["persistence"]["total_calls"] == row["calls"] == 13
    assert row["quality"]["matrix"] and row["observed_structured_false_passes"] == 0


def test_poisson_arrival_rate_and_invalid_counts(tmp_path):
    import pytest

    report = run_benchmarks(tmp_path, calls=3, repeats=1, workers=1, seed=19, arrival_rate=500.0)
    assert report["configuration"]["arrival_model"] == "exponential gaps"
    assert len(report["runs"]) == 4
    with pytest.raises(ValueError):
        run_benchmarks(tmp_path, calls=0)
