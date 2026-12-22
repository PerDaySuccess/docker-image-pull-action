# syntax=docker/dockerfile:1.7
FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ARG SAG2_REPOSITORY=https://github.com/Zleap-AI/SAG-Benchmark.git
ARG SAG2_REF=main
ARG RERANKER_REVISION=e61197ed45024b0ed8a2d74b80b4d909f1255473

ENV UV_LINK_MODE=copy \
    UV_CACHE_DIR=/root/.cache/uv \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    RERANKER_MODEL_PATH=/opt/models/qwen3-reranker-0.6b

RUN apt-get update && apt-get install -y --no-install-recommends \
      git build-essential ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt
RUN git clone --depth 1 --filter=blob:none --sparse --branch ${SAG2_REF} ${SAG2_REPOSITORY} /opt/SAG-Benchmark \
    && git -C /opt/SAG-Benchmark sparse-checkout set --no-cone sag2/pyproject.toml sag2/uv.lock sag2/README.md sag2/scripts/ \
    && mkdir -p /opt/sag2 \
    && cp -a /opt/SAG-Benchmark/sag2/scripts /opt/sag2/ \
    && cp /opt/SAG-Benchmark/sag2/pyproject.toml /opt/SAG-Benchmark/sag2/uv.lock /opt/SAG-Benchmark/sag2/README.md /opt/sag2/

WORKDIR /opt/sag2
RUN uv sync --frozen --no-dev \
    && uv pip install --python /opt/sag2/.venv/bin/python \
       --extra-index-url https://download.pytorch.org/whl/cpu torch==2.6.0+cpu \
    && uv pip install --python /opt/sag2/.venv/bin/python \
       transformers==4.57.3 safetensors==0.5.3 fastapi==0.115.12 uvicorn==0.34.2

# Override offline flags only for the build-time model download; runtime stays offline.
RUN HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 /opt/sag2/.venv/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3-Reranker-0.6B', revision='${RERANKER_REVISION}', local_dir='/opt/models/qwen3-reranker-0.6b')"

WORKDIR /opt/sag2-api
COPY app/ /opt/sag2-api/
RUN useradd --create-home --uid 10001 sag2 \
    && mkdir -p /data \
    && chown -R sag2:sag2 /data
USER sag2
# Compile the SQLite extension into the runtime user's cache, not root's cache.
RUN /opt/sag2/.venv/bin/python -c "import sys,sqlite3; sys.path.insert(0,'/opt/sag2/scripts'); from sag2_rank import load_rank_extension; db=sqlite3.connect(':memory:'); load_rank_extension(db); print('Runtime-user SAG2 extension OK')"

EXPOSE 8080
VOLUME ["/data"]
CMD ["/opt/sag2/.venv/bin/uvicorn", "main:app", "--app-dir", "/opt/sag2-api", "--host", "0.0.0.0", "--port", "8080"]
