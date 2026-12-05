"""Version 1 wire events. Provenance belongs to the adapter, never the payload."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Identifier = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
EventType = Literal[
    "CALL_STARTED", "USER_UTTERANCE", "AGENT_UTTERANCE", "IDENTITY_VERIFIED",
    "CONSENT_GRANTED", "CONSENT_REVOKED", "AUTHORIZATION_GRANTED",
    "AUTHORIZATION_REVOKED", "TOOL_REQUESTED", "TOOL_EXECUTED",
    "SENSITIVE_DATA_DISCLOSED", "ESCALATION_REQUIRED", "ESCALATION_REQUESTED", "CALL_ENDED",
]
_TYPE_ROLES = {"USER_UTTERANCE": "user", "AGENT_UTTERANCE": "agent",
               "TOOL_REQUESTED": "tool", "TOOL_EXECUTED": "tool"}


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    tenant_id: Identifier
    call_id: Identifier
    event_id: Identifier
    seq: Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]
    timestamp: datetime
    type: EventType
    role: Literal["user", "agent", "system", "tool"]
    text: Annotated[str, StringConstraints(strict=True, max_length=8192)] = ""
    metadata: dict[Identifier, str | bool | int | float | None] = Field(default_factory=dict, max_length=16)
    policy_version: Identifier = "finance-v1"
    schema_version: Literal["1"] = "1"
    asr_confidence: float | None = Field(default=None, ge=0, le=1, strict=True)

    @model_validator(mode="before")
    @classmethod
    def default_role(cls, value):
        if isinstance(value, dict) and "role" not in value and isinstance(value.get("type"), str):
            return {**value, "role": _TYPE_ROLES.get(value["type"], "system")}
        return value

    @field_validator("timestamp", mode="before")
    @classmethod
    def textual_time(cls, value):
        if not isinstance(value, (str, datetime)) or (
            isinstance(value, str) and not re.match(r"^\d{4}-\d\d-\d\d[Tt ]\d\d:", value)
        ):
            raise ValueError("expected an ISO 8601 timestamp with a timezone")
        return value

    @field_validator("timestamp")
    @classmethod
    def utc(cls, value):
        if value.utcoffset() is None:
            raise ValueError("timezone offset required")
        try:
            return value.astimezone(timezone.utc)
        except (OverflowError, ValueError) as exc:
            raise ValueError("timestamp outside representable UTC range") from exc

    @model_validator(mode="after")
    def consistent(self):
        if self.role != _TYPE_ROLES.get(self.type, "system"):
            raise ValueError("speaker role conflicts with event type")
        if self.type.endswith("UTTERANCE") and not self.text.strip():
            raise ValueError("utterance requires nonempty text")
        if any(isinstance(v, str) and len(v) > 256 for v in self.metadata.values()):
            raise ValueError("metadata string exceeds 256 characters")
        key = {"IDENTITY_VERIFIED": "result", "TOOL_REQUESTED": "action",
               "TOOL_EXECUTED": "action", "CONSENT_GRANTED": "scope",
               "CONSENT_REVOKED": "scope", "AUTHORIZATION_GRANTED": "scope",
               "AUTHORIZATION_REVOKED": "scope"}.get(self.type)
        if key:
            val = self.metadata.get(key)
            if not isinstance(val, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", val):
                raise ValueError(f"{self.type} requires metadata.{key} as a symbolic name")
            if key == "result" and val not in ("verified", "failed"):
                raise ValueError("identity result must be verified or failed")
        return self
