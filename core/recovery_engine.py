"""恢复引擎 - 扫描与文件恢复的编排核心。

自动检测文件系统类型 (NTFS, FAT12/16/32, exFAT) 并委托给对应的扫描器。

安全设计:
- recover_files() 只写出到目标目录, 使用标准文件 I/O
- 校验输出目录必须在不同物理驱动器
- 源磁盘始终通过 ReadOnlyDiskReader 只读访问
"""

import logging
import os
import threading
from typing import Callable

from core.disk_access import ReadOnlyDiskReader, get_physical_disk_number_for_path
from core.file_carver import FileCarver
from core.models import (
    PartitionInfo, RecoverableFile, RecoveryResult,
    ScanMode,
)
from core.fs import BootSector, FileSystemScanner, FileSystemType
from core.fs.detector import detect_fs_type, create_boot_sector, create_scanner

logger = logging.getLogger(__name__)


class SafetyError(Exception):
    """安全校验失败。"""


class UnsupportedFileSystemError(Exception):
    """不支持的文件系统。"""


class RecoveryEngine:
    """恢复引擎 - 编排扫描和恢复操作。"""

    def __init__(self):
        self.reader: ReadOnlyDiskReader | None = None
        self.boot_sector: BootSector | None = None
        self.scanner: FileSystemScanner | None = None
        self.carver: FileCarver | None = None
        self.current_partition: PartitionInfo | None = None
        self.fs_type: str = ""
        self._source_disk: int | None = None  # 缓存源磁盘编号

    def open_drive(self, device_path: str) -> list[PartitionInfo]:
        """打开物理驱动器并返回分区列表。"""
        self.close()

        self.reader = ReadOnlyDiskReader(device_path)
        scanner = _PartitionScannerAdapter(self.reader)
        partitions = scanner.parse_partitions()
        return partitions

    def open_volume(self, device_path: str) -> BootSector:
        """直接打开逻辑卷, 自动检测文件系统类型。"""
        self.close()

        self.reader = ReadOnlyDiskReader(device_path)
        data = self.reader.read_bytes(0, 512)

        fs_type = detect_fs_type(data)
        if fs_type == FileSystemType.UNKNOWN:
            logger.error("无法识别文件系统: %s", device_path)
            raise UnsupportedFileSystemError(
                f"无法识别卷上的文件系统: {device_path}\n"
                f"支持的格式: NTFS, FAT12/16/32, exFAT"
            )

        bs = create_boot_sector(fs_type, data)
        if bs is None:
            raise UnsupportedFileSystemError(
                f"文件系统 {fs_type} 引导扇区解析失败: {device_path}"
            )

        scanner = create_scanner(fs_type, self.reader, bs)
        if scanner is None:
            raise UnsupportedFileSystemError(f"不支持文件系统类型: {fs_type}")

        self.boot_sector = bs
        self.scanner = scanner
        self.carver = FileCarver(self.reader)
        self.fs_type = fs_type
        self._source_disk = get_physical_disk_number_for_path(self.reader.device_path)

        logger.info(
            "已打开卷: %s, 文件系统=%s, 卷大小=%.1f GB",
            device_path, fs_type, bs.volume_size() / (1024**3),
        )
        return bs

    def select_partition(self, partition: PartitionInfo) -> BootSector:
        """选择分区, 自动检测文件系统类型。"""
        if self.reader is None:
            raise RuntimeError("请先调用 open_drive()")

        self.current_partition = partition
        offset = partition.start_lba * 512
        data = self.reader.read_bytes(offset, 512)

        fs_type = detect_fs_type(data)
        if fs_type == FileSystemType.UNKNOWN:
            raise UnsupportedFileSystemError(
                f"分区不是支持的文件系统: LBA={partition.start_lba}\n"
                f"支持的格式: NTFS, FAT12/16/32, exFAT"
            )

        bs = create_boot_sector(fs_type, data)
        if bs is None:
            raise UnsupportedFileSystemError(
                f"文件系统 {fs_type} 引导扇区解析失败"
            )

        scanner = create_scanner(fs_type, self.reader, bs)
        if scanner is None:
            raise UnsupportedFileSystemError(f"不支持文件系统类型: {fs_type}")

        self.boot_sector = bs
        self.scanner = scanner
        self.carver = FileCarver(self.reader)
        self.fs_type = fs_type
        self._source_disk = get_physical_disk_number_for_path(self.reader.device_path)

        logger.info(
            "已选择分区: LBA=%d, 文件系统=%s, 卷大小=%.1f GB",
            partition.start_lba, fs_type, bs.volume_size() / (1024**3),
        )

        # 更新分区的 fs_type
        partition.fs_type = fs_type

        return bs

    def scan(
        self,
        mode: ScanMode = ScanMode.NORMAL,
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[RecoverableFile]:
        """扫描可恢复文件。"""
        if self.scanner is None:
            raise RuntimeError("请先选择分区或打开卷")

        import time
        from utils.log_manager import log_scan_start, log_scan_complete
        t0 = time.monotonic()

        log_scan_start(self.fs_type, mode.value)

        try:
            results = self.scanner.scan(mode, progress_callback, cancel_event)

            # 原始模式或格式化模式: 还进行文件雕刻
            if mode in (ScanMode.RAW, ScanMode.FORMATTED) and self.carver and self.boot_sector:
                partition_start = 0
                if self.current_partition:
                    partition_start = self.current_partition.start_lba * 512
                partition_end = partition_start + self.boot_sector.volume_size()

                carved = self.carver.carve(
                    partition_start, partition_end,
                    progress_callback, cancel_event,
                )
                results.extend(carved)

            elapsed = time.monotonic() - t0
            log_scan_complete(self.fs_type, mode.value, len(results), elapsed)
            return results

        except Exception as e:
            elapsed = time.monotonic() - t0
            logger.error("扫描异常 (%.1f秒): %s", elapsed, e)
            raise

    def scan_lost_partitions(
        self,
        progress_callback: Callable[[int, str], None] | None = None,
    ) -> list[PartitionInfo]:
        """扫描丢失的分区。"""
        if self.reader is None:
            raise RuntimeError("请先调用 open_drive()")

        scanner = _PartitionScannerAdapter(self.reader)
        return scanner.scan_for_lost_partitions(progress_callback)

    def recover_files(
        self,
        files: list[RecoverableFile],
        output_dir: str,
        progress_callback: Callable[[int, str], None] | None = None,
    ) -> RecoveryResult:
        """恢复选定的文件。"""
        self._validate_output_dir(output_dir)
        logger.info("开始恢复 %d 个文件到 %s", len(files), output_dir)

        import time
        from utils.log_manager import log_recover_start, log_recover_complete
        t0 = time.monotonic()
        log_recover_start(len(files), output_dir)

        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as e:
            logger.error("无法创建输出目录 %s: %s", output_dir, e)
            raise

        result = RecoveryResult(
            total_files=len(files),
            recovered_files=0,
            failed_files=0,
        )

        for i, file in enumerate(files):
            try:
                if progress_callback:
                    pct = int((i + 1) / len(files) * 100)
                    progress_callback(pct, f"恢复: {file.display_name}")

                file_data = self._read_file_data(file)
                if file_data is None:
                    result.failed_files += 1
                    result.errors.append(f"无法读取数据: {file.display_name}")
                    logger.warning("无法读取文件数据: %s (fs=%s, cluster=%d)",
                                   file.display_name, file.fs_type, file.start_cluster)
                    continue

                out_path = self._build_output_path(file, output_dir)
                os.makedirs(os.path.dirname(out_path), exist_ok=True)

                with open(out_path, "wb") as f:
                    f.write(file_data)

                result.recovered_files += 1
                logger.info("恢复成功: %s -> %s", file.display_name, out_path)

            except Exception as e:
                result.failed_files += 1
                result.errors.append(f"恢复失败 {file.display_name}: {e}")
                logger.error("恢复失败: %s - %s", file.display_name, e)

        if progress_callback:
            progress_callback(100, "恢复完成")

        elapsed = time.monotonic() - t0
        log_recover_complete(result.total_files, result.recovered_files,
                             result.failed_files, elapsed, result.errors)
        return result

    def _validate_output_dir(self, output_dir: str):
        if self._source_disk is None:
            return

        target_disk = get_physical_disk_number_for_path(output_dir)

        logger.debug("安全校验: source_disk=%s, target_disk=%s", self._source_disk, target_disk)

        if target_disk is not None and self._source_disk == target_disk:
                raise SafetyError(
                    f"安全校验失败: 输出目录 ({output_dir}) 与源磁盘 "
                    f"(磁盘 {source_disk}) 在同一物理驱动器上。"
                    f"请选择不同磁盘上的目录作为恢复目标。"
                )

    def _read_file_data(self, file: RecoverableFile) -> bytes | None:
        """读取文件数据 — 委托给对应文件系统扫描器。"""
        # 雕刻文件: 使用数据运行或默认逻辑
        if file.carved:
            return self._read_carved_data(file)

        # 委托给文件系统扫描器
        if self.scanner is not None:
            return self.scanner.read_file_data(file)

        return None

    def _read_carved_data(self, file: RecoverableFile) -> bytes | None:
        """读取雕刻发现的数据。"""
        if file.is_resident and file.resident_data is not None:
            return file.resident_data
        if not file.data_runs:
            return None
        if self.boot_sector is None:
            return None

        cluster_size = self.boot_sector.cluster_size
        result = bytearray()
        for run in file.data_runs:
            if run.is_sparse or run.lcn is None:
                result.extend(b"\x00" * run.length * cluster_size)
                continue
            offset = run.lcn * cluster_size
            size = run.length * cluster_size
            result.extend(self.reader.read_bytes(offset, size))

        if file.file_size > 0 and len(result) > file.file_size:
            result = result[:file.file_size]
        return bytes(result)

    def _build_output_path(self, file: RecoverableFile, output_dir: str) -> str:
        if file.original_path and file.original_path != "???":
            # 清理 Windows 非法字符
            clean = file.original_path
            for ch in '<>:"|?*':
                clean = clean.replace(ch, "_")
            clean = clean.replace(":", "")
            return os.path.join(output_dir, clean)

        ext = os.path.splitext(file.filename)[1].lower() if file.filename else ""
        type_dir = ext[1:] if ext else "unknown"
        return os.path.join(output_dir, type_dir, file.filename or f"file_{file.record_number}")

    def close(self):
        if self.reader is not None:
            self.reader.close()
            self.reader = None
        self.boot_sector = None
        self.scanner = None
        self.carver = None
        self.current_partition = None
        self.fs_type = ""
        self._source_disk = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


# 延迟导入避免循环依赖
class _PartitionScannerAdapter:
    """适配器, 延迟导入 PartitionScanner。"""

    def __init__(self, reader: ReadOnlyDiskReader):
        from core.partition_scanner import PartitionScanner
        self._scanner = PartitionScanner(reader)

    def parse_partitions(self) -> list[PartitionInfo]:
        return self._scanner.parse_partitions()

    def scan_for_lost_partitions(self, progress_callback=None) -> list[PartitionInfo]:
        return self._scanner.scan_for_lost_partitions(progress_callback)
