# Build context is the repo root (see docker-compose.yml).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 DATA_DIR=/data
WORKDIR /app

COPY stack/app/requirements.txt stack/app/requirements-dev.txt ./
RUN pip install -r requirements.txt -r requirements-dev.txt

COPY stack/app/ ./
COPY config/persona.example.yaml ./persona.example.yaml
RUN DATA_DIR=/tmp/testdata python -m pytest -q tests \
 && pip uninstall -y pytest && rm -rf tests /tmp/testdata \
 && useradd -m -u 10001 agent && mkdir -p /data && chown -R agent /app /data
USER agent

CMD ["python", "agent.py", "start"]
