#!/bin/sh
# 本地构建镜像并推送到华为云 SWR，服务器从同区域内网拉取。
#
# 为什么这样做：目标机是 2C2G / 2Mbit，服务器本地 docker build 有 OOM 风险，
# 直接 scp 镜像又要吃满 2Mbit 上行；SWR 同区域内网拉取可以同时避开两者。
#
# 用法（在仓库任意目录执行）：
#   SWR_ORG=falljepa sh deploy/push-swr.sh
#   SWR_ORG=falljepa TAG=1.0.1 sh deploy/push-swr.sh
#
# 环境变量：
#   SWR_ORG        必填，SWR 组织名（控制台 → 容器镜像服务 → 组织管理）
#   SWR_REGION     默认 cn-north-4
#   IMAGE_NAME     默认 falljepa-cloud
#   TAG            默认 1.0.0
#   PLATFORM       默认 linux/amd64（服务器是 x86_64）
#   SWR_USER       可选，格式 cn-north-4@<AK>
#   SWR_PASSWORD   可选，与 SWR_USER 搭配的登录密钥
#
# 前置：SWR 控制台已创建组织，并在该组织下创建仓库 falljepa-cloud（私有）。
set -e

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

REGION="${SWR_REGION:-cn-north-4}"
ORG="${SWR_ORG:-}"
NAME="${IMAGE_NAME:-falljepa-cloud}"
TAG="${TAG:-1.0.0}"
PLATFORM="${PLATFORM:-linux/amd64}"
HOST="swr.${REGION}.myhuaweicloud.com"
IMAGE="${HOST}/${ORG}/${NAME}:${TAG}"

if [ -z "$ORG" ]; then
    echo "缺少 SWR_ORG：SWR_ORG=<组织名> sh deploy/push-swr.sh" >&2
    exit 1
fi

# 控制台给的是 "docker login -u <user> -p <token> <registry>"，整段复制时
# 常把仓库地址一起塞进密码；这里只保留第一个空格前的 token。
RAW_PASSWORD="${SWR_PASSWORD:-}"
SWR_PASSWORD=$(printf '%s' "$RAW_PASSWORD" | awk '{print $1}')
if [ "$SWR_PASSWORD" != "$RAW_PASSWORD" ]; then
    echo "提示：SWR_PASSWORD 含空格后的多余内容，已忽略，仅保留 token"
fi

if [ -n "${SWR_USER:-}" ] && [ -n "${SWR_PASSWORD:-}" ]; then
    echo "登录 SWR：$HOST"
    printf '%s' "$SWR_PASSWORD" | docker login -u "$SWR_USER" --password-stdin "$HOST"
else
    echo "未提供 SWR_USER / SWR_PASSWORD，假定已执行：docker login $HOST"
fi

echo "构建镜像：$IMAGE（platform=$PLATFORM）"
docker build --platform "$PLATFORM" -t "$IMAGE" .

echo "推送镜像：$IMAGE"
docker push "$IMAGE"

cat <<EOF

镜像已推送完成：$IMAGE

服务器侧（同区域 VPC 内，走内网，不占公网带宽）：
  1. 在 /opt/falljepa/.env 增加一行：
       FALLJEPA_IMAGE=$IMAGE
  2. 拉取并以镜像启动（不在服务器上构建）：
       cd /opt/falljepa
       docker compose pull falljepa
       docker compose -f docker-compose.yml -f docker-compose.ip.yml up -d --no-build

注意：FALLJEPA_IMAGE 只影响 falljepa 服务；nginx / certbot 仍从公网拉镜像，
如果服务器也无法访问 Docker Hub，需要额外配置镜像加速或把这些镜像一并同步到 SWR。
EOF