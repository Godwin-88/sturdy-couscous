# ── Engine stage: build the Rust quant_engine wheel at a pinned commit ──────────
# Keep QUANT_ENGINE_REF identical in api/Dockerfile, agent/Dockerfile and
# .github/workflows/ci.yml (tests/test_quant_engine_pin.py enforces it).
FROM python:3.11-slim AS engine
ARG QUANT_ENGINE_REF=765494cde0e6a56d13d1d2f1b4fa791c126c43a5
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

# System dependencies for scipy/arch
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc g++ curl && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=engine /wheels /wheels
RUN pip install --no-cache-dir /wheels/quant_engine-*.whl && rm -rf /wheels

COPY . .

CMD ["python", "orchestrator.py"]
