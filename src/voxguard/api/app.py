"""Bounded loopback demonstration API. Runtime provenance is set at this boundary."""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import Headers
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from voxguard.evaluation.scenarios import FAMILIES, generate_calls
from voxguard.ingestion.files import InputError, decode
from voxguard.persistence.store import Store, demo_database
from voxguard.pipeline.workers import Pipeline
from voxguard.policies.rules import load_policy
from voxguard.semantic.model import detect

ROOT = Path(__file__).resolve().parents[3]
WEB = Path(__file__).resolve().parents[1] / "web"
BYTE_LIMIT = 1_048_576


class RequestBoundary:
    """Bound streamed and chunked POST bodies before FastAPI's JSON decoder."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)

        async def reject(code, reason):
            await JSONResponse({"detail": reason}, status_code=code)(scope, receive, send)

        origin = headers.get("origin")
        if origin and urlparse(origin).netloc != headers.get("host"):
            return await reject(403, "Cross-origin writes are disabled.")
        if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return await reject(415, "Send application/json.")
        data = bytearray()
        try:
            async with asyncio.timeout(10):
                while True:
                    part = await receive()
                    if part["type"] == "http.disconnect":
                        return
                    chunk = part.get("body", b"")
                    if len(data) + len(chunk) > BYTE_LIMIT:
                        return await reject(413, "Request exceeds one MiB.")
                    data.extend(chunk)
                    if not part.get("more_body"):
                        break
        except TimeoutError:
            return await reject(408, "Request body timed out.")
        try:
            decode(bytes(data), "HTTP request")
        except InputError:
            return await reject(422, "Malformed JSON, duplicate fields or non-finite number.")

        async def replay():
            nonlocal data
            if data is None:
                return await receive()
            body, data = bytes(data), None
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


class AuditBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[dict[str, Any]] = Field(min_length=1, max_length=512)


class ScenarioBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seed: int = Field(default=17, ge=0, le=2**32 - 1)
    count: int = Field(default=12, ge=1, le=64)
    categories: list[str] | None = Field(default=None, min_length=1, max_length=64)


def create_app(db_path=None, policy_path=None, benchmark_dir=None, runtime_token=None, workers=2, queue_size=16):
    policy = load_policy(policy_path)
    database = Path(db_path or os.environ.get("VOXGUARD_DB") or demo_database(ROOT / "artifacts", policy))
    results = Path(benchmark_dir or ROOT / "benchmarks/results")
    token = runtime_token or os.environ.get("VOXGUARD_RUNTIME_TOKEN")

    @asynccontextmanager
    async def lifespan(app):
        database.parent.mkdir(parents=True, exist_ok=True)
        store = Store(database, policy, detect)
        pipeline = Pipeline(store, workers=workers, queue_size=queue_size)
        await pipeline.start()
        app.state.store = store
        app.state.pipeline = pipeline
        app.state.admission = asyncio.Semaphore(24)
        try:
            yield
        finally:
            await pipeline.close()
            store.close()

    app = FastAPI(title="VoxGuard", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(RequestBoundary)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"], www_redirect=False)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return JSONResponse({"detail": "Invalid request shape or value outside allowed bounds."}, 422)

    def provenance(request):
        auth = request.headers.get("authorization")
        if auth is None:
            return False
        if not token or not hmac.compare_digest(auth.encode(), ("Bearer " + token).encode()):
            raise HTTPException(401, "Invalid runtime credential.")
        return True

    async def process(request, events, trusted):
        groups = defaultdict(list)
        for event in events:
            key = (event.get("tenant_id"), event.get("call_id"))
            if not all(isinstance(value, str) and 0 < len(value) <= 128 for value in key):
                raise HTTPException(422, "Each event needs a bounded tenant_id and call_id.")
            groups[key].append(event)
        semaphore = request.app.state.admission
        if semaphore.locked():
            raise HTTPException(429, "Ingestion is busy. Retry the same event IDs.")
        async with semaphore:
            try:
                batches = await asyncio.gather(*(request.app.state.pipeline.submit(group, trusted=trusted)
                                                 for group in groups.values()))
            except ValueError as exc:
                raise HTTPException(422, "Invalid input bounds or event group.") from exc
        return {"results": [row for batch in batches for row in batch]}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready(request: Request):
        request.app.state.store.calls(limit=1)
        return {"status": "ready", "policy_version": policy.version}

    @app.post("/api/v1/audit")
    async def audit_batch(batch: AuditBatch, request: Request):
        return await process(request, batch.events, provenance(request))

    @app.post("/api/v1/events")
    async def event(record: dict, request: Request):
        return await process(request, [record], provenance(request))

    @app.get("/api/v1/calls")
    def calls(request: Request, tenant_id: str | None = Query(None, max_length=128),
              decision: Literal["PASS", "FAIL", "REVIEW"] | None = None,
              severity: str | None = Query(None, max_length=20), search: str | None = Query(None, max_length=128),
              limit: int = Query(40, ge=1, le=100), offset: int = Query(0, ge=0, le=1_000_000)):
        return {"items": request.app.state.store.calls(tenant_id=tenant_id, decision=decision,
                severity=severity, search=search, limit=limit, offset=offset)}

    @app.get("/api/v1/calls/{call_id}")
    def detail(request: Request, call_id: str, tenant_id: str = Query(min_length=1, max_length=128)):
        row = request.app.state.store.detail(tenant_id, call_id)
        if row is None:
            raise HTTPException(404, "Unknown call for this tenant.")
        return row

    @app.get("/api/v1/violations")
    def violations(request: Request, tenant_id: str | None = Query(None, max_length=128),
                   limit: int = Query(40, ge=1, le=100), offset: int = Query(0, ge=0, le=1_000_000)):
        return {"items": request.app.state.store.violations(tenant_id=tenant_id, limit=limit, offset=offset)}

    @app.get("/api/v1/policies")
    def policies():
        return {"version": policy.version, "rules": [r.model_dump(mode="json") for r in policy.rules]}

    @app.get("/api/v1/metrics")
    def metrics(request: Request):
        return {**request.app.state.store.metrics(), "pipeline": request.app.state.pipeline.metrics()}

    @app.get("/api/v1/benchmarks")
    def benchmarks():
        reports = {}
        for name in ("reference", "latest", "stress"):
            path = results / (name + ".json")
            if path.is_file():
                reports[name] = json.loads(path.read_text(encoding="utf-8"))
        return {"reports": reports}

    @app.get("/api/v1/scenarios")
    def scenarios():
        return {"categories": list(FAMILIES)}

    @app.post("/api/v1/scenarios")
    async def run_scenarios(options: ScenarioBatch, request: Request):
        if options.categories and set(options.categories) - set(FAMILIES):
            raise HTTPException(422, "Unknown scenario category.")
        run_id = uuid.uuid4().hex[:12]
        cases = await run_in_threadpool(lambda: list(generate_calls(options.count, seed=options.seed,
                                                                    categories=options.categories)))
        rows = []
        for case in cases:
            events = [dict(e, tenant_id="lab-" + run_id + "-" + str(e["tenant_id"])) for e in case.events]
            response = await process(request, events, True)
            rows.extend({"family": case.family, "expected": case.expected, **r} for r in response["results"])
        return {"run_id": run_id, "results": rows}

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB / "index.html", headers={"Content-Security-Policy":
            "default-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})

    app.mount("/assets", StaticFiles(directory=WEB), name="assets")
    return app
