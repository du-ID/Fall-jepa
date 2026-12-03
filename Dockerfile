# Fall-JEPA 云端服务镜像
# 说明：
# 1) 固定 Python 3.12（代码未使用 3.13+ 语法，契约 SDK requires-python>=3.10）
# 2) 单进程启动：events_bus / 通知派发 / WebSocket 均为进程内实现，workers 必须为 1
# 3) 数据库与录像统一落到 /data，挂载卷即可持久化

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai \
    DATABASE_URL=sqlite:////data/falljepa.db \
    STORAGE_DIR=/data/storage

# tzdata：代码里 ZoneInfo("Asia/Shanghai") 需要时区数据库
RUN sed -i 's|deb.debian.org|mirrors.huaweicloud.com|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends tzdata ca-certificates \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

# 非 root 运行（用数字 UID，避免依赖 useradd 是否存在于精简镜像）
RUN mkdir -p /data/storage \
    && chown -R 10001:10001 /data

WORKDIR /app

# 先装依赖，利用 Docker 层缓存（改业务代码不重装依赖）
COPY common/sdk/python /app/common/sdk/python
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install -i https://mirrors.huaweicloud.com/repository/pypi/simple -r /app/backend/requirements.txt \
    && pip install -i https://mirrors.huaweicloud.com/repository/pypi/simple /app/common/sdk/python

COPY --chown=10001:10001 backend /app/backend

USER 10001:10001
WORKDIR /app/backend

EXPOSE 8000

# 不依赖 curl：health 端点返回 200 即视为健康
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)"]

# 单进程 + 不开启 reload；信任反代头（8000 仅绑定宿主机回环，公网入口是 nginx）
# 启动前执行迁移（MIGRATE_ON_START=false 时 migrate 会立即返回）；失败则不启动应用
CMD ["sh", "-c", "python -m app.migrate && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=* --log-level info"]