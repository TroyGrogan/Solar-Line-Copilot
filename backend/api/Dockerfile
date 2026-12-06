# Build context is backend/ (see docker-compose.yml): line data comes through the
# analytics package, which reads fault names from the simulator's register map;
# document search uses rag's ranking.
FROM python:3.12-slim
WORKDIR /app/api
COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY db/schema.sql /app/db/schema.sql
COPY simulator/sim /app/simulator/sim
COPY analytics/analytics /app/analytics/analytics
COPY rag/rag /app/rag/rag
COPY api/app ./app
ENV PYTHONPATH=/app/analytics:/app/simulator:/app/rag
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
