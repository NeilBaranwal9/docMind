FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/root/.cache/huggingface \
    FASTEMBED_CACHE_PATH=/root/.cache/fastembed

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libglib2.0-0 \
    libgl1 \
    libgomp1 \
    libsm6 \
    libxext6 \
    libxrender1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Cache dependency installation separately from application source edits
COPY pyproject.toml ./
RUN mkdir -p src/docmind_worker \
    && printf "" > src/docmind_worker/__init__.py \
    && pip install --upgrade pip \
    && pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.4.0,<3.0.0" "torchvision>=0.19.0,<1.0.0" \
    && pip install . \
    && rm -rf src

COPY src ./src
RUN pip install --no-deps .

EXPOSE 50051 8001

CMD ["python", "-m", "docmind_worker.main"]
