"""SMN 连通性验证：向指定主题投递一条测试消息。

在容器内运行（凭据复用 OBS 的 S3_ACCESS_KEY/S3_SECRET_KEY，或单独 SMN_*）：

    docker run --rm --user 0 --entrypoint sh \
      --env-file /opt/falljepa/backend/.env.docker \
      -v /opt/falljepa/verify-smn.py:/tmp/verify-smn.py:ro \
      falljepa-cloud:1.0.6 -c "pip install -q huaweicloudsdksmn && python /tmp/verify-smn.py"
"""
import os
import sys

from huaweicloudsdkcore.auth.credentials import BasicCredentials
from huaweicloudsdksmn.v2 import (
    PublishMessageRequest,
    PublishMessageRequestBody,
    SmnClient,
)
from huaweicloudsdksmn.v2.region.smn_region import SmnRegion

urn = os.environ["SMN_TOPIC_URN"]
region = os.environ.get("SMN_REGION", "cn-north-4")
ak = os.environ.get("SMN_ACCESS_KEY") or os.environ["S3_ACCESS_KEY"]
sk = os.environ.get("SMN_SECRET_KEY") or os.environ["S3_SECRET_KEY"]

print("topic =", urn)
print("region =", region)

try:
    client = (
        SmnClient.new_builder()
        .with_credentials(BasicCredentials(ak, sk))
        .with_region(SmnRegion.value_of(region))
        .build()
    )
    request = PublishMessageRequest()
    request.topic_urn = urn
    request.body = PublishMessageRequestBody(
        subject="Fall-JEPA 告警通道测试",
        message="这是一条 Fall-JEPA 告警通知链路测试消息，收到说明 SMN 已打通。",
    )
    response = client.publish_message(request)
    print("[OK] publish_message 返回:", response)
except Exception as exc:  # noqa: BLE001
    print("[FAIL]", type(exc).__name__, str(exc)[:500])
    sys.exit(1)

print("SMN_OK")