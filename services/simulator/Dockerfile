FROM ghcr.io/eclipse-sumo/sumo:1.28.0

ENV SUMO_HOME=/usr/share/sumo \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SIMULATOR_DATA_DIR=/data \
    SIMULATOR_OUTPUT_DIR=/data/outbox \
    SUMO_NET_FILE=/data/osm/region.net.xml

WORKDIR /app
COPY pyproject.toml ./
COPY simulator ./simulator
RUN pip3 install --no-cache-dir 'psycopg[binary]>=3.2,<4' 'pandas>=2.2,<3' 'pyarrow>=17,<24' 'boto3>=1.35,<2' && \
    useradd --create-home --uid 10001 simulator && \
    mkdir -p /data/osm /data/sumo /data/outbox && \
    chown -R simulator:simulator /app /data

USER 10001:10001
ENTRYPOINT ["python3", "-m", "simulator.cli"]
