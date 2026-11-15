"""统一错误异常与响应处理。

REST 错误响应统一格式：{success:false, error:{code,message}, trace_id}。
业务代码抛出 AppError 返回带错误码的统一错误；FastAPI 内置异常在此兜底转换。
401/403/404 一律写入审计（权限模型 P-16：所有拒绝事件都要留痕）。
"""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .trace import current_trace_id

# 需要留痕的拒绝状态码
_AUDITED_STATUS = {401, 403, 404}

# 常见字段的中文名；未收录字段保留原始名，避免翻译不全时丢失定位信息
_FIELD_LABELS = {
    "username": "账号",
    "password": "密码",
    "display_name": "显示名称",
    "refresh_token": "刷新令牌",
    "name": "名称",
    "code": "编码",
    "organization_id": "机构",
    "room_id": "房间",
    "resident_id": "住户",
    "device_id": "设备",
    "event_id": "事件",
    "alarm_id": "告警",
    "rule_id": "规则",
    "user_id": "用户",
    "application_id": "申请",
    "risk": "风险值",
    "risk_level": "风险等级",
    "min_risk": "最小风险值",
    "cooldown_seconds": "重复冷却秒数",
    "escalate_after_seconds": "升级时限秒数",
    "escalate_to_role": "升级角色",
    "status": "状态",
    "role": "角色",
    "result": "处置结论",
    "notes": "备注",
    "floor_no": "楼层",
    "model_version": "模型版本",
    "artifact_url": "模型下载地址",
    "sha256": "模型摘要",
    "size_bytes": "模型大小",
    "min_edge_version": "最低 Edge 版本",
    "dataset_version": "数据集版本",
    "canary_percent": "灰度比例",
    "lifecycle": "生命周期",
    "metrics": "模型指标",
    "reason": "原因",
    "device_ids": "设备列表",
    "page": "页码",
    "page_size": "每页条数",
    "keyword": "关键字",
    "from": "开始时间",
    "to": "结束时间",
    "device_name": "设备名称",
    "device_status": "设备状态",
    "alarm_status": "告警状态",
    "assignee_user_id": "处理人",
    "invite_code": "邀请码",
    "activation_code": "激活码",
    "target_organization_id": "目标机构",
    "sort": "排序字段",
    "order": "排序方向",
    "gender": "性别",
    "birth_year": "出生年份",
    "bed_no": "床位号",
    "care_level": "照护等级",
    "relation": "亲属关系",
    "expires_in_days": "有效期天数",
    "is_active": "启用状态",
    "reason": "理由",
    "applicant_name": "申请人姓名",
    "phone": "手机号",
    "note": "说明",
    "message_type": "消息类型",
    "message_id": "消息编号",
    "sent_at": "发送时间",
    "command_type": "命令类型",
    "command_id": "命令编号",
    "parameters": "命令参数",
    "camera_id": "摄像头",
    "payload": "消息体",
    "protocol_version": "协议版本",
    "trace_id": "链路追踪编号",
    "published_at": "发布时间",
    "reported_at": "上报时间",
    "inferred_at": "推理时间",
    "finished_at": "完成时间",
    "issued_at": "下发时间",
    "expires_at": "失效时间",
    "model_version": "模型版本",
    "agent_version": "代理版本",
    "device_type": "接入类型",
    "platform": "平台",
    "uptime_s": "运行时长",
    "error_code": "错误码",
    "video_expected": "期望录像",
    "content_type": "内容类型",
    "size_bytes": "文件大小",
    "duration_ms": "录像时长",
    "sha256": "文件摘要",
}


def _loc_parts(loc: tuple) -> list[str]:
    return [
        str(part)
        for part in loc
        if part not in {"body", "query", "path", "header", "cookie"}
    ]


def _loc_label(parts: list[str]) -> str:
    labelled: list[str] = []
    for part in parts:
        if part.isdigit():
            if labelled:
                labelled[-1] = f"{labelled[-1]}[{part}]"
            else:
                labelled.append(part)
        else:
            labelled.append(_FIELD_LABELS.get(part, part))
    return ".".join(labelled)


def _number(value: object) -> str:
    """1.0 -> 1，避免提示里出现多余的小数位。"""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _format_validation_error(error: dict) -> str:
    """把 Pydantic 错误转成中文提示，不直接暴露英文 msg 与内部结构。"""
    parts = _loc_parts(error.get("loc", ()))
    label = _loc_label(parts)
    error_type = error.get("type", "")
    ctx = error.get("ctx") or {}

    if not parts:
        return "请求体不能为空" if error_type == "missing" else "请求参数不合法"
    if error_type == "missing":
        return f"「{label}」为必填项"
    if error_type == "extra_forbidden":
        return f"不支持的字段「{label}」"
    if error_type == "string_too_short":
        return f"「{label}」长度不足，至少 {ctx.get('min_length')} 个字符"
    if error_type == "string_too_long":
        return f"「{label}」长度超限，最多 {ctx.get('max_length')} 个字符"
    if error_type == "string_type":
        return f"「{label}」需为文本"
    if error_type == "string_pattern_mismatch":
        return f"「{label}」格式不正确"
    if error_type in {"int_parsing", "int_type"}:
        return f"「{label}」需为整数"
    if error_type in {"float_parsing", "float_type", "decimal_parsing"}:
        return f"「{label}」需为数字"
    if error_type == "bool_parsing":
        return f"「{label}」需为布尔值"
    if error_type == "less_than_equal":
        return f"「{label}」不能大于 {_number(ctx.get('le'))}"
    if error_type == "greater_than_equal":
        return f"「{label}」不能小于 {_number(ctx.get('ge'))}"
    if error_type == "less_than":
        return f"「{label}」需小于 {_number(ctx.get('lt'))}"
    if error_type == "greater_than":
        return f"「{label}」需大于 {_number(ctx.get('gt'))}"
    if error_type in {"literal_error", "enum"}:
        expected = ctx.get("expected")
        suffix = f"，可选值：{expected}" if expected else ""
        return f"「{label}」取值不合法{suffix}"
    if error_type == "uuid_parsing":
        return f"「{label}」需为合法 UUID"
    if error_type == "json_invalid":
        return "请求体不是合法 JSON"
    if error_type in {"dict_type", "model_attributes_type"}:
        return "请求体格式不正确，需为 JSON 对象"
    if error_type == "value_error":
        message = str(error.get("msg", "")).removeprefix("Value error, ").strip()
        return f"「{label}」{message}" if message else f"「{label}」取值不合法"
    return f"「{label}」参数不合法"


def validation_message(errors: list[dict]) -> str:
    messages: list[str] = []
    for error in errors:
        message = _format_validation_error(error)
        if message not in messages:
            messages.append(message)
    if not messages:
        return "请求参数不合法"
    if len(messages) > 3:
        return "；".join(messages[:3]) + " 等"
    return "；".join(messages)


class AppError(Exception):
    """业务错误：status_code + 错误码 + 人类可读消息。"""

    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def _error_body(code: str, message: str) -> dict:
    return {
        "success": False,
        "error": {"code": code, "message": message},
        "trace_id": current_trace_id(),
    }


def _audit_denied(request: Request, code: str, status_code: int) -> None:
    if status_code not in _AUDITED_STATUS:
        return
    # 局部导入，避免 errors <-> audit 的循环依赖
    from .audit import record_denied

    record_denied(request, code, status_code)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        _audit_denied(request, exc.code, exc.status_code)
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc.code, exc.message),
        )

    @app.exception_handler(RequestValidationError)
    async def _request_validation(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content=_error_body("COMMON_VALIDATION_FAILED", validation_message(exc.errors())),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        _audit_denied(request, "COMMON_ERROR", exc.status_code)
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body("COMMON_ERROR", str(exc.detail)),
        )
