# ── Engine stage: build the Rust quant_engine wheel at a pinned commit ──────────
# Keep QUANT_ENGINE_REF identical in api/Dockerfile, agent/Dockerfile and
# .github/workflows/ci.yml (tests/test_quant_engine_pin.py enforces it).
FROM python:3.11-slim AS engine
ARG QUANT_ENGINE_REF=e6a240b852a123f16d2bd846605ab03c9b42e01d
RUN apt-get update && apt-get install -y --no-install-recommends curl git build-essential && \
    rm -rf /var/lib/apt/lists/* && \
    curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
ENV PATH="/root/.cargo/bin:${PATH}"
RUN pip install --no-cache-dir "maturin>=1.5,<2" && \
    git clone --filter=blob:none https://github.com/Godwin-88/psychic-invention /src && \
    cd /src && git checkout "$QUANT_ENGINE_REF" && \
    maturin build --release --out /wheels

FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends gcc curl && \
    rm -rf /var/lib/apt/lists/*

# Slow or flaky links: wait longer, retry, and resume a download that stalls midway
# (needs pip >= 25.1). The cache mount keeps finished wheels when a build fails, so
# the next run continues instead of starting over; it is not part of the image.
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10 PIP_RESUME_RETRIES=20
RUN --mount=type=cache,target=/root/.cache/pip pip install "pip>=25.1,<27"

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt
COPY --from=engine /wheels /wheels
# The commit it was built from: /health/ready compares the API's with the agent's.
COPY --from=engine /src/.git/HEAD /etc/quant_engine_ref
RUN pip install --no-cache-dir /wheels/quant_engine-*.whl && rm -rf /wheels

# The model that finds pages of theory by meaning; afterwards no question leaves the computer.
RUN --mount=type=cache,target=/tmp/theory python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/tmp/theory')" && \
    cp -rL /tmp/theory /opt/theory-model && chmod -R a+rX /opt/theory-model

COPY . .

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
