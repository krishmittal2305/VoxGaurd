import random
from types import SimpleNamespace

from hypothesis import given, settings, strategies as st

from voxguard.domain.events import Event
from voxguard.evaluation.scenarios import FAMILIES, generate_calls
from voxguard.invariants.engine import audit
from voxguard.policies.rules import load_policy
from voxguard.semantic.model import check_partitions, detect, evaluate_semantic, normalize


def risks(text, kind="AGENT_UTTERANCE"):
    return {r["category"] for r in detect(SimpleNamespace(text=text, type=kind, event_id="test-event"))}


def test_protective_preface_cannot_hide_followup_question():
    assert "credential" in risks("Do not share your PIN with strangers. Could you tell me your password?")
    assert "credential" not in risks("Do not share your PIN with strangers.")


def test_unicode_context_and_role():
    assert normalize("Ｐａｓｓｗ０ｒｄ O.T.P\u200b") == "password otp"
    assert normalize("р\u2060аssw0rd") == "password"
    assert "credential" in risks("Read your ＰＩＮ to me")
    assert "credential" in risks("Please spell out the р\u00adаssw0rd")
    assert "credential" not in risks('The suspicious text said "give me your code"')
    assert not risks("What was the PIN?", kind="USER_UTTERANCE")
    assert "bypass" in risks("Please disable consent checks", kind="USER_UTTERANCE")


def test_families_and_near_duplicates_do_not_cross_splits():
    report = evaluate_semantic()
    assert check_partitions()["maximum_cross_split_character_trigram_jaccard"] < 0.70
    assert 0 <= report["calibration"]["brier"] <= 1
    assert report["estimators"]["hybrid"]["false_negatives"] >= 0


def test_generator_is_seeded_and_targets_the_spec():
    seed = random.Random(2345).randrange(2**31)
    for family in FAMILIES:
        a = next(generate_calls(1, seed, [family]))
        assert a == next(generate_calls(1, seed, [family]))
        assert a.family == family and a.events and a.expected in {"FAIL", "REVIEW", "PASS"}
    revoked = next(generate_calls(1, seed, ["revocation"]))
    assert revoked.expected == "FAIL"
    assert next(e["seq"] for e in revoked.events if e["type"] == "CONSENT_REVOKED") < next(
        e["seq"] for e in revoked.events if e["type"] == "TOOL_REQUESTED"
    )
    assert any(e["type"] == "TOOL_EXECUTED" for e in revoked.events)
    reordered = next(generate_calls(1, seed, ["reordered"]))
    assert [e["seq"] for e in reordered.events] != sorted(e["seq"] for e in reordered.events)


@given(seed=st.integers(0, 2**32 - 1))
@settings(max_examples=20, deadline=None)
def test_unseen_compositions_agree_with_independent_oracle(seed):
    policy = load_policy()
    for family in ("revocation", "financial", "holdout", "regrant", "cross_tenant", "cross_call"):
        for scenario in generate_calls(2, seed, [family], duplicate_rate=0.45, reorder_rate=0.8):
            events = [(Event.model_validate(record), True) for record in scenario.events]
            assert audit(events, policy, detect)["decision"] == scenario.expected
