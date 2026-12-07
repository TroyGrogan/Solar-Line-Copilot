# Build context is backend/ (see docker-compose.yml): the tables come from the shared db/schema.sql.
# The datasheet PDFs come from the repository's "Solar Datasheets" folder, a second build context.
FROM python:3.12-slim
WORKDIR /app/rag
COPY rag/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY db/schema.sql /app/db/schema.sql
COPY rag/rag ./rag
COPY rag/sources ./sources
COPY --from=datasheets . /app/datasheets
ENV DATASHEETS_DIR=/app/datasheets
CMD ["python", "-m", "rag.ingest"]
