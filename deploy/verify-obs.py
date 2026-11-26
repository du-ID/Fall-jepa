"""验证 OBS(S3) 连通性：列举桶、上传探针对象、回读校验、删除清理。

在部署目录执行（复用后端容器内的环境变量与依赖）：

    docker compose exec -T falljepa python /app/verify-obs.py
"""
import os
import sys
import uuid

import boto3
from botocore.config import Config

client = boto3.client(
    "s3",
    endpoint_url=os.environ["S3_ENDPOINT_URL"],
    aws_access_key_id=os.environ["S3_ACCESS_KEY"],
    aws_secret_access_key=os.environ["S3_SECRET_KEY"],
    region_name=os.environ["S3_REGION"],
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "virtual"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    ),
)
bucket = os.environ["S3_BUCKET"]
print("bucket =", bucket)
print("endpoint =", os.environ["S3_ENDPOINT_URL"])
print("region =", os.environ["S3_REGION"])

try:
    listed = client.list_objects_v2(Bucket=bucket, MaxKeys=3)
    print("[OK] list_objects_v2 HTTP", listed["ResponseMetadata"]["HTTPStatusCode"], "keys=", listed.get("KeyCount", 0))

    key = f"_healthcheck/{uuid.uuid4().hex}.txt"
    body = b"falljepa obs probe"
    client.put_object(Bucket=bucket, Key=key, Body=body)
    print("[OK] put_object:", key)

    fetched = client.get_object(Bucket=bucket, Key=key)["Body"].read()
    if fetched != body:
        print("[FAIL] 回读内容与写入不一致")
        sys.exit(1)
    print("[OK] get_object 往返一致")

    client.delete_object(Bucket=bucket, Key=key)
    print("[OK] delete_object 已清理")
except Exception as exc:  # noqa: BLE001
    print("[FAIL]", type(exc).__name__, str(exc)[:300])
    sys.exit(1)

print("OBS_OK")