FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
# Railway sets PORT; Postgres comes from DATABASE_URL.
CMD ["sh", "-c", "uvicorn --factory convertiq.api:create_app --host 0.0.0.0 --port ${PORT:-8000}"]
