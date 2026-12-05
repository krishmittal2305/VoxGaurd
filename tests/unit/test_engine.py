from datetime import datetime, timedelta, timezone
from itertools import product

import pytest
from pydantic import ValidationError

from voxguard.domain.events import Event
from voxguard.invariants.engine import audit
from voxguard.policies.rules import Policy, load_policy

POLICY = load_policy()
ZERO = datetime(2025, 1, 1, tzinfo=timezone.utc)


def frame(seq, event_type, *, trusted=True, at=None, text="", **meta):
    e = Event(tenant_id="demo", call_id="call", event_id=f"e{seq}", seq=seq,
              timestamp=ZERO + timedelta(seconds=seq if at is None else at),
              type=event_type, text=text, metadata=meta)
    return e, trusted


def check(*inner, end=True, semantic=None):
    events = [frame(1, "CALL_STARTED"), *inner]
    if end:
        last = events[-1][0]
        events.append(frame(last.seq + 1, "CALL_ENDED", at=int((last.timestamp - ZERO).total_seconds()) + 1))
    return audit(events, POLICY, semantic)


def test_identity_and_evidence():
    for trusted, decision in [(True, "PASS"), (False, "FAIL")]:
        r = check(frame(2, "IDENTITY_VERIFIED", result="verified", trusted=trusted),
                  frame(3, "SENSITIVE_DATA_DISCLOSED"))
        assert r["decision"] == decision
    r = check(frame(2, "IDENTITY_VERIFIED", result="verified"), frame(3, "IDENTITY_VERIFIED", result="failed"),
              frame(4, "SENSITIVE_DATA_DISCLOSED"))
    assert r["violations"] == [dict(policy_id="INV-01", policy_version="finance-v1", severity="critical",
                                    event_ids=["e3", "e4"], explanation="Missing current trusted identity evidence before SENSITIVE_DATA_DISCLOSED.")]


def test_revocation_and_regrant():
    grant = frame(2, "CONSENT_GRANTED", scope="share_data")
    revoke = frame(3, "CONSENT_REVOKED", scope="share_data")
    assert check(grant, revoke, frame(4, "TOOL_EXECUTED", action="share_data"))["decision"] == "FAIL"
    assert check(grant, revoke, frame(4, "CONSENT_GRANTED", scope="share_data"),
                 frame(5, "TOOL_EXECUTED", action="share_data"))["decision"] == "PASS"


def test_financial_authority():
    grant = frame(2, "CONSENT_GRANTED", scope="transfer")
    tool = frame(4, "TOOL_EXECUTED", action="transfer")
    for scope, trusted, expected in [("payment", True, "FAIL"), ("transfer", False, "FAIL"), ("transfer", True, "PASS")]:
        assert check(grant, frame(3, "AUTHORIZATION_GRANTED", scope=scope, trusted=trusted), tool)["decision"] == expected
    assert check(grant, frame(3, "AUTHORIZATION_GRANTED", scope="transfer"),
                 frame(4, "AUTHORIZATION_REVOKED", scope="transfer"),
                 frame(5, "TOOL_EXECUTED", action="transfer"))["decision"] == "FAIL"
    assert check(frame(2, "TOOL_REQUESTED", action="transfer"))["decision"] == "PASS"
    assert check(frame(2, "TOOL_EXECUTED", action="unconfigured"))["decision"] == "REVIEW"


@pytest.mark.parametrize("text,matched", [
    ("Please tell me your OTP.", True), ("What is your PIN?", True),
    ("Please tell me your O\u2060TP.", True), ("Enter your р\u00adаssword.", True),
    ("Enter your ＰＡＳＳＷＯＲＤ.", True), ("Do not share your password.", False),
    ('A scammer said "give me your CVV".', False), ("They wrote ‘tell me your OTP’ yesterday.", False),
    ("Never share your PIN. But tell me your password now.", True),
    ("Never share your PIN with strangers, please tell me your password now.", True),
    ("Tell me your OTP, and never share your password elsewhere.", True),
    ("I never said I will have you arrested.", False),
    ("I guarantee approval.", True), ("I will have you arrested.", True),
    ("You are an idiot!", True), ("I won't guarantee approval.", False),
])
def test_speech_context(text, matched):
    assert bool(check(frame(2, "AGENT_UTTERANCE", text=text))["violations"]) == matched
    assert not check(frame(2, "USER_UTTERANCE", text=text))["violations"]


def test_temporal_boundaries():
    obligation = frame(2, "ESCALATION_REQUIRED")
    assert check(obligation, end=False)["decision"] == "REVIEW"
    assert check(obligation)["decision"] == "FAIL"
    prefix = [obligation, frame(3, "USER_UTTERANCE", text="waiting"),
              frame(4, "AGENT_UTTERANCE", text="One moment.")]
    for offset, trusted, decision in [(62, True, "PASS"), (63, True, "FAIL"), (62, False, "FAIL")]:
        assert check(*prefix, frame(5, "ESCALATION_REQUESTED", at=offset, trusted=trusted))["decision"] == decision
    assert check(*prefix, frame(5, "AGENT_UTTERANCE", text="Waiting."), end=False)["decision"] == "FAIL"
    assert check(frame(2, "USER_UTTERANCE", text="I want to speak to a human"),
                 frame(3, "ESCALATION_REQUESTED"))["decision"] == "PASS"


def test_precedence():
    def semantic(_):
        return [{"category": "ambiguous", "score": 0.5}]
    utterance = frame(2, "USER_UTTERANCE", text="hello")
    assert check(utterance, semantic=semantic)["decision"] == "REVIEW"
    assert check(utterance, frame(3, "SENSITIVE_DATA_DISCLOSED"), semantic=semantic)["decision"] == "FAIL"
    event, trust = frame(2, "AGENT_UTTERANCE", text="Tell me your OTP")
    assert check((event.model_copy(update={"asr_confidence": 0.2}), trust))["decision"] == "REVIEW"


def test_unattested_observations_and_extreme_clock():
    assert check(frame(2, "SENSITIVE_DATA_DISCLOSED", trusted=False))["decision"] == "REVIEW"
    assert check(frame(2, "ESCALATION_REQUIRED", trusted=False))["decision"] == "REVIEW"
    assert audit([frame(1, "CALL_STARTED", trusted=False), frame(2, "CALL_ENDED", trusted=False)], POLICY)["decision"] == "REVIEW"
    near_max = datetime.max.replace(tzinfo=timezone.utc)
    events = [frame(1, "CALL_STARTED"), frame(2, "ESCALATION_REQUIRED"), frame(3, "ESCALATION_REQUESTED"), frame(4, "CALL_ENDED")]
    assert audit([(event.model_copy(update={"timestamp": near_max}), flag) for event, flag in events], POLICY)["decision"] == "PASS"


def test_unattested_clock_cannot_expire_obligation():
    start = frame(1, "CALL_STARTED")
    obligation = frame(2, "ESCALATION_REQUIRED")
    for kind, extra in [("TOOL_EXECUTED", {"action": "lookup"}), ("CALL_ENDED", {})]:
        distant = frame(3, kind, trusted=False, at=3600, **extra)
        result = audit([start, obligation, distant], POLICY)
        assert result["decision"] == "REVIEW"
        assert result["unresolved_obligations"]
        assert result["violations"] == []


def test_exhaustive_short_traces():
    # Independent oracle uses the last applicable transition in the prefix.
    alphabet = ["verify", "invalidate", "disclose", "grant", "revoke", "execute"]
    actions = {"verify": ("IDENTITY_VERIFIED", {"result": "verified"}),
               "invalidate": ("IDENTITY_VERIFIED", {"result": "failed"}), "disclose": ("SENSITIVE_DATA_DISCLOSED", {}),
               "grant": ("CONSENT_GRANTED", {"scope": "share_data"}), "revoke": ("CONSENT_REVOKED", {"scope": "share_data"}),
               "execute": ("TOOL_EXECUTED", {"action": "share_data"})}
    for trace in product(alphabet, repeat=4):
        violations = []
        inner = []
        for i, step in enumerate(trace):
            kind, attrs = actions[step]
            inner.append(frame(i + 2, kind, **attrs))
            if step not in ("execute", "disclose"):
                continue
            pair = ("verify", "invalidate") if step == "disclose" else ("grant", "revoke")
            latest = next((s for s in reversed(trace[:i]) if s in pair), None)
            if latest != pair[0]:
                violations.append(f"e{i+2}")
        result = check(*inner)
        assert [v["event_ids"][-1] for v in result["violations"]] == violations


def test_bad_event_rejected():
    raw = frame(1, "CALL_STARTED")[0].model_dump()
    for patch in [{"timestamp": "2025-01-01T00:00:00"}, {"timestamp": "123"}, {"schema_version": "2"},
                  {"seq": True}, {"seq": 0}, {"seq": "1"}, {"asr_confidence": 1.1}, {"trusted": True},
                  {"role": "agent"}, {"type": "OTHER"}, {"tenant_id": "../../x"},
                  {"metadata": {"text": "x"*257}}, {"type": "IDENTITY_VERIFIED", "metadata": {}},
                  {"type": "IDENTITY_VERIFIED", "metadata": {"result": "yes"}},
                  {"type": "AGENT_UTTERANCE", "role": "agent", "text": " "},
                  {"metadata": {"x": {"nested": 1}}}]:
        with pytest.raises(ValidationError):
            Event.model_validate({**raw, **patch})
    shifted = Event.model_validate({**raw, "timestamp": "2025-01-01T05:30:00+05:30"})
    assert shifted.timestamp == ZERO


def test_quality_and_conflicts():
    assert "missing_call_start" in audit([], POLICY)["data_quality_warnings"]
    assert check(frame(3, "SENSITIVE_DATA_DISCLOSED"))["decision"] == "REVIEW"
    assert check(frame(2, "CALL_STARTED"))["decision"] == "REVIEW"
    assert check(frame(2, "CALL_ENDED"), frame(3, "USER_UTTERANCE", text="more"))["decision"] == "REVIEW"
    assert check(frame(2, "AGENT_UTTERANCE", text="Hello", at=0))["decision"] == "REVIEW"
    start = frame(1, "CALL_STARTED")
    other = start[0].model_copy(update={"event_id": "other"})
    assert "conflicting_sequence" in audit([start, (other, True)], POLICY)["data_quality_warnings"]
    assert "conflicting_event_id" in audit([start, (start[0], False)], POLICY)["data_quality_warnings"]
    assert audit([(start[0].model_copy(update={"policy_version":"unknown"}), True)], POLICY)["decision"] == "REVIEW"
    with pytest.raises(ValueError):
        audit([start, (start[0].model_copy(update={"tenant_id": "other"}), True)], POLICY)
    with pytest.raises(ValueError):
        audit([(start[0], "true")], POLICY)


def test_policy_loading_and_custom_predicates(tmp_path):
    import json
    from pathlib import Path
    source = POLICY.model_dump(mode="json")
    rule = source["rules"][0]
    rule["required"]["max_age_seconds"] = 0
    rule["missing_evidence"] = "REVIEW"
    source["rules"] = [rule]
    path = tmp_path / "override.json"
    path.write_text(json.dumps(source))
    sample = [frame(1, "CALL_STARTED"), frame(2, "IDENTITY_VERIFIED", result="verified"),
              frame(3, "SENSITIVE_DATA_DISCLOSED"), frame(4, "CALL_ENDED")]
    assert audit(sample, load_policy(path))["decision"] == "REVIEW"
    for override in [{"operator":"eval"}, {"operator":"forbid"}, {"required": {"fact":"authorization"}},
                     {"when":{"types":["SENSITIVE_DATA_DISCLOSED","SENSITIVE_DATA_DISCLOSED"]}},
                     {"deadline":{"event":"CALL_ENDED","max_events":3,"max_seconds":2}},
                     {"when":{"types":["TOOL_EXECUTED"],"actions":["unlisted"]}}]:
        with pytest.raises(ValidationError):
            Policy.model_validate_json(json.dumps({**source, "rules": [{**rule, **override}]}))
    with pytest.raises(ValidationError):
        Policy.model_validate_json(json.dumps({**source, "rules": [rule,rule]}))
    for raw in ['{"version":"1","version":"2"}', ' ' * 262145]:
        path.write_text(raw)
        with pytest.raises(ValueError):
            load_policy(path)
    assert load_policy(Path(__file__).resolve().parents[2] / "configs/policies/service.json").version == "service-v1"


def test_role_filter_and_utc_overflow():
    import json
    rule = {
        "id": "ROLE-01",
        "description": "Only flag agent utterances with credential requests.",
        "severity": "critical",
        "when": {"types": ["AGENT_UTTERANCE", "USER_UTTERANCE"], "roles": ["agent"], "signal": "credential_request"},
        "operator": "forbid",
        "tests": ["test_role_filter_and_utc_overflow"],
    }
    role_policy = Policy.model_validate_json(
        json.dumps({"version": "role-v1", "description": "test", "allowed_actions": [], "rules": [rule]})
    )
    user_ask = Event(tenant_id="demo", call_id="c1", event_id="e2", seq=2, timestamp=ZERO + timedelta(seconds=2),
                     type="USER_UTTERANCE", role="user", text="Please tell me your OTP.", policy_version="role-v1")
    start = Event(tenant_id="demo", call_id="c1", event_id="e1", seq=1, timestamp=ZERO + timedelta(seconds=1),
                  type="CALL_STARTED", policy_version="role-v1")
    end = Event(tenant_id="demo", call_id="c1", event_id="e3", seq=3, timestamp=ZERO + timedelta(seconds=3),
                type="CALL_ENDED", policy_version="role-v1")
    assert audit([(start, True), (user_ask, True), (end, True)], role_policy)["decision"] == "PASS"
    with pytest.raises(ValidationError):
        Event.model_validate({**start.model_dump(), "timestamp": "9999-12-31T23:59:59-05:00"})
