# Yueyan AI customer service
# 容器内监听 0.0.0.0 以便 `docker run -p 127.0.0.1:8000:8000` 使用；
# 如需暴露到网络，必须在运行时提供 AUTH_ENABLED=1、管理员/坐席强密码与 AUTH_SECRET，
# 并在前面加 HTTPS 反向代理。仅本机演示请把宿主机端口发布到 127.0.0.1。
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8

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
HEALTHCHECK --interval=30s --timeout=4s --start-period=8s --retries=3 \
  CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status == 200 else 1)"
CMD ["python", "server.py", "--host", "0.0.0.0"]
