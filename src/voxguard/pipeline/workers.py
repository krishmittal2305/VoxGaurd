"""Bounded asynchronous admission, FIFO shard execution and commit acknowledgements."""
from __future__ import annotations

import asyncio
import time
import zlib
from dataclasses import dataclass

from voxguard.ingestion.files import InputError
from voxguard.observability.samples import Samples
from voxguard.persistence.store import bounded, record_key


@dataclass
class Job:
    records: list
    trusted: bool
    answer: asyncio.Future
    submitted: float


class Pipeline:
    def __init__(self, store, workers=4, queue_size=32):
        if not (1 <= workers <= 64 and 1 <= queue_size <= 1024):
            raise ValueError("workers must be 1..64 and queue_size 1..1024")
        self.store = store
        self.queues = [asyncio.Queue(queue_size) for _ in range(workers)]
        self.tasks = {}
        self.state = "new"
        self.peak = self.saturated = self.accepted = self.completed = self.failed = 0
        self.admitting = 0
        self.admissions_done = asyncio.Event()
        self.admissions_done.set()
        self.drain_task = None
        self.wait_samples, self.service_samples, self.total_samples = Samples(), Samples(), Samples()

    async def start(self):
        if self.state == "running":
            return
        if self.state != "new":
            raise RuntimeError("closed pipeline; construct a new instance")
        self.state = "running"
        for index in range(len(self.queues)):
            self._spawn(index)

    def _spawn(self, index):
        task = asyncio.create_task(self._worker(index), name=f"voxguard-shard-{index}")
        self.tasks[index] = task
        task.add_done_callback(lambda done: self._supervise(index, done))

    def _supervise(self, index, task):
        interrupted = task.cancelled() or task.exception() is not None
        if interrupted and self.state in {"running", "draining"}:
            self._spawn(index)

    async def submit(self, records, *, trusted=False):
        if self.state != "running":
            raise RuntimeError("pipeline is not accepting records")
        items = bounded(records)
        key = record_key(items[0])
        if any(record_key(item) != key for item in items[1:]):
            raise InputError("pipeline submission must contain a single tenant and call")
        shard = zlib.crc32("\0".join(key).encode()) % len(self.queues)
        queue = self.queues[shard]
        answer = asyncio.get_running_loop().create_future()
        # Observe exceptions even when an HTTP client disconnects before the acknowledgement.
        answer.add_done_callback(lambda future: None if future.cancelled() else future.exception())
        job = Job(items, trusted, answer, time.perf_counter())
        self.admitting += 1
        self.admissions_done.clear()
        if queue.full():
            self.saturated += 1
        try:
            await queue.put(job)
            self.accepted += 1
            self.peak = max(self.peak, sum(q.qsize() for q in self.queues))
        finally:
            self.admitting -= 1
            if self.admitting == 0:
                self.admissions_done.set()
        return await asyncio.shield(answer)

    async def _worker(self, index):
        queue = self.queues[index]
        while True:
            job = await queue.get()
            started = time.perf_counter()
            self.wait_samples.add(started - job.submitted)
            commit = asyncio.create_task(asyncio.to_thread(self.store.ingest, job.records, trusted=job.trusted))
            interrupted = False
            try:
                # A cancelled shard must observe the outstanding commit before its successor may run.
                while True:
                    try:
                        result = await asyncio.shield(commit)
                        break
                    except asyncio.CancelledError:
                        if commit.cancelled():
                            raise RuntimeError("worker interrupted before commit; retry the batch") from None
                        interrupted = True
                job.answer.set_result(result)
                self.completed += 1
            except Exception as exc:
                job.answer.set_exception(exc)
                self.failed += 1
            finally:
                finished = time.perf_counter()
                self.service_samples.add(finished - started)
                self.total_samples.add(finished - job.submitted)
                queue.task_done()
            if interrupted:
                raise asyncio.CancelledError

    async def _drain(self):
        await self.admissions_done.wait()
        await asyncio.gather(*(q.join() for q in self.queues))
        self.state = "stopping"
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        self.state = "closed"

    async def close(self):
        if self.state == "new":
            self.state = "closed"
        if self.state == "closed":
            return
        if self.drain_task is None:
            self.state = "draining"
            self.drain_task = asyncio.create_task(self._drain())
        await asyncio.shield(self.drain_task)

    def metrics(self):
        return {
            "workers": len(self.queues), "queue_depth": sum(q.qsize() for q in self.queues),
            "peak_queue_depth": self.peak, "capacity": sum(q.maxsize for q in self.queues),
            "saturated": self.saturated, "accepted": self.accepted, "completed": self.completed,
            "failed": self.failed, "queue_wait_ms": self.wait_samples.snapshot(),
            "service_ms": self.service_samples.snapshot(), "end_to_end_ms": self.total_samples.snapshot(),
        }
