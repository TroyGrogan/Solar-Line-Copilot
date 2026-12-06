# Build context is backend/ (see docker-compose.yml): the collector reuses
# the simulator's register map and the shared db/schema.sql.
FROM python:3.12-slim
WORKDIR /app/collector
COPY collector/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY db/schema.sql /app/db/schema.sql
COPY simulator/sim /app/simulator/sim
COPY collector/collector ./collector
ENV PYTHONPATH=/app/simulator
CMD ["python", "-m", "collector.main"]
