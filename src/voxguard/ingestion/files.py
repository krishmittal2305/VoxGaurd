"""Bounded file framing. Errors include positions, never submitted transcript text."""
from __future__ import annotations

import json
from pathlib import Path

MAX_LINE = 64 * 1024
MAX_BATCH_FILE = 8 * 1024 * 1024


class InputError(ValueError):
    """A client can fix this request without changing the server."""


def _unique(pairs):
    output = {}
    for name, value in pairs:
        if name in output:
            raise InputError("duplicate JSON field")
        output[name] = value
    return output


def decode(data, location):
    def reject_constant(_):
        raise InputError("non-finite numeric constant")
    try:
        return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InputError(f"{location}: invalid UTF-8 JSON, non-finite constant or duplicate fields") from exc


def read_jsonl(path):
    with Path(path).open("rb") as stream:
        line_number = 0
        found = False
        while line := stream.readline(MAX_LINE + 1):
            line_number += 1
            if len(line) > MAX_LINE:
                raise InputError(f"line {line_number}: record exceeds {MAX_LINE} bytes")
            if not line.strip():
                continue
            item = decode(line, f"line {line_number}")
            if not isinstance(item, dict):
                raise InputError(f"line {line_number}: expected an event object")
            found = True
            yield item
        if not found:
            raise InputError("JSONL input contains no event objects")


def read_json(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_BATCH_FILE + 1)
    if len(data) > MAX_BATCH_FILE:
        raise InputError(f"JSON file exceeds {MAX_BATCH_FILE} bytes; use JSONL")
    items = decode(data, "JSON file")
    if isinstance(items, dict):
        if "events" in items and set(items) != {"events"}:
            raise InputError("batch wrapper accepts only the events field")
        items = items.get("events", [items])
    if not isinstance(items, list) or not items or not all(isinstance(item, dict) for item in items):
        raise InputError("expected an event, nonempty event array or object containing an events array")
    yield from items
