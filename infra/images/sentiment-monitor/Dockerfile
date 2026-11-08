# Monitoring probes (sentiment/monitoring/probe.py): quality CronJob and load
# generator. Build context: repository root (see infra/scripts/deploy-monitoring.sh).
FROM python:3.11-slim-bookworm

RUN useradd --create-home --uid 1000 app
WORKDIR /app
COPY infra/images/sentiment-monitor/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sentiment/__init__.py sentiment/config.py sentiment/text.py sentiment/
COPY sentiment/data/__init__.py sentiment/data/io.py sentiment/data/
COPY sentiment/monitoring/__init__.py sentiment/monitoring/probe.py sentiment/monitoring/

USER app
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "-m", "sentiment.monitoring.probe"]
