"""A shared rate budget for the school's single account."""
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from redis.exceptions import RedisError

from ..redis import get_redis

SLOT_MS = 300
_query_wait = ContextVar("academic_query_queue_wait", default=2)


@contextmanager
def query_wait(seconds):
    token = _query_wait.set(seconds)
    try:
        yield
    finally:
        _query_wait.reset(token)


_lock = threading.Lock()
_next = 0.0


def acquire(deadline):
    global _next
    from .academic import AcademicError
    interactive = threading.current_thread().name == "AnyIO worker thread"
    deadline = min(deadline, time.monotonic() + _query_wait.get()) if interactive else deadline
    client = get_redis()
    if client is not None:
        while time.monotonic() < deadline:
            try:
                if client.set('xushi:academic:upstream-slot', uuid.uuid4().hex, nx=True, px=SLOT_MS):
                    return
            except RedisError as error:
                raise AcademicError('rate_limit_unavailable', '同步限流暂不可用，请稍后重试', 503) from error
            time.sleep(min(0.05, max(0, deadline-time.monotonic())))
    else:
        with _lock:
            wait = max(0, _next-time.monotonic())
            if time.monotonic()+wait < deadline:
                time.sleep(wait)
                _next = time.monotonic() + SLOT_MS / 1000
                return
    raise AcademicError('upstream_timeout', '学校查询排队超时，请稍后重试', 504)
