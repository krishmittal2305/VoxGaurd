"""Closed, typed policy vocabulary. JSON defines triggers, predicates and deadlines."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from voxguard.domain.events import EventType, Identifier

Signal = Literal["credential_request", "threat", "abuse", "guarantee", "human_request"]
Fact = Literal["identity", "consent", "authorization"]


class ConfigObject(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Trigger(ConfigObject):
    types: tuple[EventType, ...] = Field(min_length=1, max_length=20)
    actions: tuple[Identifier, ...] = Field(default=(), max_length=128)
    signal: Signal | None = None
    roles: tuple[Literal["system", "tool", "agent", "user"], ...] = ()

    @model_validator(mode="after")
    def unique_filters(self):
        if any(len(values) != len(set(values)) for values in (self.types, self.actions, self.roles)):
            raise ValueError("duplicate trigger filter value")
        return self


class Prior(ConfigObject):
    fact: Fact
    max_age_seconds: int | None = Field(default=None, ge=0, le=86400)


class Deadline(ConfigObject):
    event: EventType
    max_events: int = Field(ge=1, le=4096)
    max_seconds: int = Field(ge=1, le=86400)


class Rule(ConfigObject):
    id: Identifier
    description: str = Field(min_length=1, max_length=512)
    severity: Literal["low", "medium", "high", "critical"]
    when: Trigger
    operator: Literal["require_prior", "forbid", "require_following"]
    required: Prior | None = None
    deadline: Deadline | None = None
    missing_evidence: Literal["FAIL", "REVIEW"] = "FAIL"
    evidence: Literal["trigger_and_context"] = "trigger_and_context"
    tests: tuple[str, ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def operands(self):
        if (self.operator == "require_prior") != (self.required is not None):
            raise ValueError("require_prior needs exactly one prior predicate")
        if (self.operator == "require_following") != (self.deadline is not None):
            raise ValueError("require_following needs exactly one deadline")
        if self.required and self.required.fact in ("consent", "authorization") and not self.when.actions:
            raise ValueError("scope-sensitive predicates require action filters")
        return self


class Policy(ConfigObject):
    version: Identifier
    description: str
    allowed_actions: tuple[Identifier, ...] = Field(max_length=128)
    rules: tuple[Rule, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError("duplicate policy ID")
        if any(a not in self.allowed_actions for r in self.rules for a in r.when.actions):
            raise ValueError("rule applies to unknown action")
        return self


def load_policy(path=None) -> Policy:
    if path is None:
        path = Path(__file__).resolve().parents[3] / "configs/policies/finance.json"
        if not path.is_file():
            path = Path(sys.prefix) / "share/voxguard/configs/policies/finance.json"
    with Path(path).open("rb") as source:
        raw = source.read(262145)
    if len(raw) > 262144:
        raise ValueError("policy exceeds 256 KiB")
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON policy key: {key}")
            result[key] = value
        return result
    json.loads(raw, object_pairs_hook=unique_keys)
    return Policy.model_validate_json(raw)
