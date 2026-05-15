"""只读磁盘访问层 - 基于 Win32 API。

安全设计: 本模块仅提供读取能力, 不暴露任何写入 API。
CreateFile 使用 GENERIC_READ, 类中没有 WriteFile 调用。
"""

import logging
from typing import Optional

import win32file
import win32con
import ctypes

from core.models import DiskGeometry

logger = logging.getLogger(__name__)

# 访问权限 - 仅读取
_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3
_FILE_BEGIN = 0

# IOCTL 控制码
_IOCTL_DISK_GET_DRIVE_GEOMETRY = 0x00070000
_IOCTL_DISK_GET_LENGTH_INFO = 0x00074060
_IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS = 0x00560000


class DiskReadError(Exception):
    """磁盘读取异常。"""


class ReadOnlyDiskReader:
    """只读磁盘读取器。

    安全保证:
    - 仅使用 GENERIC_READ 打开设备
    - 不提供任何写入方法
    - 使用共享模式打开, 不锁卷不独占
    """

    def __init__(self, device_path: str):
        """打开磁盘设备 (只读模式)。

        Args:
            device_path: 设备路径, 如 r"\\\\.\\PhysicalDrive0" 或 r"\\\\.\\C:"
        """
        self.device_path = device_path
        self._handle = None
        self._size: Optional[int] = None
        self._geometry: Optional[DiskGeometry] = None
        self._open()

    def _open(self):
        """以只读模式打开设备。"""
        try:
            self._handle = win32file.CreateFile(
                self.device_path,
                _GENERIC_READ,
                _FILE_SHARE_READ | _FILE_SHARE_WRITE,
                None,
                _OPEN_EXISTING,
                0,
                None,
            )
            if self._handle == win32file.INVALID_HANDLE_VALUE:
                raise DiskReadError(f"无法打开设备: {self.device_path}")
            logger.info("已打开设备: %s (只读)", self.device_path)
        except win32file.error as e:
            logger.error("打开设备失败: %s - %s", self.device_path, e)
            raise DiskReadError(
                f"打开设备失败 (可能需要管理员权限): {self.device_path} - {e}"
            ) from e

    def read_bytes(self, offset: int, length: int) -> bytes:
        """从指定偏移量读取字节。

        Args:
            offset: 字节偏移量
            length: 要读取的字节数

        Returns:
            读取到的字节数据。如果读取失败返回对应长度的零字节。
        """
        try:
            win32file.SetFilePointer(self._handle, offset, _FILE_BEGIN)
            _, data = win32file.ReadFile(self._handle, length)
            return data
        except win32file.error as e:
            from utils.log_manager import log_read_error
            log_read_error(offset, length, str(e))
            return b"\x00" * length

    def read_sectors(self, start_lba: int, count: int, bytes_per_sector: int = 512) -> bytes:
        """读取连续扇区。

        Args:
            start_lba: 起始逻辑块地址 (LBA)
            count: 扇区数
            bytes_per_sector: 每扇区字节数

        Returns:
            读取到的字节数据。
        """
        offset = start_lba * bytes_per_sector
        length = count * bytes_per_sector
        return self.read_bytes(offset, length)

    def get_disk_size(self) -> int:
        """获取磁盘/卷总大小 (字节)。"""
        if self._size is not None:
            return self._size

        try:
            out_buf = win32file.DeviceIoControl(
                self._handle,
                _IOCTL_DISK_GET_LENGTH_INFO,
                None,
                8,
            )
            self._size = int.from_bytes(out_buf, byteorder="little", signed=False)
        except win32file.error:
            # 备用方案: 使用 GetFileSizeEx
            try:
                size = win32file.GetFileSize(self._handle)
                self._size = size if size >= 0 else 0
            except win32file.error as e:
                logger.warning("获取磁盘大小失败: %s", e)
                self._size = 0

        return self._size

    def get_disk_geometry(self) -> Optional[DiskGeometry]:
        """获取磁盘几何信息。仅对物理驱动器有效。"""
        if self._geometry is not None:
            return self._geometry

        try:
            out_buf = win32file.DeviceIoControl(
                self._handle,
                _IOCTL_DISK_GET_DRIVE_GEOMETRY,
                None,
                32,
            )
            if len(out_buf) >= 24:
                self._geometry = DiskGeometry(
                    cylinders=int.from_bytes(out_buf[0:8], "little"),
                    tracks_per_cylinder=int.from_bytes(out_buf[8:12], "little"),
                    sectors_per_track=int.from_bytes(out_buf[12:16], "little"),
                    bytes_per_sector=int.from_bytes(out_buf[16:20], "little"),
                )
        except win32file.error as e:
            logger.debug("获取磁盘几何信息失败: %s", e)

        return self._geometry

    def close(self):
        """关闭设备句柄。"""
        if self._handle is not None:
            try:
                win32file.CloseHandle(self._handle)
            except win32file.error as e:
                logger.debug("关闭句柄失败: %s", e)
            self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def __del__(self):
        self.close()


def get_physical_disk_number_for_path(path: str) -> Optional[int]:
    """获取文件路径所在的物理磁盘编号。

    用于安全校验: 确保恢复输出不在源磁盘上。

    Args:
        path: 文件系统路径 (如 "C:\\Users\\" 或 "D:\\recovery\\")

    Returns:
        物理磁盘编号 (0, 1, 2, ...), 失败返回 None。
    """
    drive_letter = path[0].upper()
    volume_path = f"\\\\.\\{drive_letter}:"

    try:
        handle = win32file.CreateFile(
            volume_path,
            _GENERIC_READ,
            _FILE_SHARE_READ | _FILE_SHARE_WRITE,
            None,
            _OPEN_EXISTING,
            0,
            None,
        )
        try:
            out_buf = win32file.DeviceIoControl(
                handle,
                _IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS,
                None,
                512,
            )
            # DISK_EXTENT 结构: DiskNumber(4B) + StartingOffset(8B) + ExtentLength(8B)
            if len(out_buf) >= 4:
                num_extents = int.from_bytes(out_buf[0:4], "little")
                if num_extents > 0 and len(out_buf) >= 20:
                    disk_number = int.from_bytes(out_buf[4:8], "little")
                    return disk_number
        finally:
            win32file.CloseHandle(handle)
    except win32file.error as e:
        logger.debug("获取磁盘编号失败 for %s: %s", path, e)

    return None


def enumerate_physical_drives() -> list[str]:
    """枚举系统中所有物理驱动器路径。

    Returns:
        物理驱动器路径列表, 如 ["\\\\.\\PhysicalDrive0", ...]
    """
    drives = []
    for i in range(16):
        path = f"\\\\.\\PhysicalDrive{i}"
        try:
            handle = win32file.CreateFile(
                path,
                _GENERIC_READ,
                _FILE_SHARE_READ | _FILE_SHARE_WRITE,
                None,
                _OPEN_EXISTING,
                0,
                None,
            )
            win32file.CloseHandle(handle)
            drives.append(path)
        except win32file.error:
            logger.debug("物理驱动器枚举在 Drive%d 停止", i)
            break
    return drives


def enumerate_logical_volumes() -> list[dict]:
    """枚举所有逻辑卷。

    Returns:
        列表, 每项包含 path, letter, total_size, fs_type
    """
    import psutil

    volumes = []
    for part in psutil.disk_partitions(all=True):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            volumes.append({
                "path": f"\\\\.\\{part.device[:2]}",
                "letter": part.device[:2],
                "mountpoint": part.mountpoint,
                "total_size": usage.total,
                "fs_type": part.fstype,
            })
        except (PermissionError, OSError) as e:
            logger.debug("跳过卷 %s: %s", part.mountpoint, e)
            continue
    return volumes
