"""自动生成，勿手改。来源：common/contracts/json-schema/*.schema.json。"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal
from uuid import UUID

from .enums import AlarmStatus, CommandType, DeviceStatus, ExecutionResult, MessageType, RiskLevel
from pydantic import BaseModel, ConfigDict, Field


class MessageEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol_version: str = Field(pattern='^1\\.[0-9]+$')
    message_id: UUID
    message_type: MessageType
    device_id: UUID
    trace_id: UUID
    published_at: int = Field(ge=0)
    payload: dict[str, Any]


class AlarmCreatedPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alarm_id: UUID
    event_id: UUID | None = None
    # EVENT=事件触发；SUSTAINED_RISK=持续 N 秒高风险触发，无 event_id
    trigger_type: Literal['EVENT', 'SUSTAINED_RISK'] | None = None
    resident_id: UUID | None = None
    camera_id: UUID
    room_id: UUID | None = None
    organization_id: UUID | None = None
    risk: float = Field(ge=0, le=1)
    risk_level: RiskLevel
    alarm_status: AlarmStatus
    model_version: str | None = Field(default=None, pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    created_at: int = Field(ge=0)


class AlarmCreatedMessage(MessageEnvelope):
    message_type: Literal["ALARM_CREATED"]
    payload: AlarmCreatedPayload


class CommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # 命令唯一标识，重试时复用，设备侧据此幂等
    command_id: UUID
    command_type: CommandType
    # 按 command_type 定义的参数体，具体结构见对应文档
    parameters: dict[str, Any] | None = None
    issued_at: int = Field(ge=0)
    # 超过该时刻设备不得再执行
    expires_at: int = Field(ge=0)


class CommandMessage(MessageEnvelope):
    message_type: Literal["COMMAND"]
    payload: CommandPayload


class CommandResultPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID
    result: ExecutionResult
    error_code: str | None = Field(default=None, pattern='^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$')
    message: str | None = Field(default=None, max_length=512)
    finished_at: int = Field(ge=0)


class CommandResultMessage(MessageEnvelope):
    message_type: Literal["COMMAND_RESULT"]
    payload: CommandResultPayload


class DeviceStatusPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_status: DeviceStatus
    reason: str | None = Field(default=None, max_length=256)
    error_code: str | None = Field(default=None, pattern='^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$')
    reported_at: int = Field(ge=0)


class DeviceStatusMessage(MessageEnvelope):
    message_type: Literal["DEVICE_STATUS"]
    payload: DeviceStatusPayload


class EventCreatedPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    # 无法确认身份时允许缺省，由云端按房间关联补充
    resident_id: UUID | None = None
    camera_id: UUID
    room_id: UUID | None = None
    risk: float = Field(ge=0, le=1)
    risk_level: RiskLevel
    model_version: str = Field(pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    # 事件发生时间；云端另存 received_at
    created_at: int = Field(ge=0)
    # Edge 是否计划上传对应事件录像
    video_expected: bool | None = None


class EventCreatedMessage(MessageEnvelope):
    message_type: Literal["EVENT_CREATED"]
    payload: EventCreatedPayload


class HeartbeatPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_version: str | None = Field(default=None, pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    model_version: str | None = Field(default=None, pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    uptime_s: int | None = Field(default=None, ge=0)
    # 接入端运行形态：Edge 采集盒 / PC 客户端 / 移动端
    device_type: Literal['EDGE', 'PC', 'MOBILE'] | None = None
    # 操作系统或芯片平台，如 LINUX / WINDOWS / ANDROID
    platform: str | None = Field(default=None, max_length=32)


class HeartbeatMessage(MessageEnvelope):
    message_type: Literal["HEARTBEAT"]
    payload: HeartbeatPayload


class ModelUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deployment_id: UUID
    model_id: UUID
    model_version: str = Field(pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    # 短时有效的 OBS 预签名下载地址，禁止下发长期 AK/SK
    artifact_url: str
    # 小写十六进制 SHA256
    sha256: str = Field(pattern='^[a-f0-9]{64}$')
    size_bytes: int = Field(ge=1)
    min_edge_version: str | None = Field(default=None, pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    issued_at: int = Field(ge=0)
    expires_at: int = Field(ge=0)


class ModelUpdateMessage(MessageEnvelope):
    message_type: Literal["MODEL_UPDATE"]
    payload: ModelUpdatePayload


class RiskUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # 一台摄像头关联多人且无法确认身份时允许缺省
    resident_id: UUID | None = None
    camera_id: UUID
    room_id: UUID | None = None
    risk: float = Field(ge=0, le=1)
    risk_level: RiskLevel
    model_version: str = Field(pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    inferred_at: int = Field(ge=0)


class RiskUpdateMessage(MessageEnvelope):
    message_type: Literal["RISK_UPDATE"]
    payload: RiskUpdatePayload


class TelemetryPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fps: float | None = Field(default=None, ge=0)
    cpu_percent: float | None = Field(default=None, ge=0, le=100)
    gpu_percent: float | None = Field(default=None, ge=0, le=100)
    memory_percent: float | None = Field(default=None, ge=0, le=100)
    disk_free_mb: int | None = Field(default=None, ge=0)
    queue_depth: int | None = Field(default=None, ge=0)
    agent_version: str | None = Field(default=None, pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    model_version: str | None = Field(default=None, pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    inferred_at: int | None = Field(default=None, ge=0)


class TelemetryMessage(MessageEnvelope):
    message_type: Literal["TELEMETRY"]
    payload: TelemetryPayload


class UpdateResultPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deployment_id: UUID
    model_version: str = Field(pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    from_version: str | None = Field(default=None, pattern='^[0-9]+\\.[0-9]+\\.[0-9]+$')
    result: ExecutionResult
    # 如 OTA_HASH_MISMATCH / OTA_LOAD_FAILED / EDGE_GPU_OOM
    error_code: str | None = Field(default=None, pattern='^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$')
    message: str | None = Field(default=None, max_length=512)
    # 失败后是否已自动回滚到 from_version
    rolled_back: bool | None = None
    finished_at: int = Field(ge=0)


class UpdateResultMessage(MessageEnvelope):
    message_type: Literal["UPDATE_RESULT"]
    payload: UpdateResultPayload
