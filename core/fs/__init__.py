"""文件系统抽象层 - 支持多文件系统的统一接口。

每种文件系统 (NTFS, FAT12/16/32, exFAT) 都实现 BootSector 和 FileSystemScanner
两个抽象基类, 由 RecoveryEngine 通过 detector 自动选择正确的实现。
"""

from abc import ABC, abstractmethod
from typing import Callable

from core.models import RecoverableFile, ScanMode
from core.disk_access import ReadOnlyDiskReader


class FileSystemType:
    """文件系统类型常量。"""

    NTFS = "NTFS"
    FAT12 = "FAT12"
    FAT16 = "FAT16"
    FAT32 = "FAT32"
    EXFAT = "exFAT"
    UNKNOWN = "unknown"

    @classmethod
    def all(cls) -> list[str]:
        return [cls.NTFS, cls.FAT12, cls.FAT16, cls.FAT32, cls.EXFAT]

    @classmethod
    def is_fat(cls, fs_type: str) -> bool:
        return fs_type in (cls.FAT12, cls.FAT16, cls.FAT32)


class BootSector(ABC):
    """引导扇区抽象基类。

    所有文件系统的 BPB 解析结果都实现此接口, 提供通用的卷信息访问。
    """

    @property
    @abstractmethod
    def bytes_per_sector(self) -> int: ...

    @property
    @abstractmethod
    def sectors_per_cluster(self) -> int: ...

    @property
    @abstractmethod
    def cluster_size(self) -> int: ...

    @property
    @abstractmethod
    def total_sectors(self) -> int: ...

    @property
    @abstractmethod
    def volume_serial(self) -> int: ...

    @abstractmethod
    def volume_size(self) -> int:
        """卷的总大小 (字节)。"""
        ...

    @abstractmethod
    def fs_type(self) -> str:
        """返回 FileSystemType 常量。"""
        ...


class FileSystemScanner(ABC):
    """文件系统扫描器抽象基类。

    每种文件系统实现自己的扫描逻辑和数据读取逻辑。
    """

    def __init__(self, reader: ReadOnlyDiskReader, boot_sector: BootSector):
        self.reader = reader
        self.boot_sector = boot_sector

    @abstractmethod
    def scan(
        self,
        mode: ScanMode = ScanMode.NORMAL,
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: "threading.Event | None" = None,
    ) -> list[RecoverableFile]:
        """扫描可恢复文件。"""
        ...

    @abstractmethod
    def read_file_data(self, file: RecoverableFile) -> bytes | None:
        """读取文件数据 (按文件系统特有方式)。

        Returns:
            文件数据字节, 失败返回 None。
        """
        ...
