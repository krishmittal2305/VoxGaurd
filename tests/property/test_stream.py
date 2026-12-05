from datetime import datetime, timedelta, timezone

from hypothesis import given, settings, strategies as st

from voxguard.persistence.store import Store
from voxguard.policies.rules import load_policy


@settings(max_examples=25, deadline=None)
@given(st.permutations(range(6)), st.lists(st.integers(0,5), max_size=8), st.integers(1,5))
def test_permitted_interleaving_batching_and_duplicates(order, repeats, size):
    base = datetime(2026,1,1,tzinfo=timezone.utc)
    events = [
        dict(tenant_id=tenant,call_id="same",event_id=f"event-{seq}",seq=seq,type=kind,
             timestamp=(base+timedelta(seconds=seq)).isoformat(),
             **({"text":"hello"} if kind == "USER_UTTERANCE" else {}))
        for tenant, middle in (("a","USER_UTTERANCE"),("b","SENSITIVE_DATA_DISCLOSED"))
        for seq,kind in enumerate(("CALL_STARTED",middle,"CALL_ENDED"),1)
    ]
    db = Store(":memory:",load_policy())
    try:
        stream = [events[i] for i in [*order,*repeats]]
        for offset in range(0,len(stream),size):
            db.ingest(stream[offset:offset+size],trusted=True)
        assert db.replay("a","same")["decision"] == "PASS"
        assert db.replay("b","same")["decision"] == "FAIL"
        assert db.ingest(events,trusted=True) == [db.replay("a","same"),db.replay("b","same")]
        assert db.metrics()["persisted_events"] == 6
        assert len(db.violations()) == 1
    finally:
        db.close()
