FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SPARK_LOCAL_IP=127.0.0.1

RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless && \
    rm -rf /var/lib/apt/lists/* && \
    pip install --no-cache-dir pyspark==3.5.6 kafka-python==2.2.15 'psycopg[binary]>=3.2,<4' && \
    useradd --create-home --uid 10002 processor && \
    mkdir -p /checkpoints /publisher-state && chown -R processor:processor /checkpoints /publisher-state

WORKDIR /app
COPY processor.py publisher.py ./
USER 10002:10002
ENTRYPOINT ["python", "-m", "processor"]
