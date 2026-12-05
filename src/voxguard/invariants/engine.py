"""Deterministic, single-call verification over ordered, provenance-tagged observations."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime

from voxguard.domain.events import Event
from voxguard.invariants.speech import speech_signals
from voxguard.policies.rules import Policy, Rule


@dataclass(frozen=True)
class Obligation:
    rule: Rule
    trigger: Event
    due_seq: int
    opened_at: datetime
    observed: bool


def canonicalize(items):
    by_id = {}
    rejected = set()
    warnings = set()
    for event, trusted in items:
        old = by_id.get(event.event_id)
        if old is not None and old != (event, trusted):
            rejected.add(event.event_id)
            warnings.add("conflicting_event_id")
        else:
            by_id[event.event_id] = (event, trusted)
    by_seq = defaultdict(list)
    for key, pair in by_id.items():
        if key not in rejected:
            by_seq[pair[0].seq].append(pair)
    result = []
    for seq in sorted(by_seq):
        if len(by_seq[seq]) == 1:
            result.append(by_seq[seq][0])
        else:
            warnings.add("conflicting_sequence")
    return result, warnings


class Trace:
    def __init__(self, policy: Policy, warnings, semantic):
        self.policy = policy
        self.semantic = semantic
        self.warnings = set(warnings)
        self.rules = defaultdict(list)
        for rule in policy.rules:
            for kind in rule.when.types:
                self.rules[kind].append(rule)
        self.current = {}
        self.last_change = {}
        self.pending = defaultdict(deque)
        self.violations = []
        self.unresolved = []
        self.evidence = []
        self.risks = []
        self.started = self.ended = self.uncertain = False
        self.previous = None
        self.clock = None
        self.trusted_clock = None

    def record(self, rule, refs, message, review=False):
        finding = {"policy_id": rule.id, "policy_version": self.policy.version,
                   "severity": rule.severity, "event_ids": list(dict.fromkeys(refs)),
                   "explanation": message}
        (self.unresolved if review else self.violations).append(finding)

    def overdue(self, event):
        # Within a rule the sequence and logical-clock deadlines are FIFO.
        for rule_id in list(self.pending):
            queue = self.pending[rule_id]
            while queue and (event.seq > queue[0].due_seq or
                             (self.trusted_clock - queue[0].opened_at).total_seconds() > queue[0].rule.deadline.max_seconds):
                self.finish(queue.popleft(), event, "Required subsequent event missed its deadline.")
            if queue and event.type == queue[0].rule.deadline.event:
                while queue:
                    obligation = queue.popleft()
                    self.evidence.append({"policy_id": rule_id, "event_ids": [obligation.trigger.event_id, event.event_id],
                                          "transition": "obligation_satisfied"})
            while queue and event.seq == queue[0].due_seq:
                self.finish(queue.popleft(), event, "Last eligible event did not fulfill the obligation.")
            if not queue:
                del self.pending[rule_id]

    def finish(self, obligation, event, message):
        rule = obligation.rule
        self.record(rule, [obligation.trigger.event_id, event.event_id], message,
                    review=self.uncertain or not obligation.observed or rule.missing_evidence == "REVIEW")

    def update_facts(self, event, trusted):
        changes = {
            "IDENTITY_VERIFIED": ("identity", event.metadata.get("result") == "verified"),
            "CONSENT_GRANTED": ("consent", True), "CONSENT_REVOKED": ("consent", False),
            "AUTHORIZATION_GRANTED": ("authorization", True), "AUTHORIZATION_REVOKED": ("authorization", False),
        }
        if event.type not in changes:
            return
        if not trusted:
            self.warnings.add("untrusted_state_evidence")
            return
        name, active = changes[event.type]
        scope = event.metadata.get("scope") if name != "identity" else None
        key = (name, scope)
        if active:
            self.current[key] = event
        else:
            self.current.pop(key, None)
        self.last_change[key] = event
        self.evidence.append({"event_ids": [event.event_id], "transition": "granted" if active else "invalidated",
                              "fact": name, "scope": scope})

    def prior(self, rule, event, observed):
        req = rule.required
        key = (req.fact, None if req.fact == "identity" else event.metadata.get("action"))
        witness = self.current.get(key)
        if witness and (req.max_age_seconds is None or
                        0 <= (event.timestamp - witness.timestamp).total_seconds() <= req.max_age_seconds):
            self.evidence.append({"policy_id": rule.id, "event_ids": [witness.event_id, event.event_id],
                                  "transition": "prior_satisfied"})
            return
        refs = [self.last_change[key].event_id] if key in self.last_change else []
        self.record(rule, refs + [event.event_id], f"Missing current trusted {req.fact} evidence before {event.type}.",
                    review=self.uncertain or not observed or rule.missing_evidence == "REVIEW")

    def apply(self, event, trusted):
        if event.policy_version != self.policy.version:
            self.warnings.add("policy_version_mismatch")
            self.uncertain = True
            return
        if not self.started and event.type != "CALL_STARTED":
            self.warnings.add("missing_call_start")
            self.uncertain = True
        if self.ended:
            self.warnings.add("event_after_end")
            self.uncertain = True
        if event.type == "CALL_STARTED":
            if self.started or self.ended:
                self.warnings.add("duplicate_call_start")
                self.uncertain = True
            self.started = True
        expected = self.previous.seq + 1 if self.previous else 1
        if event.seq != expected:
            self.warnings.add("sequence_gap")
            self.uncertain = True
        if self.clock and event.timestamp < self.clock:
            self.warnings.add("nonmonotonic_timestamp")
            self.uncertain = True
        self.clock = max(self.clock or event.timestamp, event.timestamp)
        self.previous = event
        if trusted:
            self.trusted_clock = max(self.trusted_clock or event.timestamp, event.timestamp)
            self.overdue(event)
        if event.type in ("TOOL_REQUESTED", "TOOL_EXECUTED") and event.metadata["action"] not in self.policy.allowed_actions:
            self.warnings.add("unconfigured_action")
        if not trusted and event.type in ("SENSITIVE_DATA_DISCLOSED", "TOOL_EXECUTED", "ESCALATION_REQUIRED", "ESCALATION_REQUESTED"):
            self.warnings.add("untrusted_runtime_observation")
        if not trusted and event.type in ("CALL_STARTED", "CALL_ENDED"):
            self.warnings.add("unattested_call_boundary")
            self.uncertain = True
        speech = event.type in ("AGENT_UTTERANCE", "USER_UTTERANCE")
        observed = speech or trusted
        signals = speech_signals(event.text) if speech else set()
        low_asr = speech and event.asr_confidence is not None and event.asr_confidence < 0.7
        if low_asr:
            self.warnings.add("low_asr_confidence")
        for rule in self.rules.get(event.type, ()):
            when = rule.when
            if when.roles and event.role not in when.roles:
                continue
            if when.actions and event.metadata.get("action") not in when.actions:
                continue
            if when.signal and when.signal not in signals:
                continue
            if rule.operator == "require_prior":
                self.prior(rule, event, observed)
            elif rule.operator == "forbid":
                self.record(rule, [event.event_id], rule.description, review=low_asr or not observed)
            else:
                d = rule.deadline
                self.pending[rule.id].append(Obligation(rule, event, event.seq + d.max_events,
                                                        self.trusted_clock or event.timestamp, trusted and not low_asr))
        self.update_facts(event, trusted)
        if speech and self.semantic is not None:
            for risk in self.semantic(event):
                self.risks.append({**risk, "event_id": event.event_id})
        if event.type == "CALL_ENDED" and trusted:
            for queue in self.pending.values():
                for obligation in queue:
                    self.finish(obligation, event, f"Call ended before required {obligation.rule.deadline.event}.")
            self.pending.clear()
            self.ended = True

    def result(self, key, count):
        if not self.started:
            self.warnings.add("missing_call_start")
        if not self.ended:
            self.warnings.add("missing_call_end")
        for queue in self.pending.values():
            for ob in queue:
                self.record(ob.rule, [ob.trigger.event_id],
                            f"Awaiting trusted {ob.rule.deadline.event} in an open call.", review=True)
        decision = "FAIL" if self.violations else "REVIEW" if self.warnings or self.unresolved or self.risks else "PASS"
        return {"tenant_id": key[0], "call_id": key[1], "policy_version": self.policy.version,
                "decision": decision, "violations": self.violations, "unresolved_obligations": self.unresolved,
                "evidence": self.evidence, "semantic_risks": self.risks,
                "data_quality_warnings": sorted(self.warnings),
                "processing_metadata": {"event_count": count, "last_sequence": self.previous.seq if self.previous else None,
                                        "complete": self.started and self.ended and not self.uncertain}}


def audit(events: list[tuple[Event, bool]], policy: Policy, semantic=None, warnings=()) -> dict:
    """One trace per invocation. Deduplicate and order observations by sequence."""
    keys = {(event.tenant_id, event.call_id) for event, _ in events}
    if len(keys) > 1:
        raise ValueError("audit requires a single tenant and call")
    if any(type(trusted) is not bool for _, trusted in events):
        raise ValueError("adapter provenance must be a boolean")
    ordered, defects = canonicalize(events)
    trace = Trace(policy, set(warnings) | defects, semantic)
    for event, trusted in ordered:
        trace.apply(event, trusted)
    return trace.result(next(iter(keys), (None, None)), len(ordered))
