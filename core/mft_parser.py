"""MFT 扫描器 - 遍历 MFT 查找已删除和可恢复的文件。

支持三种模式:
  - NORMAL: 遍历 MFT 找标记为删除的记录
  - FORMATTED: 从旧 MFT 位置扫描, 或搜索 "FILE" 签名
  - RAW: 搜索 "FILE" 签名 (MFT 可能已被完全覆盖)
"""

import logging
import struct
import threading
from typing import Callable

from core.disk_access import ReadOnlyDiskReader
from core.ntfs_boot_sector import NTFSBootSector
from core.mft_entry import MFTEntry
from core.attributes import NonResidentAttribute
from core.models import RecoverableFile, FileTimestamps, ScanMode, DataRun

logger = logging.getLogger(__name__)

# 每 chunk 读取 1024 条记录 (约 1MB for 1024-byte records)
_CHUNK_RECORDS = 1024


class MFTScanner:
    """MFT 扫描器。"""

    def __init__(self, reader: ReadOnlyDiskReader, boot_sector: NTFSBootSector):
        self.reader = reader
        self.boot_sector = boot_sector
        self._mft_record_count: int | None = None

    def scan(
        self,
        mode: ScanMode = ScanMode.NORMAL,
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[RecoverableFile]:
        if cancel_event and cancel_event.is_set():
            return []

        if mode == ScanMode.NORMAL:
            return self._scan_normal(progress_callback, cancel_event)
        elif mode == ScanMode.FORMATTED:
            return self._scan_formatted(progress_callback, cancel_event)
        else:
            return self._scan_raw(progress_callback, cancel_event)

    def _get_mft_record_count(self) -> int:
        """获取 MFT 中的记录总数。"""
        if self._mft_record_count is not None:
            return self._mft_record_count

        mft_offset = self.boot_sector.mft_offset()
        record_size = self.boot_sector.mft_record_size

        data = self.reader.read_bytes(mft_offset, record_size)
        entry = MFTEntry.from_bytes(data, self.boot_sector.bytes_per_sector)

        if entry is not None and entry.has_data():
            for attr in entry._data_attrs:
                if isinstance(attr, NonResidentAttribute):
                    self._mft_record_count = attr.real_size // record_size
                    return self._mft_record_count

        # 估算: MFT 约占卷 12.5%
        self._mft_record_count = self.boot_sector.volume_size() // record_size // 8
        return self._mft_record_count

    def _scan_normal(
        self,
        progress_callback: Callable[[int, str], None] | None,
        cancel_event: threading.Event | None,
    ) -> list[RecoverableFile]:
        """正常模式: 批量读取 MFT 找已删除记录。"""
        record_count = self._get_mft_record_count()
        mft_offset = self.boot_sector.mft_offset()
        record_size = self.boot_sector.mft_record_size

        logger.info(
            "开始正常扫描: MFT offset=0x%X, record_size=%d, record_count=%d",
            mft_offset, record_size, record_count,
        )

        if record_size not in (512, 1024, 2048, 4096):
            logger.error("MFT 记录大小异常: %d 字节", record_size)
            return []

        results = []
        scanned = 0
        chunk_records = _CHUNK_RECORDS
        chunk_size = chunk_records * record_size

        for chunk_start in range(0, record_count, chunk_records):
            if cancel_event and cancel_event.is_set():
                logger.info("扫描被取消, 已扫描 %d 条记录", scanned)
                break

            if progress_callback:
                pct = int(chunk_start / record_count * 100)
                progress_callback(pct, f"扫描 MFT 记录 {chunk_start}/{record_count}...")

            count = min(chunk_records, record_count - chunk_start)
            offset = mft_offset + chunk_start * record_size
            blob = self.reader.read_bytes(offset, count * record_size)

            for i in range(count):
                record_idx = chunk_start + i
                start = i * record_size
                end = start + record_size
                data = blob[start:end]

                if data[:4] != b"FILE":
                    continue

                entry = MFTEntry.from_bytes(data, self.boot_sector.bytes_per_sector)
                if entry is None or entry.magic == "BAAD":
                    continue

                scanned += 1

                if entry.is_deleted and entry.has_data():
                    filename = entry.get_file_name()
                    file_size = entry.get_file_size()

                    if file_size == 0 and not entry.is_directory:
                        continue

                    probability = self._estimate_probability(entry)

                    results.append(RecoverableFile(
                        record_number=record_idx,
                        filename=filename or f"<未命名_#{record_idx}>",
                        original_path=self._build_path(entry, results),
                        file_size=file_size,
                        is_directory=entry.is_directory,
                        is_deleted=True,
                        recovery_probability=probability,
                        timestamps=entry.get_timestamps(),
                        parent_ref=entry.get_parent_ref(),
                        data_runs=entry.get_data_runs(),
                        is_resident=entry.is_resident(),
                        resident_data=entry.get_resident_data() if entry.is_resident() else None,
                    ))

        logger.info(
            "扫描完成: 扫描了 %d/%d 条记录, 发现 %d 个已删除文件",
            scanned, record_count, len(results),
        )

        if progress_callback:
            progress_callback(100, f"扫描完成, 发现 {len(results)} 个可恢复文件")

        return results

    def _scan_formatted(
        self,
        progress_callback: Callable[[int, str], None] | None,
        cancel_event: threading.Event | None,
    ) -> list[RecoverableFile]:
        results = self._scan_normal(progress_callback, cancel_event)
        if results:
            return results
        return self._scan_raw(progress_callback, cancel_event)

    def _scan_raw(
        self,
        progress_callback: Callable[[int, str], None] | None,
        cancel_event: threading.Event | None,
    ) -> list[RecoverableFile]:
        """原始扫描: 搜索 "FILE" 签名, 使用 bytes.find 加速。"""
        results = []
        record_size = self.boot_sector.mft_record_size
        mft_offset = self.boot_sector.mft_offset()
        volume_size = self.boot_sector.volume_size()
        chunk_size = 1024 * 1024

        scan_end = min(mft_offset + volume_size // 4, self.reader.get_disk_size())
        offset = mft_offset

        while offset < scan_end:
            if cancel_event and cancel_event.is_set():
                break

            if progress_callback:
                pct = int((offset - mft_offset) / max(scan_end - mft_offset, 1) * 100)
                progress_callback(pct, f"搜索文件记录... {pct}%")

            data = self.reader.read_bytes(offset, min(chunk_size + record_size, scan_end - offset))

            pos = 0
            while True:
                idx = data.find(b"FILE", pos, len(data) - 3)
                if idx == -1:
                    break

                record_data = data[idx:idx + record_size]
                if len(record_data) < record_size:
                    abs_offset = offset + idx
                    record_data = self.reader.read_bytes(abs_offset, record_size)

                entry = MFTEntry.from_bytes(record_data, self.boot_sector.bytes_per_sector)
                if entry and entry.has_data() and entry.get_file_size() > 0:
                    filename = entry.get_file_name()
                    file_size = entry.get_file_size()

                    results.append(RecoverableFile(
                        record_number=entry.record_number or len(results),
                        filename=filename or f"<签名恢复_#{len(results)}>",
                        original_path="",
                        file_size=file_size,
                        is_directory=entry.is_directory,
                        is_deleted=True,
                        recovery_probability=self._estimate_probability(entry) * 0.7,
                        timestamps=entry.get_timestamps(),
                        parent_ref=entry.get_parent_ref(),
                        data_runs=entry.get_data_runs(),
                        is_resident=entry.is_resident(),
                        resident_data=entry.get_resident_data() if entry.is_resident() else None,
                    ))

                pos = idx + record_size

            offset += chunk_size

        if progress_callback:
            progress_callback(100, f"扫描完成, 发现 {len(results)} 个可恢复文件")

        return results

    def _estimate_probability(self, entry: MFTEntry) -> float:
        if entry.is_resident():
            return 0.95

        data_runs = entry.get_data_runs()
        if not data_runs:
            return 0.1

        max_cluster = self.boot_sector.total_sectors // self.boot_sector.sectors_per_cluster
        for run in data_runs:
            if run.is_sparse:
                continue
            if run.lcn is not None and run.lcn + run.length > max_cluster:
                return 0.3

        return 0.8

    def _build_path(self, entry: MFTEntry, existing: list[RecoverableFile]) -> str:
        """构建文件的原始路径。"""
        parent_ref = entry.get_parent_ref()
        name = entry.get_file_name() or "???"

        if parent_ref <= 11 or parent_ref == 5:
            return name

        parent_found = None
        for f in existing:
            if f.record_number == parent_ref and f.is_directory:
                parent_found = f
                break

        if parent_found and parent_found.original_path:
            return f"{parent_found.original_path}\\{name}"
        return name
