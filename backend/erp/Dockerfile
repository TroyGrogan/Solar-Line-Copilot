# Build context is backend/ (see docker-compose.yml): the sync uses the shared db/schema.sql.
# One image, two services: the mock ERP (default command) and the sync job (command: python -m erp.sync).
FROM python:3.12-slim
WORKDIR /app/erp
COPY erp/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY db/schema.sql /app/db/schema.sql
COPY erp/erp ./erp
CMD ["uvicorn", "--factory", "erp.mock:app", "--host", "0.0.0.0", "--port", "8100"]
