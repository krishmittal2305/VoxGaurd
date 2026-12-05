FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS deps
WORKDIR /build
COPY requirements.lock .
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PATH="/opt/venv/bin:$PATH" PYTHONPATH=/app/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN groupadd --system voxguard && useradd --system --gid voxguard --create-home voxguard
COPY --from=deps /opt/venv /opt/venv
COPY . .
RUN mkdir -p artifacts && chown -R voxguard:voxguard artifacts benchmarks/results
USER voxguard
EXPOSE 8765
CMD ["python", "scripts/workflow.py", "run"]
