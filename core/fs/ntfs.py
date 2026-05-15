"""NTFS 文件系统适配器 - 包装现有 NTFS 解析代码, 实现 BootSector / FileSystemScanner 接口。

不重复实现解析逻辑, 仅做委托。
"""

import threading
import logging
from typing import Callable

from core.fs import BootSector, FileSystemScanner, FileSystemType
from core.disk_access import ReadOnlyDiskReader
from core.ntfs_boot_sector import NTFSBootSector
from core.mft_parser import MFTScanner
from core.models import RecoverableFile, ScanMode, DataRun

logger = logging.getLogger(__name__)


class NTFSBootSectorAdapter(BootSector):
    """NTFS 引导扇区适配器 - 包装 NTFSBootSector。"""

    def __init__(self, inner: NTFSBootSector):
        self._inner = inner

    @property
    def bytes_per_sector(self) -> int:
        return self._inner.bytes_per_sector

    @property
    def sectors_per_cluster(self) -> int:
        return self._inner.sectors_per_cluster

    @property
    def cluster_size(self) -> int:
        return self._inner.cluster_size

    @property
    def total_sectors(self) -> int:
        return self._inner.total_sectors

    @property
    def volume_serial(self) -> int:
        return self._inner.volume_serial

    def volume_size(self) -> int:
        return self._inner.volume_size()

    def fs_type(self) -> str:
        return FileSystemType.NTFS

    def mft_offset(self) -> int:
        return self._inner.mft_offset()

    @property
    def mft_record_size(self) -> int:
        return self._inner.mft_record_size

    @property
    def mft_cluster(self) -> int:
        return self._inner.mft_cluster

    @property
    def inner(self) -> NTFSBootSector:
        return self._inner

    @classmethod
    def from_bytes(cls, data: bytes) -> "NTFSBootSectorAdapter | None":
        bs = NTFSBootSector.from_bytes(data)
        if bs is None:
            return None
        return cls(bs)

    @classmethod
    def from_partition(cls, reader: ReadOnlyDiskReader, partition) -> "NTFSBootSectorAdapter | None":
        bs = NTFSBootSector.from_partition(reader, partition)
        if bs is None:
            return None
        return cls(bs)


class NTFSScanner(FileSystemScanner):
    """NTFS 扫描器 - 委托 MFTScanner。"""

    def __init__(self, reader: ReadOnlyDiskReader, boot_sector: NTFSBootSectorAdapter):
        super().__init__(reader, boot_sector)
        self._mft_scanner = MFTScanner(reader, boot_sector.inner)

    def scan(
        self,
        mode: ScanMode = ScanMode.NORMAL,
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[RecoverableFile]:
        results = self._mft_scanner.scan(mode, progress_callback, cancel_event)
        for f in results:
            f.fs_type = FileSystemType.NTFS
        return results

    def read_file_data(self, file: RecoverableFile) -> bytes | None:
        """读取 NTFS 文件数据 (驻留或非驻留)。"""
        if file.is_resident and file.resident_data is not None:
            return file.resident_data

        if not file.data_runs:
            return None

        bs = self.boot_sector
        assert isinstance(bs, NTFSBootSectorAdapter)
        cluster_size = bs.cluster_size
        result = bytearray()

        for run in file.data_runs:
            if run.is_sparse or run.lcn is None:
                result.extend(b"\x00" * run.length * cluster_size)
                continue

            offset = run.lcn * cluster_size
            size = run.length * cluster_size
            data = self.reader.read_bytes(offset, size)
            result.extend(data)

        if file.file_size > 0 and len(result) > file.file_size:
            result = result[:file.file_size]

        return bytes(result)
