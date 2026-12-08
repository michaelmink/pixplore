FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y build-essential && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Bake the BLIP2 weights into the image so cold starts skip the HuggingFace download.
ENV HF_HOME=/opt/hf
RUN uv run --no-sync python -c "from transformers import Blip2Processor, Blip2ForImageTextRetrieval as M; n='Salesforce/blip2-itm-vit-g'; Blip2Processor.from_pretrained(n); M.from_pretrained(n)" \
    && rm -rf /opt/hf/xet
ENV HF_HUB_OFFLINE=1

COPY . .

EXPOSE 8081

RUN uv run opentelemetry-bootstrap -a requirements | uv pip install -r -
CMD ["uv", "run", "opentelemetry-instrument", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8081"]
