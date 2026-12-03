"""SMTP 邮件渠道（163/QQ 授权码等直发）。

定位：App 推送（FCM）在当前服务器不可用，邮件走普通 SMTP、不受该网络限制，
作为「按用户邮箱精确触达 + 可定时重发」的告警渠道。

设计：
- 未配置（EMAIL_ENABLED=false 或缺 SMTP 凭据）时走 dry-run，仅记日志，不真发；
- 投递失败只记 warning，绝不抛异常，不阻塞告警落库与主流程。
"""
import logging
import smtplib
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr

from .config import settings

logger = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(
        settings.email_enabled
        and settings.smtp_host
        and settings.smtp_user
        and settings.smtp_password
    )


def send(to, subject: str, body: str) -> bool:
    """发送纯文本邮件。to 可为字符串或列表；返回是否真实投递成功（dry-run 返回 False）。"""
    recipients = [to] if isinstance(to, str) else list(to or [])
    recipients = [str(r).strip() for r in recipients if r and "@" in str(r)]
    if not recipients:
        return False
    if not enabled():
        logger.info("[email dry-run] to=%s subject=%s body=%s", recipients, subject, body[:200])
        return False
    try:
        message = MIMEText(body, "plain", "utf-8")
        message["Subject"] = Header(subject, "utf-8")
        message["From"] = formataddr(
            (str(Header(settings.smtp_from_name, "utf-8")), settings.smtp_from or settings.smtp_user)
        )
        message["To"] = ", ".join(recipients)
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15) as server:
            server.login(settings.smtp_user, settings.smtp_password)
            server.sendmail(settings.smtp_from or settings.smtp_user, recipients, message.as_string())
        logger.info("email sent to=%s subject=%s", recipients, subject)
        return True
    except Exception as exc:  # noqa: BLE001 - 通知失败不得影响主流程
        logger.warning("email send failed to=%s: %s", recipients, exc)
        return False