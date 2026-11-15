"""自动生成，勿手改。来源：common/contracts/enums/enums.yaml。"""
from enum import Enum


class AlarmStatus(str, Enum):
    NEW = "NEW"
    ASSIGNED = "ASSIGNED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"


class CommandType(str, Enum):
    UPDATE_CONFIG = "UPDATE_CONFIG"
    RESTART_INFERENCE = "RESTART_INFERENCE"
    PING = "PING"


class DeviceStatus(str, Enum):
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    DEGRADED = "DEGRADED"
    ERROR = "ERROR"


class EventResult(str, Enum):
    CONFIRMED_FALL = "CONFIRMED_FALL"
    FALSE_ALARM = "FALSE_ALARM"
    NEAR_FALL = "NEAR_FALL"
    NO_PERSON = "NO_PERSON"
    DEVICE_ERROR = "DEVICE_ERROR"
    UNKNOWN = "UNKNOWN"


class ExecutionResult(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class LabelSource(str, Enum):
    FAMILY = "FAMILY"
    PROFESSIONAL = "PROFESSIONAL"
    SYSTEM = "SYSTEM"


class MessageType(str, Enum):
    HEARTBEAT = "HEARTBEAT"
    DEVICE_STATUS = "DEVICE_STATUS"
    TELEMETRY = "TELEMETRY"
    RISK_UPDATE = "RISK_UPDATE"
    EVENT_CREATED = "EVENT_CREATED"
    ALARM_CREATED = "ALARM_CREATED"
    COMMAND = "COMMAND"
    COMMAND_RESULT = "COMMAND_RESULT"
    MODEL_UPDATE = "MODEL_UPDATE"
    UPDATE_RESULT = "UPDATE_RESULT"


class ModelLifecycle(str, Enum):
    CANDIDATE = "CANDIDATE"
    VALIDATED = "VALIDATED"
    CANARY = "CANARY"
    PRODUCTION = "PRODUCTION"
    DEPRECATED = "DEPRECATED"


class NotificationStatus(str, Enum):
    QUEUED = "QUEUED"
    PROVIDER_ACCEPTED = "PROVIDER_ACCEPTED"
    DELIVERED = "DELIVERED"
    OPENED = "OPENED"
    FAILED = "FAILED"


class RiskLevel(str, Enum):
    SAFE = "SAFE"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    SENT = "SENT"
    IN_PROGRESS = "IN_PROGRESS"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    ROLLED_BACK = "ROLLED_BACK"


class UserRole(str, Enum):
    SYSTEM_ADMIN = "SYSTEM_ADMIN"
    ORGANIZATION_ADMIN = "ORGANIZATION_ADMIN"
    CARE_STAFF = "CARE_STAFF"
    FAMILY = "FAMILY"
    VIEWER = "VIEWER"


class VideoSessionStatus(str, Enum):
    REQUESTED = "REQUESTED"
    CONNECTING = "CONNECTING"
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"


class VideoStatus(str, Enum):
    PENDING_UPLOAD = "PENDING_UPLOAD"
    UPLOADED = "UPLOADED"
    FAILED = "FAILED"
    DELETED = "DELETED"
