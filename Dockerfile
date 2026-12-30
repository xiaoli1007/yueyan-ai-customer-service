# Yueyan AI customer service —— 在线 Demo 镜像（Hugging Face Spaces / 本地 docker run 均可用）
# 默认跑演示模式：不调用 DeepSeek、不启用登录、每次启动重灌演示数据，0 模型费用。
# 如需真实模型/公网部署，请覆盖 DEMO_MODE / AUTH_ENABLED / SEED_DEMO_ON_START 等环境变量并加 HTTPS 反代。
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    DEMO_MODE=1 \
    AUTH_ENABLED=0 \
    DOUYIN_MODE=simulator \
    DOUYIN_SIMULATOR_ENABLED=1 \
    SEED_DEMO_ON_START=1

WORKDIR /app

COPY app ./app
COPY static ./static
COPY knowledge ./knowledge
COPY server.py ./server.py
COPY scripts/seed_demo.py ./scripts/seed_demo.py

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000
# 端口由环境变量 PORT 决定（本地默认 8000；Hugging Face Spaces 会注入 PORT=7860）。
CMD ["sh", "-c", "if [ \"$SEED_DEMO_ON_START\" = \"1\" ]; then python scripts/seed_demo.py --reset; fi; exec python server.py --host 0.0.0.0"]
