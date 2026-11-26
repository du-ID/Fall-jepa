"""华为云 SMN 消息通知渠道。

定位：与 App 推送（Push Kit/FCM/APNs）互补的「兜底通道」。当设备离线、App 未安装、
或夜间告警需要叫醒值班人员时，通过 SMN 主题向订阅者（短信/邮件/语音）投递。

设计：
- 默认关闭（SMN_ENABLED=false），未配置时完全不加载华为云 SDK；
- 投递失败只记 warning，绝不抛异常，不阻塞告警落库与主流程；
- AK/SK 留空时回退使用 OBS(S3) 的凭据，减少重复配置。
"""
import logging

from .config import settings

logger = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(settings.smn_enabled and settings.smn_topic_urn)


def _client():
    from huaweicloudsdkcore.auth.credentials import BasicCredentials
    from huaweicloudsdksmn.v2 import SmnClient
    from huaweicloudsdksmn.v2.region.smn_region import SmnRegion

    access_key = settings.smn_access_key or settings.s3_access_key
    secret_key = settings.smn_secret_key or settings.s3_secret_key
    if not access_key or not secret_key:
        raise RuntimeError("SMN 未配置 AK/SK（且无 S3 凭据可复用）")
    return (
        SmnClient.new_builder()
        .with_credentials(BasicCredentials(access_key, secret_key))
        .with_region(SmnRegion.value_of(settings.smn_region))
        .build()
    )


def publish(subject: str, message: str) -> bool:
    """向主题投递一条消息。返回是否投递成功；任何异常都吞掉并记日志。"""
    if not enabled():
        return False
    try:
        from huaweicloudsdksmn.v2 import PublishMessageRequest, PublishMessageRequestBody

        request = PublishMessageRequest()
        request.topic_urn = settings.smn_topic_urn
        request.body = PublishMessageRequestBody(subject=subject, message=message)
        response = _client().publish_message(request)
        logger.info("SMN 投递成功 message_id=%s", getattr(response, "message_id", None))
        return True
    except Exception as exc:  # noqa: BLE001 - 通知失败不得影响主流程
        logger.warning("SMN 投递失败: %s", exc)
        return False