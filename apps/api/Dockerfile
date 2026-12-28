FROM python:3.12-slim AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install exactly the versions in uv.lock (hash-checked), then the project
# itself without re-resolving dependencies (G-01). uv is only needed to export
# the lock and is removed so it does not ship in the runtime image.
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir "uv==0.12.5" && \
    uv export --frozen --no-emit-project --format requirements-txt -o /tmp/requirements.txt && \
    pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt && \
    pip uninstall -y uv && \
    rm /tmp/requirements.txt
COPY src ./src
RUN pip install --no-cache-dir --no-deps .

FROM python:3.12-slim AS runner

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy installed packages from builder
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Create shared uploads directory
RUN mkdir -p /app/uploads /tmp/recruiter_ai_uploads && chmod 777 /app/uploads /tmp/recruiter_ai_uploads

# Copy application code and migrations
COPY pyproject.toml alembic.ini ./
COPY alembic ./alembic
COPY src ./src

# The recruiter label review survey (/review/[token]) reads the benchmark's
# synthetic dataset and rubrics, and the modules that validate them. Synthetic
# data only, a few MB; reports are not shipped (D73 uploads those). Built with
# the named context `benchmark` = evals/benchmark (docker-compose.yml and CI
# pass it): `docker build --build-context benchmark=evals/benchmark apps/api`.
# Kept out of evals/benchmark/dataset on purpose, so the staff benchmark page
# does not mistake this image for a checkout that can start runs (D65).
COPY --from=benchmark dataset/example/inputs ./benchmark_data/dataset/example/inputs
COPY --from=benchmark dataset/example/labels ./benchmark_data/dataset/example/labels
COPY --from=benchmark dataset/example/manifest.yaml ./benchmark_data/dataset/example/manifest.yaml
COPY --from=benchmark rubrics ./benchmark_data/rubrics
COPY --from=benchmark __init__.py labels.py rubric.py inputs.py ./evals/benchmark/
RUN touch ./evals/__init__.py

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src:/app \
    UPLOAD_DIR=/app/uploads \
    RECRUITER_AI_BENCHMARK_DATA_DIR=/app/benchmark_data

EXPOSE 8000

CMD ["uvicorn", "recruiter_ai.main:app", "--host", "0.0.0.0", "--port", "8000"]
