"""ORM 模型。S0 覆盖设备、实时风险状态、事件、告警四张核心表。

UUID 统一以字符串存储（String(36)），兼容 SQLite / PostgreSQL，
跨端标识语义与契约一致（UUID）。
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), default="")
    organization_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    room_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    device_status: Mapped[str] = mapped_column(String(16), default="OFFLINE")
    # 逻辑删除标记：停用后列表默认隐藏，历史事件/告警/命令仍保留可追溯
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    agent_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 接入端类型由设备心跳上报（EDGE / PC / MOBILE），未上报前为 UNKNOWN
    device_type: Mapped[str] = mapped_column(String(16), default="UNKNOWN")
    platform: Mapped[str | None] = mapped_column(String(32), nullable=True)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 最近一次遥测的运行状态（列表/详情直接读取；历史采样见 DeviceRuntimeSample）
    cpu_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    gpu_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    memory_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    disk_free_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    queue_depth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runtime_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 摄像头通道（JSON 列表）；由设备登记/管理员维护，供值班台按房间展示
    cameras: Mapped[list | None] = mapped_column(JSON, nullable=True)
    edge_base_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RiskState(Base):
    """每设备一条最新风险状态（upsert）。S0 用数据库承载，后续接 Redis 缓存。"""

    __tablename__ = "risk_state"

    device_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    camera_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resident_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    risk: Mapped[float] = mapped_column(Float)
    risk_level: Mapped[str] = mapped_column(String(16))
    model_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    inferred_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RiskSample(Base):
    """风险历史采样（抽样落库，非每帧全量）。

    `inferred_at` 为设备推理时间（毫秒），用于曲线横轴与乱序判断；
    `received_at` 为云端接收时间，保留补传与延迟的可追溯性。
    """

    __tablename__ = "risk_samples"
    __table_args__ = (Index("ix_risk_samples_device_time", "device_id", "inferred_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(36))
    camera_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resident_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    risk: Mapped[float] = mapped_column(Float)
    risk_level: Mapped[str] = mapped_column(String(16))
    model_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    inferred_at: Mapped[int] = mapped_column(BigInteger)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DeviceRuntimeSample(Base):
    """设备运行状态采样（遥测历史），用于 CPU/GPU/内存/磁盘/队列趋势。"""

    __tablename__ = "device_runtime_samples"
    __table_args__ = (
        Index("ix_runtime_samples_device_time", "device_id", "reported_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(36))
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    cpu_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    gpu_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    memory_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    disk_free_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    queue_depth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Event(Base):
    """业务风险事件。event_id 唯一，重复上报幂等跳过，不重复建单。"""

    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    device_id: Mapped[str] = mapped_column(String(36))
    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    camera_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resident_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    room_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    risk: Mapped[float] = mapped_column(Float)
    risk_level: Mapped[str] = mapped_column(String(16))
    model_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # 事件发生时间（UTC 毫秒）
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)  # 云端接收时间
    # 人工处置结论（无告警的事件也可填写）
    result: Mapped[str | None] = mapped_column(String(16), nullable=True)
    feedback_notes: Mapped[str | None] = mapped_column(String(256), nullable=True)


class Recording(Base):
    """事件录像元数据。一个事件对应一段录像（event_id 唯一）。

    本地用目录 + HMAC 短期签名 URL 模拟 OBS：申请上传授权 -> 直传 -> 完成回调
    -> 签发播放地址。status 取值见契约 enums video_status：
    PENDING_UPLOAD / UPLOADED / FAILED / DELETED。
    """

    __tablename__ = "recordings"
    __table_args__ = (UniqueConstraint("event_id", name="uq_recording_event"),)

    recording_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    event_id: Mapped[str] = mapped_column(String(36), index=True)
    device_id: Mapped[str] = mapped_column(String(36), index=True)
    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    object_key: Mapped[str] = mapped_column(String(256))
    content_type: Mapped[str] = mapped_column(String(64), default="video/mp4")
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING_UPLOAD", index=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LiveSession(Base):
    """实时视频预览会话。

    数据面分离：云端只签发短期 HMAC token 并维护会话状态，视频流由 Edge 直供客户端。
    status 取值见契约 enums video_session_status：
    REQUESTED（已签发待接入）/ CONNECTING / ACTIVE（设备已确认）/ ENDED / FAILED / TIMEOUT。
    """

    __tablename__ = "live_sessions"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    device_id: Mapped[str] = mapped_column(String(36), index=True)
    # 多摄像头设备的通道：同一设备不同 camera 各自独立会话与录像；单通道/未指定为空
    camera_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    requester_user_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(16), default="REQUESTED", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 画质参数作为会话级设置写入签名 token，Edge 按此出图；多人观看共用同一路流
    width: Mapped[int] = mapped_column(Integer, default=640)
    height: Mapped[int] = mapped_column(Integer, default=360)
    fps: Mapped[int] = mapped_column(Integer, default=8)
    quality: Mapped[int] = mapped_column(Integer, default=70)
    # 录像留存：Edge 供流时同步录制，结束后回传状态、大小与时长
    recording_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    recording_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recording_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class LiveSessionViewer(Base):
    """实时预览观看者。

    同一设备共享一个会话与一路流，每个观看者一条记录；最后一人离开即结束会话，
    从而支持多人同时观看而不会互相顶掉。
    """

    __tablename__ = "live_session_viewers"
    __table_args__ = (UniqueConstraint("session_id", "user_id", name="uq_live_viewer"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Alarm(Base):
    """告警。一个事件最多一个告警（event_id 唯一约束）。状态机取值见契约 enums。"""

    __tablename__ = "alarms"
    __table_args__ = (UniqueConstraint("event_id", name="uq_alarm_event"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    alarm_id: Mapped[str] = mapped_column(String(36), unique=True, default=_uuid)
    event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    camera_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    trigger_type: Mapped[str] = mapped_column(String(16), default="EVENT", index=True)
    device_id: Mapped[str] = mapped_column(String(36))
    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    alarm_status: Mapped[str] = mapped_column(String(16), default="NEW")
    risk: Mapped[float] = mapped_column(Float)
    risk_level: Mapped[str] = mapped_column(String(16))
    assignee_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    result: Mapped[str | None] = mapped_column(String(32), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # 暂时无法处理：延后到期前暂停升级，状态机本身不新增状态
    deferred_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    defer_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AlarmAction(Base):
    """告警处置动作留痕，构成详情时间线。

    记录实际操作者而非当前 assignee：管理员指派他人时，动作归属管理员。
    时间线只追加不修改，保证处置过程可回溯。
    """

    __tablename__ = "alarm_actions"

    action_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    alarm_id: Mapped[str] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(32))  # CREATED / ASSIGNED / ACKNOWLEDGED / IN_PROGRESS / RESOLVED
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    detail: Mapped[str | None] = mapped_column(String(512), nullable=True)


class AlarmRule(Base):
    """告警规则与升级策略（按机构配置）。

    匹配口径：事件等级达到 risk_level 且风险值 >= min_risk 才创建告警；
    同设备在 cooldown_seconds 内重复触发只保留首条告警，抑制刷屏。
    超时升级：告警在 escalate_after_seconds 内仍未被确认（NEW/ASSIGNED），
    由升级扫描写入 ESCALATED 动作，升级到 escalate_to_role 指定角色。
    """

    __tablename__ = "alarm_rules"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_alarm_rule_org_name"),)

    rule_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(64))
    risk_level: Mapped[str] = mapped_column(String(16))  # WARNING / CRITICAL
    min_risk: Mapped[float] = mapped_column(Float, default=0.0)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=300)
    # 持续风险窗口：最近 N 秒采样均达到 min_risk 时创建无事件告警；None/0 关闭
    sustained_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sustained_min_hit_ratio: Mapped[float] = mapped_column(Float, default=1.0, server_default="1.0")
    escalate_after_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    escalate_to_role: Mapped[str] = mapped_column(String(32), default="ORGANIZATION_ADMIN")
    # 多级升级：[{after_seconds, target_role}]，为空时沿用上面的单级字段
    escalation_levels: Mapped[list | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Command(Base):
    """下行命令任务。云端发出命令不等于成功，必须等 COMMAND_RESULT 回执再推进状态。

    task_status 取值见契约 enums/task_status：PENDING / SENT / SUCCESS / FAILED / TIMEOUT。
    本地无 MQTT，Edge 通过轮询待执行命令列表模拟下行通道（见 routers/commands.py）。
    """

    __tablename__ = "commands"

    command_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    device_id: Mapped[str] = mapped_column(String(36), index=True)
    command_type: Mapped[str] = mapped_column(String(32))
    parameters: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    task_status: Mapped[str] = mapped_column(String(16), default="PENDING")
    result: Mapped[str | None] = mapped_column(String(16), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Model(Base):
    """模型版本元数据。文件存 OBS（本地仅保存地址与摘要），生命周期见契约 model_lifecycle。"""

    __tablename__ = "models"

    model_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    model_version: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    lifecycle: Mapped[str] = mapped_column(String(16), default="CANDIDATE")
    artifact_url: Mapped[str] = mapped_column(String(512))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    min_edge_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dataset_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Deployment(Base):
    """模型发布/回滚任务。发出任务不等于升级完成，状态由设备 UPDATE_RESULT 推进。"""

    __tablename__ = "deployments"

    deployment_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    model_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="DEPLOY")  # DEPLOY / ROLLBACK
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    canary_percent: Mapped[int] = mapped_column(Integer, default=100)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    requested_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DeploymentTask(Base):
    """逐设备升级任务：PENDING -> SENT -> SUCCESS / FAILED / TIMEOUT。"""

    __tablename__ = "deployment_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    deployment_id: Mapped[str] = mapped_column(String(36), index=True)
    device_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    from_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AppRelease(Base):
    """移动端 App 版本。平台 + 渠道内同一时刻最多一个 PUBLISHED。

    发布即「对外提供更新」，客户端通过 /app-updates/check 拉取；
    下线（WITHDRAWN）后不再下发，但历史版本保留可追溯。
    """

    __tablename__ = "app_releases"
    __table_args__ = (
        UniqueConstraint(
            "platform", "channel", "version", "build_number", name="uq_app_release_version"
        ),
        Index("ix_app_release_platform_status", "platform", "status"),
    )

    app_release_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    platform: Mapped[str] = mapped_column(String(16))  # ANDROID / IOS / HARMONYOS
    channel: Mapped[str] = mapped_column(String(16), default="STABLE")  # STABLE / BETA
    version: Mapped[str] = mapped_column(String(32))
    build_number: Mapped[int] = mapped_column(Integer, default=1)
    artifact_url: Mapped[str] = mapped_column(String(512))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    release_notes: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # 强制更新与最低支持版本：低于 min_supported_version 的客户端无论是否命中灰度都必须升级
    force_update: Mapped[bool] = mapped_column(Boolean, default=False)
    min_supported_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    min_os_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # DRAFT -> PUBLISHED -> WITHDRAWN
    status: Mapped[str] = mapped_column(String(16), default="DRAFT", index=True)
    rollout_percent: Mapped[int] = mapped_column(Integer, default=100)
    # 组织定向灰度：为空表示全组织；否则只有列表内组织可见
    target_organization_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # 定时扩量：start_at(UTC 毫秒) / increment_per_day / max_percent
    rollout_plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AppInstall(Base):
    """移动端安装台账：App 每次启动上报版本，用于更新覆盖率与灰度核对。

    以客户端生成的稳定 install_key 为唯一键，重装换 key 即视为新安装。
    """

    __tablename__ = "app_installs"
    __table_args__ = (
        UniqueConstraint("install_key", name="uq_app_install_key"),
        Index("ix_app_install_platform_version", "platform", "app_version"),
    )

    install_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    install_key: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    platform: Mapped[str] = mapped_column(String(16))
    channel: Mapped[str] = mapped_column(String(16), default="STABLE")
    app_version: Mapped[str] = mapped_column(String(32))
    build_number: Mapped[int] = mapped_column(Integer, default=0)
    os_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    device_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AppInstallDaily(Base):
    """安装上报的按天聚合（平台 + 版本 + 日期）。

    每次启动上报只做一次自增，避免明细无限膨胀；趋势查询直接读这张小表。
    日期用本地时区（`PUSH_TIMEZONE`）的 `YYYY-MM-DD`，与免打扰口径一致。
    """

    __tablename__ = "app_install_daily"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "platform",
            "channel",
            "app_version",
            "build_number",
            "stat_date",
            name="uq_app_install_daily",
        ),
        Index("ix_app_install_daily_date", "stat_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 归属组织用空串表示「无组织」，保证唯一约束在 SQLite 下也生效
    organization_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    platform: Mapped[str] = mapped_column(String(16))
    channel: Mapped[str] = mapped_column(String(16), default="STABLE")
    app_version: Mapped[str] = mapped_column(String(32))
    build_number: Mapped[int] = mapped_column(Integer, default=0)
    stat_date: Mapped[str] = mapped_column(String(10))
    # 当日上报过该版本的安装数（同一安装同一天只计一次）
    devices: Mapped[int] = mapped_column(Integer, default=0)


class User(Base):
    """平台用户。角色取值见契约 enums user_role；停用立即生效（每次请求回查）。"""

    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    display_name: Mapped[str] = mapped_column(String(64), default="")
    email: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(32))
    organization_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RefreshToken(Base):
    """Refresh Token 登记表，支持轮换与复用检测。

    刷新时旧记录置 revoked 并写入 replaced_by；若收到已 revoked 的 Token，
    说明发生复用，撤销该用户全部 Refresh Token。
    """

    __tablename__ = "refresh_tokens"

    jti: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    replaced_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RevokedToken(Base):
    """已注销的 Access Token（jti），用于登出后立刻失效。"""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(36), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    """操作留痕（权限第 ⑤ 层）。

    记录三类事件：认证行为、业务变更动作、被拒绝的访问。
    独立会话写入，保证主事务回滚时审计不丢失。
    """

    __tablename__ = "audit_logs"

    audit_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    resource_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result: Mapped[str] = mapped_column(String(16))  # SUCCESS / DENIED
    occurred_at: Mapped[int] = mapped_column(BigInteger, index=True)  # UTC 毫秒
    trace_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 请求端形态（console-pc / console-mobile / edge-agent），来自 X-Client-Type
    client_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Organization(Base):
    """机构主数据。组织边界决定用户、住户、设备与审计的可见范围。"""

    __tablename__ = "organizations"

    organization_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", index=True)  # ACTIVE / INACTIVE
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Room(Base):
    """房间主数据。住户档案的 room_id 指向这里，同组织内房间名唯一。"""

    __tablename__ = "rooms"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_room_org_name"),)

    room_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(64))
    floor_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", index=True)  # ACTIVE / INACTIVE
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class CareRelationship(Base):
    """家属与住户的照护关系。FAMILY 角色的数据可见范围完全由这张表决定。"""

    __tablename__ = "care_relationships"
    __table_args__ = (UniqueConstraint("user_id", "resident_id", name="uq_care_user_resident"),)

    relationship_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    resident_id: Mapped[str] = mapped_column(String(36), index=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    relation: Mapped[str] = mapped_column(String(16), default="FAMILY")
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")  # ACTIVE / REVOKED
    granted_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Resident(Base):
    """住户档案。事件、告警、照护关系中的 resident_id 均引用此表。

    不建外键：事件摄入来自边缘设备，先写入再校验，避免档案缺失阻塞上报。
    """

    __tablename__ = "residents"

    resident_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(64))
    gender: Mapped[str | None] = mapped_column(String(8), nullable=True)  # MALE / FEMALE / UNKNOWN
    birth_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    room_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    bed_no: Mapped[str | None] = mapped_column(String(16), nullable=True)
    care_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", index=True)  # ACTIVE / INACTIVE
    notes: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class FamilyApplication(Base):
    """家属开户申请。PENDING -> APPROVED（发激活码）-> ACTIVATED，或 REJECTED。"""

    __tablename__ = "family_applications"

    application_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    resident_id: Mapped[str] = mapped_column(String(36))
    applicant_name: Mapped[str] = mapped_column(String(64))
    phone: Mapped[str] = mapped_column(String(32), index=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    relation: Mapped[str] = mapped_column(String(16), default="FAMILY")
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    activation_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activation_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class InviteCode(Base):
    """家属邀请码。只存哈希，一次性使用，绑定组织与住户。"""

    __tablename__ = "invite_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    resident_id: Mapped[str] = mapped_column(String(36))
    relation: Mapped[str] = mapped_column(String(16), default="FAMILY")
    created_by: Mapped[str] = mapped_column(String(36))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PushToken(Base):
    """手机推送 Token 绑定。Token 会随重装/清数据变化，不能当作永久设备 ID。

    同一用户可绑定多台设备；Token 全局唯一，重新注册时刷新而不再新增。
    """

    __tablename__ = "push_tokens"

    token_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    token: Mapped[str] = mapped_column(String(256), unique=True, index=True)
    platform: Mapped[str] = mapped_column(String(16), default="ANDROID")  # ANDROID / IOS / HARMONYOS / WEB
    app_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", index=True)  # ACTIVE / REVOKED / INVALID
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Notification(Base):
    """通知（Outbox 模式）：业务事务内落库，后台任务再投递，失败可重试。

    发送状态严格区分服务商接受 / 设备送达 / 用户点击，业务确认仍记在告警处置动作里；
    `read_at` 是站内已读，与推送送达不是同一件事。
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_notification_user_dedupe"),
        Index("ix_notification_user_created", "user_id", "created_at"),
    )

    notification_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    # ALARM_CREATED / ALARM_ESCALATED / DEVICE_OFFLINE
    notification_type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16), default="WARNING")
    title: Mapped[str] = mapped_column(String(128))
    body: Mapped[str] = mapped_column(String(512), default="")
    alarm_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    device_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resident_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # 去重键：同一用户同一业务事件只产生一条通知
    dedupe_key: Mapped[str] = mapped_column(String(128))
    channel: Mapped[str] = mapped_column(String(16), default="PUSH")  # PUSH / INAPP
    # PENDING -> SENT -> ACCEPTED -> DELIVERED -> CLICKED；失败为 FAILED，无 Token 为 SKIPPED
    delivery_status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    push_token_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(String(256), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class NotificationDelivery(Base):
    """单设备投递记录：一条通知按当前 ACTIVE Token 扇出为多行。

    Notification 上的投递状态是这组投递的聚合结果；重试、服务商消息 ID、
    失败原因都落在投递行上，多设备之间互不影响（一台失败不拖累另一台）。
    """

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        # 同一通知同一 Token 只投递一次；重新绑定 Token 会产生新的投递行
        UniqueConstraint("notification_id", "token_id", name="uq_delivery_notification_token"),
        Index("ix_delivery_notification", "notification_id"),
        Index("ix_delivery_status_retry", "status", "next_retry_at"),
    )

    delivery_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    notification_id: Mapped[str] = mapped_column(String(36))
    token_id: Mapped[str] = mapped_column(String(36))
    # PENDING -> ACCEPTED -> DELIVERED；失败为 FAILED（next_retry_at 为空表示已耗尽）
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    # 回执按服务商消息 ID 反查投递行，必须全局唯一
    provider_message_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(String(256), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class NotificationPreference(Base):
    """通知偏好与免打扰：只影响推送，站内通知始终写入 `notifications`。

    免打扰用「本地时区小时区间」表达（默认 Asia/Shanghai），支持跨零点的区间
    （如 22 -> 7）；起止相同视为不启用。
    """

    __tablename__ = "notification_preferences"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    muted_types: Mapped[list] = mapped_column(JSON, default=list)
    muted_levels: Mapped[list] = mapped_column(JSON, default=list)
    quiet_start_hour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quiet_end_hour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

class Enrollment(Base):
    """设备/移动端一次性接入码。

    - code 仅存 SHA-256 摘要，明文只在签发时返回一次；
    - 状态机 PENDING -> REDEEMED / REVOKED / EXPIRED；
    - 兑换后 EDGE 关联 device_id，MOBILE 关联 user_id；
    - organization_id 决定数据范围，机构管理员只能管理本组织。
    """

    __tablename__ = "enrollments"

    enrollment_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    target: Mapped[str] = mapped_column(String(16))  # MOBILE / EDGE
    name: Mapped[str] = mapped_column(String(128), default="")
    role: Mapped[str | None] = mapped_column(String(32), nullable=True)  # MOBILE 授予角色
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    code_digest: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    device_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    expires_at: Mapped[int] = mapped_column(BigInteger)  # 毫秒
    created_at: Mapped[int] = mapped_column(BigInteger)  # 毫秒
    redeemed_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    revoked_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
