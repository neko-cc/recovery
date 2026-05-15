"""统一日志管理器 - 为用户诊断提供完整的运行日志。

功能:
- 记录启动环境 (OS, Python 版本, 管理员权限, 磁盘信息)
- 自动记录所有磁盘读取错误 (不再静默)
- 操作审计日志 (打开驱动器、扫描、恢复的完整记录)
- 会话摘要 (扫描了多少文件、恢复了多少、失败原因)
- 日志文件写入 %TEMP% 目录, 避免权限问题
- GUI 日志面板实时同步
- 异常时自动生成诊断摘要
"""

import logging
import os
import sys
import platform
import struct
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from typing import Callable


_LOG_FORMAT = "%(asctime)s [%(levelname)-5s] %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# 全局状态
_log_file: str = ""
_read_error_count = 0
_scan_count = 0
_recover_count = 0
_recover_success = 0
_recover_failed = 0
_gui_handler: logging.Handler | None = None


def get_log_file_path() -> str:
    """获取日志文件路径 (%TEMP%/DataRecovery/recovery.log)。"""
    temp = os.environ.get("TEMP", os.environ.get("TMP", os.path.expanduser("~")))
    log_dir = os.path.join(temp, "DataRecovery")
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, "recovery.log")


def setup_logging() -> str:
    """初始化日志系统。

    Returns:
        日志文件路径。
    """
    global _log_file

    _log_file = get_log_file_path()

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    # 控制台: INFO 及以上
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    console.setFormatter(formatter)
    root_logger.addHandler(console)

    # 文件: DEBUG 及以上, 自动轮转 (最大 10MB, 保留 3 个备份)
    file_handler = RotatingFileHandler(
        _log_file,
        maxBytes=10 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    # 安装全局异常钩子
    sys.excepthook = _global_exception_hook

    return _log_file


def log_startup_info():
    """记录启动环境信息。"""
    logger = logging.getLogger("startup")

    sep = "=" * 60
    logger.info(sep)
    logger.info("数据恢复工具启动")
    logger.info(sep)
    logger.info("时间: %s", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    logger.info("操作系统: %s %s (%s)", platform.system(), platform.release(), platform.machine())
    logger.info("平台版本: %s", platform.version())
    logger.info("Python: %s (%s)", sys.version, sys.executable)
    logger.info("架构: %s (%d-bit)", platform.machine(), struct.calcsize("P") * 8)

    # 管理员权限
    try:
        import ctypes
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        logger.info("管理员权限: %s", "是" if is_admin else "否")
    except Exception:
        logger.info("管理员权限: 未知")

    # 可用磁盘
    logger.info("可用磁盘:")
    try:
        import psutil
        for part in psutil.disk_partitions(all=True):
            try:
                usage = psutil.disk_usage(part.mountpoint)
                logger.info(
                    "  %s (%s) - %s, 总=%s, 可用=%s",
                    part.device, part.mountpoint, part.fstype,
                    _fmt_size(usage.total), _fmt_size(usage.free),
                )
            except (PermissionError, OSError):
                logger.info("  %s (%s) - %s", part.device, part.mountpoint, part.fstype)
    except Exception as e:
        logger.warning("无法枚举磁盘: %s", e)

    logger.info("日志文件: %s", _log_file)
    logger.info(sep)


def log_drive_opened(device_path: str, fs_type: str, volume_size: int):
    """记录打开驱动器事件。"""
    logger = logging.getLogger("operation")
    logger.info(
        "打开驱动器: %s, 文件系统=%s, 大小=%s",
        device_path, fs_type, _fmt_size(volume_size),
    )


def log_scan_start(fs_type: str, mode: str):
    """记录扫描开始。"""
    global _scan_count
    _scan_count += 1
    logger = logging.getLogger("operation")
    logger.info("开始扫描 #%d: FS=%s, 模式=%s", _scan_count, fs_type, mode)


def log_scan_complete(fs_type: str, mode: str, found: int, elapsed: float):
    """记录扫描完成。"""
    logger = logging.getLogger("operation")
    logger.info(
        "扫描完成 #%d: FS=%s, 模式=%s, 发现=%d 个文件, 耗时=%.1f秒",
        _scan_count, fs_type, mode, found, elapsed,
    )


def log_recover_start(file_count: int, output_dir: str):
    """记录恢复开始。"""
    global _recover_count
    _recover_count += 1
    logger = logging.getLogger("operation")
    logger.info("开始恢复 #%d: %d 个文件 -> %s", _recover_count, file_count, output_dir)


def log_recover_complete(total: int, success: int, failed: int, elapsed: float, errors: list[str]):
    """记录恢复完成。"""
    global _recover_success, _recover_failed
    _recover_success += success
    _recover_failed += failed
    logger = logging.getLogger("operation")
    logger.info(
        "恢复完成 #%d: 成功=%d, 失败=%d / 共%d, 耗时=%.1f秒",
        _recover_count, success, failed, total, elapsed,
    )
    if errors:
        logger.warning("恢复失败详情:")
        for err in errors[:10]:
            logger.warning("  - %s", err)
        if len(errors) > 10:
            logger.warning("  ... 还有 %d 个错误", len(errors) - 10)


def log_read_error(offset: int, length: int, error: str):
    """记录磁盘读取错误 (非静默)。"""
    global _read_error_count
    _read_error_count += 1
    logger = logging.getLogger("disk_io")
    if _read_error_count <= 50:
        logger.warning("磁盘读取错误 #%d: offset=0x%X, length=%d, 错误=%s",
                       _read_error_count, offset, length, error)
    elif _read_error_count == 51:
        logger.warning("磁盘读取错误过多, 后续错误不再逐条记录 (总计: %d)", _read_error_count)


def log_parse_error(module: str, detail: str):
    """记录解析错误 (BPB, MFT, FAT 目录等)。"""
    logger = logging.getLogger("parse")
    logger.warning("解析错误 [%s]: %s", module, detail)


def log_session_summary():
    """记录会话摘要。"""
    logger = logging.getLogger("session")
    sep = "-" * 60
    logger.info(sep)
    logger.info("会话摘要:")
    logger.info("  磁盘读取错误: %d 次", _read_error_count)
    logger.info("  扫描次数: %d", _scan_count)
    logger.info("  恢复次数: %d (成功=%d, 失败=%d)", _recover_count, _recover_success, _recover_failed)
    logger.info(sep)


def get_diagnostic_summary() -> str:
    """获取诊断摘要文本 (可复制给开发者)。"""
    lines = [
        "=" * 50,
        "数据恢复工具 - 诊断信息",
        "=" * 50,
        f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"操作系统: {platform.system()} {platform.release()} ({platform.machine()})",
        f"Python: {sys.version.split()[0]}",
        f"",
        f"--- 运行统计 ---",
        f"磁盘读取错误: {_read_error_count} 次",
        f"扫描次数: {_scan_count}",
        f"恢复: {_recover_count} 次 (成功={_recover_success}, 失败={_recover_failed})",
        f"",
        f"--- 日志文件 ---",
        f"路径: {_log_file}",
        f"",
    ]

    # 附加最后 50 行日志
    if _log_file and os.path.exists(_log_file):
        lines.append("--- 最近日志 ---")
        try:
            with open(_log_file, "r", encoding="utf-8", errors="replace") as f:
                all_lines = f.readlines()
                tail = all_lines[-50:] if len(all_lines) > 50 else all_lines
                for line in tail:
                    lines.append(line.rstrip())
        except Exception:
            lines.append("(无法读取日志文件)")

    return "\n".join(lines)


def register_gui_handler(callback: Callable[[str], None]):
    """注册 GUI 日志回调, 将 WARNING 及以上日志实时推送到界面。"""
    global _gui_handler

    if _gui_handler is not None:
        logging.getLogger().removeHandler(_gui_handler)

    _gui_handler = _GUIHandler(callback)
    _gui_handler.setLevel(logging.WARNING)
    _gui_handler.setFormatter(logging.Formatter("%(message)s"))
    logging.getLogger().addHandler(_gui_handler)


class _GUIHandler(logging.Handler):
    """将 WARNING 及以上日志推送到 GUI 面板。"""

    def __init__(self, callback: Callable[[str], None]):
        super().__init__()
        self._callback = callback

    def emit(self, record: logging.LogRecord):
        try:
            msg = self.format(record)
            prefix = ""
            if record.levelno >= logging.ERROR:
                prefix = "[错误] "
            elif record.levelno >= logging.WARNING:
                prefix = "[警告] "
            self._callback(f"{prefix}{msg}")
        except Exception:
            pass


def _global_exception_hook(exc_type, exc_val, exc_tb):
    """全局未捕获异常钩子。"""
    logger = logging.getLogger("crash")
    logger.critical("未捕获异常: %s: %s", exc_type.__name__, exc_val)

    import traceback
    tb_text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
    logger.critical("堆栈跟踪:\n%s", tb_text)

    log_session_summary()


def _fmt_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    elif size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    elif size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    else:
        return f"{size / (1024 * 1024 * 1024):.2f} GB"
