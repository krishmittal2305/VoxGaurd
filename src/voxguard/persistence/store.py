"""Transactional per-call event journal and current audit projection."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from itertools import islice
from pathlib import Path

from pydantic import ValidationError

from voxguard.domain.events import Event
from voxguard.ingestion.files import InputError
from voxguard.invariants.engine import audit
from voxguard.observability.samples import Samples
from voxguard.persistence.privacy import Vault, compact, timeline_entry

MAX_BATCH = 2048
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")
_RANK = {"none": 0, "info": 1, "low": 2, "medium": 3, "high": 4, "critical": 5}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS calls(
 tenant_id TEXT,call_id TEXT,revision INTEGER NOT NULL,quality TEXT NOT NULL,result TEXT NOT NULL,
 decision TEXT NOT NULL,severity TEXT NOT NULL,policy_version TEXT NOT NULL,event_count INTEGER NOT NULL,
 violation_count INTEGER NOT NULL,warning_count INTEGER NOT NULL,updated_at TEXT NOT NULL,
 PRIMARY KEY(tenant_id,call_id)
);
CREATE TABLE IF NOT EXISTS events(
 tenant_id TEXT,call_id TEXT,event_id TEXT,seq INTEGER NOT NULL,digest BLOB NOT NULL,trusted INTEGER NOT NULL,
 envelope BLOB NOT NULL,PRIMARY KEY(tenant_id,call_id,event_id),UNIQUE(tenant_id,call_id,seq),
 FOREIGN KEY(tenant_id,call_id) REFERENCES calls(tenant_id,call_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS findings(
 tenant_id TEXT,call_id TEXT,ordinal INTEGER,severity TEXT NOT NULL,body TEXT NOT NULL,
 PRIMARY KEY(tenant_id,call_id,ordinal),
 FOREIGN KEY(tenant_id,call_id) REFERENCES calls(tenant_id,call_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS calls_recent ON calls(updated_at DESC,tenant_id,call_id);
CREATE INDEX IF NOT EXISTS calls_by_decision ON calls(decision,updated_at DESC);
CREATE INDEX IF NOT EXISTS findings_by_severity ON findings(severity);
"""


@lru_cache(maxsize=2)
def _bundle_version(hybrid):
    base = Path(__file__).resolve().parents[1]
    files = ["domain/events.py", "invariants/engine.py", "invariants/speech.py", "policies/rules.py"]
    if hybrid:
        files.extend(["semantic/model.py", "semantic/corpus.py"])
    digest = hashlib.sha256()
    for name in files:
        digest.update(name.encode())
        digest.update((base / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def record_key(record):
    if isinstance(record, Event):
        return record.tenant_id, record.call_id
    if isinstance(record, dict):
        key = record.get("tenant_id"), record.get("call_id")
        if all(isinstance(x, str) and _ID.fullmatch(x) for x in key):
            return key
    raise InputError("record requires valid tenant_id and call_id; batch was not committed")


def demo_database(directory, policy):
    """Give each demo build an isolated projection without replacing earlier evidence."""
    profile = compact(policy.model_dump(mode="json"))
    identity = hashlib.sha256((_bundle_version(True) + profile).encode()).hexdigest()[:16]
    return Path(directory) / f"console-{identity}.sqlite"


def bounded(records):
    items = list(islice(iter(records), MAX_BATCH + 1))
    if not 1 <= len(items) <= MAX_BATCH:
        raise InputError(f"submit between 1 and {MAX_BATCH} events per batch")
    return items


def _page(limit, offset):
    if not (isinstance(limit, int) and 1 <= limit <= 250 and isinstance(offset, int) and 0 <= offset):
        raise InputError("limit must be 1..250 and offset must be nonnegative")


@dataclass
class Plan:
    key: tuple
    revision: int
    quality: set
    additions: list
    result: dict
    event_count: int
    changed: bool


class Store:
    def __init__(self, path, policy, semantic=None, *, reorder_window=32, max_events=2048, semantic_revision=None):
        if not 0 <= reorder_window <= 65536 or not 1 <= max_events <= 16384:
            raise ValueError("invalid reorder_window or max_events")
        self.policy, self.semantic = policy, semantic
        self.reorder_window, self.max_events = reorder_window, max_events
        self.lock = threading.RLock()
        self.started = time.perf_counter()
        self.engine_ms, self.write_ms = Samples(), Samples()
        self.commits = self.audits = self.inserted = 0
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self.vault = Vault(path)
        self.db = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False, timeout=5)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.executescript(_SCHEMA)
            with self._transaction(True):
                self._bind("key_id", self.vault.identifier)
                self.db.execute("INSERT OR IGNORE INTO settings VALUES('revision','0')")
                # Prevent a new profile from serving stale verdicts from a previous profile.
                self._bind("policy", compact(policy.model_dump(mode="json")))
                detector = "off" if semantic is None else (
                    f"{getattr(semantic, '__module__', type(semantic).__module__)}."
                    f"{getattr(semantic, '__qualname__', type(semantic).__qualname__)}"
                )
                self._bind("evaluator", compact([_bundle_version(semantic is not None), detector, semantic_revision]))
        except BaseException:
            self.db.close()
            raise

    def _bind(self, name, value):
        self.db.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", (name, value))
        stored = self.db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()[0]
        if stored != value:
            raise ValueError(f"database {name} mismatch; use the matching configuration or a new database")

    @contextmanager
    def _transaction(self, write=False):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise

    def close(self):
        with self.lock:
            self.db.close()

    def _snapshot(self, key):
        head = self.db.execute(
            "SELECT revision,quality,result FROM calls WHERE tenant_id=? AND call_id=?", key
        ).fetchone()
        rows = self.db.execute(
            "SELECT event_id,seq,digest,trusted,envelope FROM events "
            "WHERE tenant_id=? AND call_id=? ORDER BY seq", key
        ).fetchall() if head else []
        return head, rows

    def _decode(self, row, key):
        trusted = bool(row["trusted"])
        body = self.vault.open(row["envelope"], key, row["event_id"], trusted)
        return Event.model_validate_json(body), trusted

    def _empty(self, key, quality):
        return {
            "tenant_id": key[0], "call_id": key[1], "policy_version": self.policy.version,
            "decision": "REVIEW", "violations": [], "evidence": [], "unresolved_obligations": [],
            "semantic_risks": [], "data_quality_warnings": sorted(quality),
            "processing_metadata": {"event_count": 0},
        }

    def _plan(self, key, items, trusted, head, rows):
        quality = set(json.loads(head["quality"])) if head else set()
        original_quality = quality.copy()
        fingerprints = {row["event_id"]: row["digest"] for row in rows}
        sequences = {row["seq"] for row in rows}
        latest = max(sequences, default=0)
        added_events, additions = [], []
        for item in items:
            if item is None:
                quality.add("schema validation failed for an attributed record")
                continue
            event, body, digest = item
            prior = fingerprints.get(event.event_id)
            if prior is not None:
                if prior != digest:
                    quality.add("conflicting event_id or channel provenance quarantined")
                continue
            if event.seq in sequences:
                quality.add("conflicting sequence number quarantined")
                continue
            if event.seq < latest - self.reorder_window:
                quality.add("arrival beyond reorder window quarantined")
                continue
            if len(sequences) >= self.max_events:
                quality.add("per-call event limit reached; additional events quarantined")
                continue
            sequences.add(event.seq)
            fingerprints[event.event_id] = digest
            latest = max(latest, event.seq)
            added_events.append((event, trusted))
            envelope = self.vault.seal(body, key, event.event_id, trusted)
            additions.append((*key, event.event_id, event.seq, digest, trusted, envelope))
        changed = head is None or bool(additions) or original_quality != quality
        if changed:
            trace = [self._decode(row, key) for row in rows] + added_events
            trace.sort(key=lambda entry: entry[0].seq)
            result = audit(trace, self.policy, self.semantic, sorted(quality)) if trace else self._empty(key, quality)
        else:
            result = json.loads(head["result"])
        return Plan(key, head["revision"] if head else 0, quality, additions, result, len(sequences), changed)

    def _persist(self, plan, now, revision):
        result = plan.result
        findings = result["violations"]
        severity = max((x["severity"].lower() for x in findings), key=lambda x: _RANK.get(x, 0), default="none")
        self.db.execute(
            "INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(tenant_id,call_id) "
            "DO UPDATE SET revision=excluded.revision,quality=excluded.quality,result=excluded.result,"
            "decision=excluded.decision,severity=excluded.severity,policy_version=excluded.policy_version,"
            "event_count=excluded.event_count,violation_count=excluded.violation_count,"
            "warning_count=excluded.warning_count,updated_at=excluded.updated_at",
            (*plan.key, revision, compact(sorted(plan.quality)), compact(result), result["decision"],
             severity, result["policy_version"], plan.event_count, len(findings),
             len(result["data_quality_warnings"]), now),
        )
        self.db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?)", plan.additions)
        if plan.revision:
            self.db.execute("DELETE FROM findings WHERE tenant_id=? AND call_id=?", plan.key)
        self.db.executemany(
            "INSERT INTO findings VALUES(?,?,?,?,?)",
            ((*plan.key, i, finding["severity"].lower(), compact(finding)) for i, finding in enumerate(findings)),
        )

    def ingest(self, records, *, trusted=False):
        if type(trusted) is not bool:
            raise InputError("trusted must be a channel assertion")
        groups = defaultdict(list)
        for item in bounded(records):
            key = record_key(item)
            try:
                event = item if isinstance(item, Event) else Event.model_validate(item)
            except ValidationError:
                groups[key].append(None)
                continue
            body = compact(event.model_dump(mode="json")).encode()
            groups[key].append((event, body, self.vault.fingerprint(body, trusted)))
        for _ in range(8):
            plans = []
            timings = []
            for key, items in groups.items():
                with self._transaction():
                    head, rows = self._snapshot(key)
                start = time.perf_counter()
                plans.append(self._plan(key, items, trusted, head, rows))
                timings.append(time.perf_counter() - start)
            start = time.perf_counter()
            with self._transaction(True):
                # Verify even idempotent plans: a different connection may have advanced the projection.
                for plan in plans:
                    row = self.db.execute(
                        "SELECT revision FROM calls WHERE tenant_id=? AND call_id=?", plan.key
                    ).fetchone()
                    if (row[0] if row else 0) != plan.revision:
                        break
                else:
                    now = datetime.now(timezone.utc).isoformat()
                    # A monotonic database-wide token prevents stale snapshots after a retention delete/reinsert.
                    revision = None
                    if any(plan.changed for plan in plans):
                        revision = int(self.db.execute(
                            "UPDATE settings SET value=CAST(value AS INTEGER)+1 WHERE name='revision' RETURNING value"
                        ).fetchone()[0])
                    for plan in plans:
                        if plan.changed:
                            self._persist(plan, now, revision)
                    break
        else:
            raise RuntimeError("concurrent writers repeatedly changed the trace; retry this batch")
        # Counters advance only after SQLite acknowledges COMMIT.
        with self.lock:
            for duration, plan in zip(timings, plans, strict=True):
                if plan.changed:
                    self.engine_ms.add(duration)
                    self.audits += 1
                    self.inserted += len(plan.additions)
            self.write_ms.add(time.perf_counter() - start)
            self.commits += 1
        return [plan.result for plan in plans]

    def _read_trace(self, key):
        with self._transaction():
            head, rows = self._snapshot(key)
        return head, [self._decode(r, key) for r in rows]

    def replay(self, tenant_id, call_id):
        key = tenant_id, call_id
        head, trace = self._read_trace(key)
        if head is None:
            return None
        quality = json.loads(head["quality"])
        return audit(trace, self.policy, self.semantic, quality) if trace else self._empty(key, quality)

    def detail(self, tenant_id, call_id):
        head, trace = self._read_trace((tenant_id, call_id))
        if head is None:
            return None
        return {**json.loads(head["result"]), "timeline": [timeline_entry(e, t) for e, t in trace]}

    def calls(self, *, tenant_id=None, decision=None, search=None, severity=None, limit=50, offset=0):
        _page(limit, offset)
        clauses, params = [], []
        for column, value in (("tenant_id", tenant_id), ("decision", decision), ("severity", severity)):
            if value is not None:
                clauses.append(column + "=?")
                params.append(value.lower() if column == "severity" else value)
        if search:
            clauses.append("instr(call_id,?)>0")
            params.append(search)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        query = (
            "SELECT tenant_id,call_id,decision,severity,policy_version,event_count,violation_count,"
            "warning_count,updated_at FROM calls" + where + " ORDER BY updated_at DESC,tenant_id,call_id LIMIT ? OFFSET ?"
        )
        with self.lock:
            return [dict(r) for r in self.db.execute(query, (*params, limit, offset))]

    def violations(self, *, tenant_id=None, limit=50, offset=0):
        _page(limit, offset)
        where, params = (" WHERE tenant_id=?", [tenant_id]) if tenant_id is not None else ("", [])
        query = "SELECT tenant_id,call_id,body FROM findings" + where + " ORDER BY tenant_id,call_id,ordinal LIMIT ? OFFSET ?"
        with self.lock:
            return [dict(json.loads(r[2]), tenant_id=r[0], call_id=r[1]) for r in self.db.execute(query, (*params, limit, offset))]

    def metrics(self):
        with self._transaction():
            decisions = dict.fromkeys(("PASS", "FAIL", "REVIEW"), 0)
            decisions.update(dict(self.db.execute("SELECT decision,COUNT(*) FROM calls GROUP BY decision")))
            events, warnings = self.db.execute("SELECT coalesce(sum(event_count),0),coalesce(sum(warning_count),0) FROM calls").fetchone()
            critical = self.db.execute("SELECT count(*) FROM findings WHERE severity='critical'").fetchone()[0]
            elapsed = time.perf_counter() - self.started
            return {
                "total_calls": sum(decisions.values()), "decisions": decisions, "persisted_events": events,
                "critical_violations": critical, "data_quality_warnings": warnings, "duration_seconds": elapsed,
                "process_calls_per_second": self.audits / elapsed, "process_events_per_second": self.inserted / elapsed,
                "engine_ms": self.engine_ms.snapshot(), "write_ms": self.write_ms.snapshot(),
                "committed_batches": self.commits, "process_call_updates": self.audits,
                "process_inserted_events": self.inserted,
            }

    def purge(self, before):
        if not isinstance(before, datetime) or before.utcoffset() is None:
            raise InputError("retention cutoff must be timezone-aware")
        with self._transaction(True):
            return self.db.execute(
                "DELETE FROM calls WHERE updated_at<?", (before.astimezone(timezone.utc).isoformat(),)
            ).rowcount
