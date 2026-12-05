import json
from fastapi.testclient import TestClient
import pytest

from voxguard.api.app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path/"test.sqlite", benchmark_dir=tmp_path, runtime_token="fixture-runtime")
    with TestClient(app, base_url="http://127.0.0.1") as api:
        yield api


def trace(call="x"):
    kinds = ["CALL_STARTED","IDENTITY_VERIFIED","SENSITIVE_DATA_DISCLOSED","CALL_ENDED"]
    return [{"call_id":call,"tenant_id":"sandbox","event_id":str(i),"seq":i,
             "type":k,"timestamp":f"2025-01-01T00:00:0{i}Z",
             "metadata":{"result":"verified"} if i==2 else {}} for i,k in enumerate(kinds,1)]


def test_runtime_provenance_and_replay(client):
    assert client.get("/health").status_code == client.get("/ready").status_code == 200
    for e in trace():
        r = client.post("/api/v1/events",json=e)
        assert r.status_code==200, r.text
    assert r.json()["results"][0]["decision"] != "PASS"
    token = {"Authorization":"Bearer fixture-runtime"}
    batch = {"events":trace("verified")}
    first=client.post("/api/v1/audit",json=batch,headers=token)
    assert first.status_code==200, first.text
    assert first.json()["results"][0]["decision"]=="PASS"
    assert client.post("/api/v1/audit",json=batch,headers=token).json()==first.json()
    assert client.get("/api/v1/metrics").json()["total_calls"]==2
    assert client.get("/api/v1/calls?decision=PASS").json()["items"][0]["call_id"]=="verified"
    assert len(client.get("/api/v1/calls/verified?tenant_id=sandbox").json()["timeline"])==4
    assert client.get("/api/v1/calls/verified?tenant_id=other").status_code==404


def test_dashboard_uses_backend(client):
    assert 'id="workspace"' in client.get("/").text
    assert client.get("/assets/console.js").status_code==200
    assert client.get("/api/v1/policies").json()["rules"]
    assert client.get("/api/v1/benchmarks").json()["reports"]=={}
    categories=client.get("/api/v1/scenarios").json()["categories"]
    assert "disclosure" in categories
    rows=client.post("/api/v1/scenarios",json={"categories":["disclosure"],"seed":104,"count":3})
    assert rows.status_code==200, rows.text
    assert [r["decision"] for r in rows.json()["results"]]==["FAIL"]*3
    assert client.get("/api/v1/metrics").json()["decisions"]["FAIL"]==3
    assert len(client.get("/api/v1/violations?limit=2").json()["items"])==2


def test_limits_and_sanitized_errors(client):
    assert client.get("/health",headers={"host":"other.invalid"}).status_code==400
    ambiguous=client.post("/api/v1/events",content='{"seq":1,"seq":2}',headers={"Content-Type":"application/json"})
    assert ambiguous.status_code==422
    assert client.post("/api/v1/events",json=trace()[0],headers={"Authorization":"Bearer wrong"}).status_code==401
    assert client.post("/api/v1/events",json=trace()[0],headers={"Origin":"http://elsewhere.invalid"}).status_code==403
    assert client.post("/api/v1/audit",json={"events":trace()*129}).status_code==422
    assert client.post("/api/v1/events",content="{}",headers={"Content-Type":"text/plain"}).status_code==415
    assert client.post("/api/v1/events",content=" "*1_048_577,headers={"Content-Type":"application/json"}).status_code==413
    assert client.get("/api/v1/calls?limit=101").status_code==422
    bad=client.post("/api/v1/audit",json={"events":[{"text":"private sample"}]})
    assert bad.status_code==422 and "private sample" not in bad.text


def test_cli_arbitrary_file_and_replay(tmp_path,capsys):
    from voxguard.cli import main
    from pathlib import Path
    path=tmp_path/"unseen-input.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in trace("arbitrary-test")), encoding="utf-8")
    database=str(tmp_path/"r.sqlite")
    dest=tmp_path/"export.jsonl"
    assert main(["audit",str(path),"--db",database,"--trusted-runtime","--output",str(dest)])==0
    assert json.loads(dest.read_text())["decision"]=="PASS"
    assert main(["replay","sandbox","arbitrary-test","--db",database])==0
    assert json.loads(capsys.readouterr().out)["decision"]=="PASS"
    assert Path(database).is_file()


def test_cli_preserves_inputs_on_output_collision(tmp_path):
    from voxguard.cli import main
    records = tmp_path/"existing.json"
    original = json.dumps(trace("preserved"))
    records.write_text(original)
    db = str(tmp_path/"safe.sqlite")
    assert main(["audit",str(records),"--db",db,"--output",str(records)]) == 2
    assert records.read_text() == original
    assert main(["audit",str(records),"--db",db,"--output",db]) == 2


def test_cli_subcommands_and_error_paths(tmp_path, capsys):
    from voxguard.cli import main

    assert main(["validate-policy"]) == 0
    assert json.loads(capsys.readouterr().out)["version"] == "finance-v1"

    generated = tmp_path / "gen.jsonl"
    assert main(["generate", "--count", "3", "--seed", "77", "--output", str(generated)]) == 0
    assert len(generated.read_text(encoding="utf-8").splitlines()) >= 3

    db = str(tmp_path / "cli.sqlite")
    assert main(["audit", str(generated), "--trusted-runtime", "--db", db, "--output", "-"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.err)["exported_calls"] == 3
    assert len(out.out.strip().splitlines()) == 3

    exported = tmp_path / "tenant0.jsonl"
    assert main(["export", "--tenant", "tenant-0", "--db", db, "--output", str(exported)]) == 0
    rows = [json.loads(line) for line in exported.read_text(encoding="utf-8").splitlines()]
    assert rows and all(row["tenant_id"] == "tenant-0" for row in rows)

    assert main(["purge", "--older-than-days", "1", "--db", db]) == 0
    assert json.loads(capsys.readouterr().out) == {"removed_calls": 0}

    with pytest.raises(SystemExit) as missing:
        main(["replay", "tenant-0", "unknown-call", "--db", db])
    assert missing.value.code == 3
    capsys.readouterr()

    assert main(["audit", str(tmp_path / "missing.jsonl"), "--db", db]) == 2
    capsys.readouterr()


def test_api_benchmarks_report_and_invalid_scenario(tmp_path):
    (tmp_path / "latest.json").write_text(json.dumps({"seed": 17, "runs": []}), encoding="utf-8")
    app = create_app(tmp_path / "b.sqlite", benchmark_dir=tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as api:
        assert api.get("/api/v1/benchmarks").json()["reports"]["latest"]["seed"] == 17
        assert api.post("/api/v1/scenarios", json={"categories": ["nonexistent"]}).status_code == 422


def test_api_admission_backpressure_and_cli_batch_bounds(tmp_path):
    from voxguard.cli import main

    app = create_app(tmp_path / "bp.sqlite", benchmark_dir=tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as api:
        acquired = [app.state.admission._value]
        app.state.admission._value = 0
        try:
            busy = api.post("/api/v1/events", json=trace()[0])
            assert busy.status_code == 429
        finally:
            app.state.admission._value = acquired[0]
        bad_group = api.post("/api/v1/audit", json={"events": trace() * 513})
        assert bad_group.status_code == 422

    large = tmp_path / "large.jsonl"
    events = [e for i in range(65) for e in trace(f"batch-{i}")]
    large.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    db = str(tmp_path / "batch.sqlite")
    out = tmp_path / "batch-out.jsonl"
    assert main(["audit", str(large), "--db", db, "--trusted-runtime", "--output", str(out)]) == 0
    assert len(out.read_text(encoding="utf-8").splitlines()) == 65
    with pytest.raises(SystemExit) as bad_purge:
        main(["purge", "--older-than-days", "0", "--db", db])
    assert bad_purge.value.code == 2


def test_store_helpers_cli_benchmark_and_exact_batch_boundary(tmp_path):
    from voxguard.cli import main
    from voxguard.domain.events import Event
    from voxguard.persistence.store import demo_database, record_key
    from voxguard.policies.rules import load_policy

    ev = Event.model_validate(trace("exact-256")[0])
    assert record_key(ev) == ("sandbox", "exact-256")
    assert demo_database(tmp_path, load_policy()).parent == tmp_path

    exact = tmp_path / "exact256.jsonl"
    events = [e for i in range(64) for e in trace(f"exact-{i}")]
    assert len(events) == 256
    exact.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    out = tmp_path / "exact-out.jsonl"
    assert main(["audit", str(exact), "--db", str(tmp_path / "e.sqlite"), "--trusted-runtime", "--output", str(out)]) == 0
    assert len(out.read_text(encoding="utf-8").splitlines()) == 64

    with pytest.raises(SystemExit) as bad_gen:
        main(["generate", "--count", "0", "--output", str(tmp_path / "bad.jsonl")])
    assert bad_gen.value.code == 2

    bench_dir = tmp_path / "bench"
    assert main(["benchmark", "--calls", "2", "--repeats", "1", "--workers", "1", "--output", str(bench_dir)]) == 0
    assert (bench_dir / "latest.json").is_file()
