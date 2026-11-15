"""请求级 trace_id：同一次请求的响应体与审计记录共用同一 ID，便于串联排查。"""
import uuid
from contextvars import ContextVar

_trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)


def new_trace_id() -> str:
    trace_id = str(uuid.uuid4())
    _trace_id.set(trace_id)
    return trace_id


def current_trace_id() -> str:
    trace_id = _trace_id.get()
    if trace_id is None:
        trace_id = new_trace_id()
    return trace_id
