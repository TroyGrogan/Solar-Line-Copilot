# Build context is backend/ (see docker-compose.yml): fault names come from the
# simulator's register map, and the tables from the shared db/schema.sql.
FROM python:3.12-slim
WORKDIR /app/analytics
COPY analytics/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY db/schema.sql /app/db/schema.sql
COPY simulator/sim /app/simulator/sim
COPY analytics/analytics ./analytics
ENV PYTHONPATH=/app/simulator
CMD ["python", "-m", "analytics.main"]
