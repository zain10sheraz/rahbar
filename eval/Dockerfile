FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

RUN groupadd -g 10001 appuser && \
    useradd -u 10001 -g appuser -s /bin/sh -d /app appuser

RUN pip install --no-cache-dir \
    httpx \
    pyyaml \
    numpy \
    chromadb-client==1.0.12 \
    posthog==5.4.0

COPY eval/ ./eval/
COPY scripts/ ./scripts/

RUN chown -R appuser:appuser /app

USER appuser

ENTRYPOINT ["python", "-m", "eval.ragops.run_suite"]
CMD []
