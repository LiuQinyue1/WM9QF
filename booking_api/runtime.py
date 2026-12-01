"""组合原有领域服务；Django 的 app 启动阶段不修改业务数据库。"""
from contextlib import contextmanager
from contextvars import ContextVar
import threading
import time

from django.conf import settings

from campus_booking.database import Database
from campus_booking.demo import seed_demo
from campus_booking.services import CampusService


class CampusRuntime:
    def __init__(self, database_path, demo=False, clock=None, policy=None):
        self.clock = clock or time.time
        self.db = Database(database_path)
        try:
            self.db.initialize()
            self.demo_mode = bool(demo and seed_demo(self.db, clock=self.clock, policy=policy))
            self.service = CampusService(self.db, clock=self.clock, policy=policy)
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()


_lock = threading.RLock()
_cached_runtime = None
_cached_key = None
_override = ContextVar("campus_runtime_override", default=None)


def get_runtime():
    """请求时才初始化；显式配置业务库默认不会写入演示数据。"""
    overridden = _override.get()
    if overridden is not None:
        return overridden
    global _cached_runtime, _cached_key
    key = (str(settings.CAMPUS_DATABASE_PATH), bool(settings.CAMPUS_DEMO))
    with _lock:
        if _cached_runtime is None or _cached_key != key:
            if _cached_runtime is not None:
                _cached_runtime.close()
            _cached_runtime = CampusRuntime(*key)
            _cached_key = key
        return _cached_runtime


def clear_runtime_cache():
    """供测试和明确的配置切换使用。"""
    global _cached_runtime, _cached_key
    with _lock:
        if _cached_runtime is not None:
            _cached_runtime.close()
        _cached_runtime = None
        _cached_key = None


@contextmanager
def override_runtime(runtime):
    """测试可注入独立临时业务库和时钟，不接触项目数据库。"""
    token = _override.set(runtime)
    try:
        yield runtime
    finally:
        _override.reset(token)
