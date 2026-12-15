FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 MODEL_DIR=/models
WORKDIR /app
COPY pyproject.toml ./
COPY ml_service ./ml_service
RUN pip install --no-cache-dir . && \
    useradd --create-home --uid 10003 mlservice && \
    mkdir -p /models && chown -R mlservice:mlservice /app /models
USER 10003:10003
EXPOSE 8000
CMD ["uvicorn", "ml_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
