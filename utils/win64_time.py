"""Windows FILETIME 与 Python datetime 互转。"""

from datetime import datetime, timezone, timedelta

# FILETIME 纪元: 1601-01-01 00:00:00 UTC
_FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
_TICKS_PER_MICROSECOND = 10


def filetime_to_datetime(filetime: int) -> datetime | None:
    """将 Windows FILETIME (100纳秒单位, 从1601年起) 转为 datetime。

    Args:
        filetime: 64位无符号整数, 表示自 1601-01-01 以来的 100ns 周期数。

    Returns:
        对应的 UTC datetime, 如果值为 0 或无效则返回 None。
    """
    if filetime == 0 or filetime == 0xFFFFFFFFFFFFFFFF:
        return None
    try:
        microseconds = filetime // _TICKS_PER_MICROSECOND
        return _FILETIME_EPOCH + timedelta(microseconds=microseconds)
    except (OverflowError, OSError, ValueError):
        return None


def datetime_to_filetime(dt: datetime) -> int:
    """将 datetime 转为 Windows FILETIME。"""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = dt - _FILETIME_EPOCH
    return int(delta.total_seconds() * 1_000_000) * _TICKS_PER_MICROSECOND
