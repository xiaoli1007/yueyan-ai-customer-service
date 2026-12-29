# Local demo image. No authentication is built in; bind the host port to 127.0.0.1.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    DEMO_MODE=1

WORKDIR /app

COPY app ./app
COPY static ./static
COPY knowledge ./knowledge
COPY server.py ./server.py

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000
CMD ["python", "server.py", "--host", "0.0.0.0"]
