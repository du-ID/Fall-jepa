"""应用配置（pydantic-settings）。所有配置经环境变量 / .env 注入，禁止硬编码密钥。"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Fall-JEPA Cloud"
    debug: bool = True
    # 本地默认 SQLite；生产切 PostgreSQL，见 .env.example
    database_url: str = "sqlite:///./falljepa.db"
    # 启动时自动执行 Alembic 迁移；多实例部署改为 false，并用一次性任务迁移
    migrate_on_start: bool = True
    # S0 预留：接真实 Redis 时启用
    redis_url: str | None = None
    # 通知派发跨实例锁的 TTL，需覆盖一轮派发（默认 20 条 × 服务商超时）
    dispatch_lock_ttl_seconds: int = 180

    # --- 认证 ---
    # 本地默认值仅供开发，生产必须通过环境变量注入强随机串
    jwt_secret: str = "dev-only-change-me-falljepa"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 7

    # --- 本地初始化 ---
    # 首次启动且用户表为空时创建演示账号（生产环境应关闭或改用运维脚本）
    bootstrap_demo_users: bool = True
    bootstrap_organization_id: str = "11111111-1111-1111-1111-111111111111"
    bootstrap_admin_password: str = "Admin@12345"
    ingest_auth_token: str | None = None
    # 告警超时升级后台扫描间隔（秒）；列表/详情读取也会触发一次扫描
    alarm_escalation_interval_seconds: int = 15

    # --- 风险历史与设备运行状态 ---
    # 抽样间隔（秒）：同一设备在该窗口内最多落一条，避免把每帧推理结果写库
    risk_sample_interval_seconds: int = 5
    runtime_sample_interval_seconds: int = 5
    # 历史采样保留天数与清理扫描间隔（秒）
    history_retention_days: int = 7
    history_cleanup_interval_seconds: int = 3600

    # --- 录像存储（本地目录模拟 OBS，上云后替换为真实对象存储） ---
    storage_dir: str = "storage"
    # 签名 URL 的 HMAC 密钥，生产必须通过环境变量注入强随机串
    storage_secret: str = "dev-only-change-me-storage"
    upload_url_ttl_seconds: int = 900
    playback_url_ttl_seconds: int = 300
    recording_max_bytes: int = 50 * 1024 * 1024
    # local：本地目录 + HMAC 签名；s3：OBS / MinIO 预签名直传
    storage_backend: str = "local"
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "cn-north-4"

    # --- 实时视频（Cloud 签发短期 token，Edge 供流、客户端直连） ---
    # Edge 供流地址；本地由 simulator/live_server.py 在 9100 端口模拟
    live_stream_base_url: str = "http://127.0.0.1:9100"
    # 预览 token 的 HMAC 密钥，生产必须通过环境变量注入强随机串，且与 Edge 一致
    live_secret: str = "dev-only-change-me-live"
    # 会话有效期（秒）：超时未接入或观看超时后自动置 TIMEOUT
    live_session_ttl_seconds: int = 120
    # 预览 token 有效期（秒）：略长于会话，避免起播瞬间过期
    live_token_ttl_seconds: int = 180
    # 后台超时扫描间隔（秒）
    live_session_sweep_seconds: int = 15

    # --- 通知与移动推送 ---
    # mock：本地回环的 Mock 推送服务（默认）；接入真实服务商时替换 provider 适配层
    push_provider: str = "mock"
    push_mock_url: str = "http://127.0.0.1:8000/api/v1/mock-push"
    # Mock 推送服务与云端之间的共享密钥（回执回调校验）
    push_secret: str = "dev-only-change-me-push"
    # 派发扫描间隔与失败重试策略
    push_dispatch_interval_seconds: int = 2
    push_max_attempts: int = 3
    push_retry_backoff_seconds: int = 5
    # Mock 服务商模拟「设备送达」的延迟（秒）
    push_mock_delivery_delay_seconds: int = 2
    # 免打扰时段按此本地时区判定（用户设置的是「几点到几点不推送」）
    push_timezone: str = "Asia/Shanghai"
    # Windows 未安装 tzdata 时 ZoneInfo 不可用，退回固定偏移（中国无夏令时）
    push_utc_offset_hours: int = 8

    # --- 华为云 SMN 消息通知（短信/邮件/语音，告警升级的兜底渠道）---
    # 与 App 推送互补：设备离线/App 未装/夜间告警时通过主题订阅触达值班人员
    smn_enabled: bool = False
    smn_topic_urn: str | None = None
    smn_region: str = "cn-north-4"
    # 留空时回退复用 OBS(S3) 的 AK/SK
    smn_access_key: str | None = None
    smn_secret_key: str | None = None

    # --- SMTP 邮件直发（163/QQ 授权码等；按用户邮箱精确发送，不受 FCM 限制）---
    # 未配置时 email_provider 走 dry-run：只记日志/落库，不真发
    email_enabled: bool = False
    smtp_host: str | None = None
    smtp_port: int = 465
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    smtp_from_name: str = "Fall-JEPA 监护"
    # 邮件告警重发：未处置告警每隔 N 秒重发一次，最多 M 次
    email_reminder_interval_seconds: int = 300
    email_reminder_max: int = 3

    # --- 华为 Push Kit（PUSH_PROVIDER=huawei 时启用） ---
    # 凭据来自华为 AppGallery Connect；留空则启动时不会尝试真实推送
    huawei_push_app_id: str | None = None
    huawei_push_app_secret: str | None = None
    huawei_push_auth_url: str = "https://oauth-login.cloud.huawei.com/oauth2/v3/token"
    huawei_push_api_base: str = "https://push-api.cloud.huawei.com"
    huawei_push_timeout_seconds: float = 5.0
    # 设备 Token 失效码，逗号分隔；命中后上层会标记 Token 为 INVALID
    huawei_push_invalid_codes: str = "80300001,80300007,80300008"

    # --- FCM（Firebase Cloud Messaging v1）---
    fcm_project_id: str | None = None
    fcm_client_email: str | None = None
    fcm_private_key: str | None = None
    fcm_auth_url: str = "https://oauth2.googleapis.com/token"
    fcm_api_base: str = "https://fcm.googleapis.com"
    fcm_timeout_seconds: float = 5.0

    # --- APNs（HTTP/2 + ES256 provider token）---
    apns_team_id: str | None = None
    apns_key_id: str | None = None
    apns_private_key: str | None = None
    apns_topic: str | None = None
    apns_base_url: str = "https://api.push.apple.com"
    apns_timeout_seconds: float = 5.0

    # --- MQTT 上行接入（IoTDA / Mosquitto）---
    # 未启用时保持 REST 摄入；启用后订阅 falljepa/v1/device/+/#
    mqtt_enabled: bool = False
    mqtt_host: str = "127.0.0.1"
    mqtt_port: int = 1883
    mqtt_username: str | None = None
    mqtt_password: str | None = None
    mqtt_client_id: str = "falljepa-cloud"
    mqtt_topic_prefix: str = "falljepa/v1/device"
    mqtt_tls: bool = False
    mqtt_qos: int = 1

    # --- 监控与保留期 ---
    # 为空时不暴露 /metrics；配置后需 X-Metrics-Token 或 ?token=
    metrics_token: str | None = None
    recording_retention_days: int = 30
    app_install_retention_days: int = 365

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )


settings = Settings()
