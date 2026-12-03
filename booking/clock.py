"""统一 UTC 时钟；测试可替换此函数。"""

from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc)
