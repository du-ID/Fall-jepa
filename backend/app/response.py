"""统一成功响应包装：{success:true, data, trace_id}。"""
from .trace import current_trace_id


def ok(data) -> dict:
    return {"success": True, "data": data, "trace_id": current_trace_id()}
