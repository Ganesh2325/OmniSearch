FROM python:3.12-slim
WORKDIR /app/backend
COPY backend/src ./src
COPY backend/config ./config
ENV PYTHONPATH=src PYTHONUNBUFFERED=1 OMNISEARCH_DB=/tmp/omnisearch/telemetry.sqlite3
RUN useradd --create-home app
USER app
EXPOSE 8000
CMD ["python", "-m", "omnisearch.web"]
