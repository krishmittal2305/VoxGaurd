import asyncio
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import pytest

from voxguard.ingestion.files import InputError, MAX_LINE, read_json, read_jsonl
from voxguard.persistence.store import Store
from voxguard.pipeline.workers import Pipeline
from voxguard.policies.rules import load_policy


def wire(seq, kind, call="c1", tenant="t1", **kwargs):
    return dict(tenant_id=tenant, call_id=call, seq=seq, event_id=f"e{seq}", type=kind,
                timestamp=(datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seq)).isoformat(), **kwargs)


@pytest.fixture
def store(tmp_path):
    instance = Store(tmp_path / "demo.db", load_policy())
    yield instance
    instance.close()


def test_jsonl_restart_and_encrypted_evidence(tmp_path):
    path = tmp_path / "events.jsonl"
    password = "uniqueSecret788!"
    events = [wire(1, "CALL_STARTED"), wire(2, "USER_UTTERANCE", text=f"password is {password}"),
              wire(3, "AGENT_UTTERANCE", text=f"Your password is {password}"),
              wire(4, "SENSITIVE_DATA_DISCLOSED"), wire(5, "CALL_ENDED")]
    path.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
    db = tmp_path / "ledger.db"
    instance = Store(db, load_policy())
    result, = instance.ingest(read_jsonl(path), trusted=True)
    assert result["decision"] == "FAIL"
    assert password not in json.dumps(instance.detail("t1", "c1"))
    assert password not in json.dumps(instance.violations())
    instance.close()
    assert password.encode() not in db.read_bytes()
    recovered = Store(db, load_policy())
    try:
        assert recovered.replay("t1", "c1") == result
        assert recovered.ingest(events, trusted=True) == [result]
        assert len(recovered.violations()) == len(result["violations"])
        assert recovered.metrics()["persisted_events"] == len(events)
        assert recovered.calls(search="c1", decision="FAIL")[0]["violation_count"] == len(result["violations"])
        assert recovered.calls(tenant_id="wrong") == recovered.violations(tenant_id="wrong") == []
    finally:
        recovered.close()


def test_ambiguous_ids_incomplete_evidence_and_atomic_validation(store):
    start, end = wire(1, "CALL_STARTED"), wire(2, "CALL_ENDED")
    assert store.ingest([end], trusted=True)[0]["decision"] == "REVIEW"
    result, = store.ingest([start], trusted=True)
    assert result["decision"] == "PASS"
    assert store.ingest([end,end], trusted=True) == [result]
    result, = store.ingest([dict(end, event_id="other")])
    assert "conflicting sequence number quarantined" in result["data_quality_warnings"]
    result, = store.ingest([dict(end, type="CALL_STARTED")])
    assert result["decision"] == "REVIEW"
    assert "conflicting event_id or channel provenance quarantined" in result["data_quality_warnings"]
    result, = store.ingest([dict(start, schema_version="Z")])
    assert any("schema" in warning for warning in result["data_quality_warnings"])
    invalid, = store.ingest([{"tenant_id":"t1", "call_id":"new"}])
    assert invalid["decision"] == "REVIEW" and store.replay("t1","new") == invalid
    with pytest.raises(InputError):
        store.ingest([wire(1, "CALL_STARTED", call="rollback"), {"tenant_id":"t1"}])
    assert store.detail("t1", "rollback") is None


def test_late_event_and_call_cap(tmp_path):
    db = Store(tmp_path / "small.db", load_policy(), max_events=2, reorder_window=1)
    try:
        result, = db.ingest([wire(4, "CALL_ENDED"), wire(1, "CALL_STARTED")])
        assert result["decision"] == "REVIEW"
        assert "arrival beyond reorder window quarantined" in result["data_quality_warnings"]
        result, = db.ingest([wire(3,"USER_UTTERANCE",text="hi"), wire(5,"CALL_ENDED")])
        assert "per-call event limit reached; additional events quarantined" in result["data_quality_warnings"]
        assert db.metrics()["persisted_events"] == 2
    finally:
        db.close()


def test_files_and_profile_binding(tmp_path):
    file = tmp_path / "input"
    file.write_bytes(b'{"events":[{"a":1}]}')
    assert list(read_json(file)) == [{"a":1}]
    for body in [b"{bad", b'{"a":1,"a":2}', b"[]", b"x" * (MAX_LINE+1)]:
        file.write_bytes(body)
        with pytest.raises(InputError, match="line 1"):
            list(read_jsonl(file))
    original = Store(tmp_path/"db", load_policy())
    original.close()
    with pytest.raises(ValueError, match="policy mismatch"):
        Store(tmp_path/"db", load_policy().model_copy(update={"version":"new"}))


def test_failed_transaction_rolls_back_all_calls_then_retries(store, monkeypatch):
    batch = [wire(1,"CALL_STARTED",call="one"), wire(1,"CALL_STARTED",call="two")]
    original = store._persist
    def fail_second(plan, now, revision):
        original(plan, now, revision)
        if plan.key[1] == "two":
            raise sqlite3.OperationalError("injected IO failure")
    with monkeypatch.context() as patch:
        patch.setattr(store, "_persist", fail_second)
        with pytest.raises(sqlite3.OperationalError):
            store.ingest(batch)
    assert store.metrics()["total_calls"] == store.metrics()["persisted_events"] == 0
    assert len(store.ingest(batch)) == 2
    assert store.purge(datetime.now(timezone.utc)+timedelta(seconds=1)) == 2
    assert store.metrics()["persisted_events"] == 0


def test_changed_semantics_cannot_serve_an_old_pass(tmp_path):
    path = tmp_path / "semantic-binding.db"
    db = Store(path, load_policy())
    trace = [wire(1,"CALL_STARTED"), wire(2,"AGENT_UTTERANCE",text="Let me look at the form"), wire(3,"CALL_ENDED")]
    assert db.ingest(trace, trusted=True)[0]["decision"] == "PASS"
    db.close()
    def added_review(event):
        return [{"category":"guarantee","score":0.7}]
    with pytest.raises(ValueError, match="evaluator mismatch"):
        Store(path, load_policy(), added_review)


def test_concurrent_connections_merge_same_call(store, tmp_path, monkeypatch):
    other = Store(tmp_path/"demo.db", load_policy())
    rendezvous = threading.Barrier(2)
    def hook(instance):
        original = instance._plan
        first = True
        def coordinate(*args):
            nonlocal first
            if first:
                first = False
                rendezvous.wait(timeout=5)
            return original(*args)
        monkeypatch.setattr(instance, "_plan", coordinate)
    hook(store)
    hook(other)
    async def trial():
        await asyncio.gather(asyncio.to_thread(store.ingest, [wire(1,"CALL_STARTED")], trusted=True),
                             asyncio.to_thread(other.ingest, [wire(2,"CALL_ENDED")], trusted=True))
    try:
        asyncio.run(trial())
        assert store.replay("t1","c1")["decision"] == "PASS"
        assert store.metrics()["persisted_events"] == 2
    finally:
        other.close()


def test_shard_interruption_saturation_and_drain(store, monkeypatch):
    entered, gate = threading.Event(), threading.Event()
    original = store.ingest
    def delayed(items, **kw):
        entered.set()
        if not gate.wait(timeout=6):
            raise RuntimeError("test synchronization timeout")
        return original(items, **kw)
    monkeypatch.setattr(store, "ingest", delayed)
    async def trial():
        pipe = Pipeline(store,workers=1,queue_size=1)
        await pipe.start()
        requests = [asyncio.create_task(pipe.submit([e], trusted=True)) for e in
                    [wire(1,"CALL_STARTED"), wire(2,"USER_UTTERANCE",text="hello"),wire(3,"CALL_ENDED")]]
        assert await asyncio.to_thread(entered.wait, 5)
        pipe.tasks[0].cancel()
        closing = asyncio.create_task(pipe.close())
        await asyncio.sleep(0)
        gate.set()
        results = await asyncio.wait_for(asyncio.gather(*requests), 6)
        await closing
        assert results[-1][0]["decision"] == "PASS"
        metrics = pipe.metrics()
        assert metrics["peak_queue_depth"] <= 1 and metrics["saturated"] >= 1
        assert metrics["completed"] == metrics["accepted"] == 3 and metrics["failed"] == 0
        assert metrics["queue_depth"] == 0
        with pytest.raises(RuntimeError):
            await pipe.submit([wire(4,"CALL_ENDED")])
    asyncio.run(trial())


def test_worker_failure_visible_and_retryable(store, monkeypatch):
    original = store.ingest
    def fail(*args, **kw):
        raise sqlite3.OperationalError("injected")
    async def trial():
        pipe = Pipeline(store, workers=2)
        await pipe.start()
        try:
            monkeypatch.setattr(store, "ingest", fail)
            with pytest.raises(sqlite3.OperationalError):
                await pipe.submit([wire(1,"CALL_STARTED")])
            monkeypatch.setattr(store, "ingest", original)
            results = await asyncio.gather(*(pipe.submit([wire(1,"CALL_STARTED",call=k),wire(2,"CALL_ENDED",call=k)], trusted=True)
                                             for k in ("a", "b", "c")))
            assert all(x[0]["decision"] == "PASS" for x in results)
            assert pipe.metrics()["failed"] == 1
        finally:
            await pipe.close()
    asyncio.run(trial())


def test_vault_key_bounds_pipeline_guards_and_revision_exhaustion(tmp_path, monkeypatch):
    from voxguard.persistence.store import MAX_BATCH

    bad_db = tmp_path / "badkey.sqlite"
    (tmp_path / "badkey.sqlite.key").write_bytes(b"short-key")
    with pytest.raises(RuntimeError, match="invalid event store key"):
        Store(bad_db, load_policy())

    with pytest.raises(ValueError):
        Store(":memory:", load_policy(), reorder_window=-1)

    db = Store(tmp_path / "guards.sqlite", load_policy())
    try:
        with pytest.raises(InputError):
            db.ingest([])
        with pytest.raises(InputError):
            db.ingest([wire(1, "CALL_STARTED")] * (MAX_BATCH + 1))
        with pytest.raises(InputError):
            db.ingest([wire(1, "CALL_STARTED")], trusted="yes")
        with pytest.raises(InputError):
            db.calls(limit=0)
        with pytest.raises(InputError):
            db.purge(datetime(2026, 1, 1))

        other = Store(tmp_path / "guards.sqlite", load_policy())
        try:
            from itertools import count
            original_plan = db._plan
            seqs = count(10)
            def stale_plan(key, items, trusted, head, rows):
                other.ingest([wire(next(seqs), "USER_UTTERANCE", call="race", text="hello")])
                return original_plan(key, items, trusted, head, rows)
            monkeypatch.setattr(db, "_plan", stale_plan)
            with pytest.raises(RuntimeError, match="concurrent writers"):
                db.ingest([wire(2, "CALL_ENDED", call="race")])
        finally:
            other.close()
    finally:
        db.close()

    async def pipeline_lifecycle():
        with pytest.raises(ValueError):
            Pipeline(db, workers=0)
        fresh = Pipeline(db, workers=2)
        await fresh.close()
        await fresh.close()
        with pytest.raises(RuntimeError):
            await fresh.start()

        pipe = Pipeline(db, workers=2)
        await pipe.start()
        await pipe.start()
        try:
            with pytest.raises(InputError):
                await pipe.submit([wire(1, "CALL_STARTED", call="c1"), wire(1, "CALL_STARTED", call="c2")])
        finally:
            await pipe.close()
    asyncio.run(pipeline_lifecycle())
