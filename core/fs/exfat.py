"""exFAT 文件系统实现。

exFAT 与 FAT 系列有根本区别:
- 引导扇区布局不同 (使用 shift 字段而非绝对值)
- 目录项使用 entry set 格式 (File + Stream + Name)
- 支持 NoFatChain 优化 (连续簇无需 FAT 表)
"""

import logging
import struct
import threading
from typing import Callable
from datetime import datetime

from core.fs import BootSector, FileSystemScanner, FileSystemType
from core.disk_access import ReadOnlyDiskReader
from core.models import RecoverableFile, FileTimestamps, ScanMode

logger = logging.getLogger(__name__)

# exFAT 目录项类型
_ENTRY_FILE = 0x85
_ENTRY_FILE_DELETED = 0x05
_ENTRY_STREAM = 0xC0
_ENTRY_STREAM_DELETED = 0x40
_ENTRY_FILENAME = 0xC1
_ENTRY_FILENAME_DELETED = 0x41
_ENTRY_BITMAP = 0x81
_ENTRY_UPCASE = 0x82
_ENTRY_LABEL = 0x83

# NoFatChain 标志
_FLAG_NO_FAT_CHAIN = 0x02

# exFAT 时间戳: 10ms 单位, 从 1980-01-01 00:00:00 起
_EXFAT_EPOCH = datetime(1980, 1, 1)


class ExFATBootSector(BootSector):
    """exFAT 引导扇区解析器。"""

    def __init__(
        self,
        bytes_per_sector_shift: int,
        sectors_per_cluster_shift: int,
        partition_offset: int,
        volume_length: int,
        fat_offset: int,
        fat_length: int,
        cluster_heap_offset: int,
        cluster_count: int,
        root_dir_cluster: int,
        volume_serial: int,
        num_fats: int = 1,
    ):
        self.bytes_per_sector_shift = bytes_per_sector_shift
        self.sectors_per_cluster_shift = sectors_per_cluster_shift
        self.partition_offset = partition_offset
        self._volume_length = volume_length
        self.fat_offset = fat_offset
        self.fat_length = fat_length
        self.cluster_heap_offset = cluster_heap_offset
        self._cluster_count = cluster_count
        self.root_dir_cluster = root_dir_cluster
        self._volume_serial = volume_serial
        self.num_fats = num_fats

    @property
    def bytes_per_sector(self) -> int:
        return 1 << self.bytes_per_sector_shift

    @property
    def sectors_per_cluster(self) -> int:
        return 1 << self.sectors_per_cluster_shift

    @property
    def cluster_size(self) -> int:
        return self.bytes_per_sector * self.sectors_per_cluster

    @property
    def total_sectors(self) -> int:
        return self._volume_length

    @property
    def volume_serial(self) -> int:
        return self._volume_serial

    def volume_size(self) -> int:
        return self._volume_length * self.bytes_per_sector

    def fs_type(self) -> str:
        return FileSystemType.EXFAT

    @property
    def cluster_count(self) -> int:
        return self._cluster_count

    def fat_table_offset(self) -> int:
        """FAT 表字节偏移。"""
        return self.fat_offset * self.bytes_per_sector

    def cluster_to_offset(self, cluster: int) -> int:
        """簇号转字节偏移 (exFAT 簇从 2 开始)。"""
        return (self.cluster_heap_offset + (cluster - 2) * self.sectors_per_cluster) * self.bytes_per_sector

    @classmethod
    def from_bytes(cls, data: bytes) -> "ExFATBootSector | None":
        logger = logging.getLogger(__name__)

        if len(data) < 512:
            logger.warning("exFAT 引导扇区数据不足: %d 字节", len(data))
            return None

        # 引导扇区前 32 字节 hex 摘要, 用于远程诊断
        _hex_head = data[:32].hex()

        # exFAT 签名检查
        oem = data[0x03:0x0B]
        if oem != b"EXFAT   ":
            logger.warning("exFAT OEM 不匹配: %s (head=%s)", oem, _hex_head)
            return None
        if data[0x0B] != 0 or data[0x0C] != 0:
            logger.warning("exFAT MustBeZero 不为 0: 0x0B=%02X 0x0C=%02X (head=%s)",
                           data[0x0B], data[0x0C], _hex_head)
            return None

        sig = struct.unpack_from("<H", data, 0x1FE)[0]
        if sig != 0x55AA:
            logger.warning("exFAT 引导签名不匹配: 0x%04X (head=%s)", sig, _hex_head)
            return None

        try:
            bps_shift = data[0x6C]
            spc_shift = data[0x6D]
            num_fats = data[0x6E]

            if bps_shift < 9 or bps_shift > 12:
                logger.warning("exFAT bytes_per_sector_shift 超范围: %d (合法 9-12, head=%s)",
                               bps_shift, _hex_head)
                return None
            if spc_shift > 25 - bps_shift:
                logger.warning("exFAT sectors_per_cluster_shift 超限: %d > %d (head=%s)",
                               spc_shift, 25 - bps_shift, _hex_head)
                return None

            partition_offset = struct.unpack_from("<Q", data, 0x40)[0]
            volume_length = struct.unpack_from("<Q", data, 0x48)[0]
            fat_offset = struct.unpack_from("<I", data, 0x50)[0]
            fat_length = struct.unpack_from("<I", data, 0x54)[0]
            cluster_heap_offset = struct.unpack_from("<I", data, 0x58)[0]
            cluster_count = struct.unpack_from("<I", data, 0x5C)[0]
            root_dir_cluster = struct.unpack_from("<I", data, 0x60)[0]
            volume_serial = struct.unpack_from("<I", data, 0x64)[0]

            if volume_length == 0 or cluster_count == 0:
                logger.warning("exFAT volume_length=%d cluster_count=%d (head=%s)",
                               volume_length, cluster_count, _hex_head)
                return None

            return cls(
                bytes_per_sector_shift=bps_shift,
                sectors_per_cluster_shift=spc_shift,
                partition_offset=partition_offset,
                volume_length=volume_length,
                fat_offset=fat_offset,
                fat_length=fat_length,
                cluster_heap_offset=cluster_heap_offset,
                cluster_count=cluster_count,
                root_dir_cluster=root_dir_cluster,
                volume_serial=volume_serial,
                num_fats=num_fats,
            )
        except struct.error as e:
            logger.warning("exFAT BPB 解析 struct.error: %s (head=%s)", e, _hex_head)
            return None


class ExFATScanner(FileSystemScanner):
    """exFAT 文件系统扫描器。"""

    def __init__(self, reader: ReadOnlyDiskReader, boot_sector: ExFATBootSector):
        super().__init__(reader, boot_sector)
        self._bs = boot_sector
        self._fat_cache: dict[int, int] = {}

    def scan(
        self,
        mode: ScanMode = ScanMode.NORMAL,
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[RecoverableFile]:
        results: list[RecoverableFile] = []

        if progress_callback:
            progress_callback(0, "扫描 exFAT 目录...")

        root_chain = self._follow_chain(self._bs.root_dir_cluster)
        self._walk_directory(root_chain, "\\", results, progress_callback, cancel_event)

        if progress_callback:
            progress_callback(100, f"扫描完成, 发现 {len(results)} 个可恢复文件")

        return results

    def read_file_data(self, file: RecoverableFile) -> bytes | None:
        """读取 exFAT 文件数据。"""
        if file.start_cluster < 2:
            return None

        cs = self._bs.cluster_size
        num_clusters = (file.file_size + cs - 1) // cs if file.file_size > 0 else 1

        if file.no_fat_chain:
            # 连续簇 — 直接顺序读取
            result = bytearray()
            for i in range(num_clusters):
                offset = self._bs.cluster_to_offset(file.start_cluster + i)
                result.extend(self.reader.read_bytes(offset, cs))
            if file.file_size > 0 and len(result) > file.file_size:
                result = result[:file.file_size]
            return bytes(result)

        chain = file.cluster_chain
        if not chain:
            chain = self._follow_chain(file.start_cluster, num_clusters)
        if not chain:
            return None

        result = bytearray()
        for cluster in chain:
            offset = self._bs.cluster_to_offset(cluster)
            result.extend(self.reader.read_bytes(offset, cs))
        if file.file_size > 0 and len(result) > file.file_size:
            result = result[:file.file_size]
        return bytes(result)

    # ---- FAT 表操作 ----

    def _read_fat_entry(self, cluster: int) -> int:
        if cluster in self._fat_cache:
            return self._fat_cache[cluster]

        try:
            fat_off = self._bs.fat_table_offset() + cluster * 4
            data = self.reader.read_bytes(fat_off, 4)
            value = struct.unpack_from("<I", data, 0)[0] & 0xFFFFFFFF
            self._fat_cache[cluster] = value
            return value
        except Exception as e:
            logger.warning("exFAT FAT 表读取失败 cluster=%d: %s", cluster, e)
            return 0xFFFFFFF8  # 返回 EOC

    def _is_eoc(self, value: int) -> bool:
        return value >= 0xFFFFFFF8

    def _follow_chain(self, start: int, max_clusters: int = 0) -> list[int]:
        chain = []
        current = start
        limit = max_clusters if max_clusters > 0 else 0x100000
        for _ in range(limit):
            if current < 2 or self._is_eoc(current):
                break
            chain.append(current)
            current = self._read_fat_entry(current)
            if current in chain:
                break
        return chain

    # ---- 目录遍历 ----

    def _walk_directory(
        self,
        cluster_chain: list[int],
        path: str,
        results: list[RecoverableFile],
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ):
        dir_data = self._read_cluster_chain(cluster_chain)
        entries = self._parse_entry_sets(dir_data)

        for entry in entries:
            if cancel_event and cancel_event.is_set():
                return

            name = entry.get("name", "")
            if not name or name in (".", ".."):
                continue

            full_path = path.rstrip("\\") + "\\" + name if path != "\\" else name

            if entry.get("is_directory"):
                start = entry.get("start_cluster", 0)
                if start >= 2:
                    chain = self._follow_chain(start) if not entry.get("no_fat_chain") else []
                    if entry.get("no_fat_chain"):
                        cs = self._bs.cluster_size
                        size = entry.get("data_length", cs)
                        num = (size + cs - 1) // cs
                        chain = list(range(start, start + num))
                    self._walk_directory(chain, full_path + "\\", results, progress_callback, cancel_event)
                continue

            # 计算恢复概率
            probability = 0.9 if entry.get("no_fat_chain") else 0.7

            timestamps = FileTimestamps(
                creation=_exfat_timestamp(entry.get("create_timestamp", 0)),
                modification=_exfat_timestamp(entry.get("modify_timestamp", 0)),
                access=_exfat_timestamp(entry.get("access_timestamp", 0)),
            )

            start_cluster = entry.get("start_cluster", 0)
            cluster_chain_file: list[int] = []
            if not entry.get("no_fat_chain") and start_cluster >= 2:
                cluster_chain_file = self._follow_chain(start_cluster, entry.get("data_length", 0))

            results.append(RecoverableFile(
                record_number=len(results),
                filename=name,
                original_path=full_path,
                file_size=entry.get("data_length", 0),
                is_directory=False,
                is_deleted=True,
                recovery_probability=probability,
                timestamps=timestamps,
                parent_ref=0,
                start_cluster=start_cluster,
                cluster_chain=cluster_chain_file,
                no_fat_chain=entry.get("no_fat_chain", False),
                fs_type=FileSystemType.EXFAT,
            ))

    def _read_cluster_chain(self, cluster_chain: list[int]) -> bytes:
        cs = self._bs.cluster_size
        data = bytearray()
        for cluster in cluster_chain:
            offset = self._bs.cluster_to_offset(cluster)
            data.extend(self.reader.read_bytes(offset, cs))
        return bytes(data)

    def _parse_entry_sets(self, data: bytes) -> list[dict]:
        """解析 exFAT 目录 entry sets。

        每个 set: File entry (0x85/0x05) + Stream Extension (0xC0/0x40) + Name entries (0xC1/0x41)
        """
        results = []
        i = 0

        while i + 32 <= len(data):
            entry_type = data[i]

            # 跳过非文件条目
            if entry_type in (_ENTRY_BITMAP, _ENTRY_UPCASE, _ENTRY_LABEL,
                              _ENTRY_BITMAP | 0x80, _ENTRY_UPCASE | 0x80):
                i += 32
                continue

            # 活跃文件条目 — 跳过
            if entry_type == _ENTRY_FILE:
                # 读取 secondary_count 跳过整个 set
                secondary_count = data[i + 1]
                i += (1 + secondary_count) * 32
                continue

            # 已删除文件条目
            if entry_type == _ENTRY_FILE_DELETED:
                file_entry = data[i:i + 32]
                secondary_count = file_entry[1]

                # 读取后续条目
                set_data = data[i:i + (1 + secondary_count) * 32]
                parsed = self._parse_file_set(set_data)
                if parsed:
                    results.append(parsed)

                i += (1 + secondary_count) * 32
                continue

            # 其他条目跳过
            if entry_type == 0x00:
                break
            i += 32

        return results

    def _parse_file_set(self, data: bytes) -> dict | None:
        """解析一个完整的文件 entry set。"""
        if len(data) < 64:
            return None

        file_entry = data[0:32]
        file_type = file_entry[0]

        is_deleted = (file_type == _ENTRY_FILE_DELETED)
        secondary_count = file_entry[1]
        file_attributes = struct.unpack_from("<H", file_entry, 0x04)[0]
        is_directory = bool(file_attributes & 0x10)

        create_ts = struct.unpack_from("<I", file_entry, 0x08)[0]
        modify_ts = struct.unpack_from("<I", file_entry, 0x0C)[0]
        access_ts = struct.unpack_from("<I", file_entry, 0x10)[0]

        # Stream Extension (第二个条目)
        stream_offset = 32
        if stream_offset + 32 > len(data):
            return None

        stream_entry = data[stream_offset:stream_offset + 32]
        stream_type = stream_entry[0]

        if stream_type not in (_ENTRY_STREAM, _ENTRY_STREAM_DELETED):
            return None

        flags = stream_entry[1]
        no_fat_chain = bool(flags & _FLAG_NO_FAT_CHAIN)
        name_length = stream_entry[3]
        valid_data_length = struct.unpack_from("<Q", stream_entry, 0x08)[0]
        data_length = struct.unpack_from("<Q", stream_entry, 0x10)[0]
        start_cluster = struct.unpack_from("<I", stream_entry, 0x18)[0]

        # 文件名条目 (后续条目)
        name_chars: list[str] = []
        chars_read = 0
        for j in range(2, secondary_count + 1):
            name_offset = j * 32
            if name_offset + 32 > len(data):
                break

            name_entry = data[name_offset:name_offset + 32]
            name_type = name_entry[0]

            if name_type not in (_ENTRY_FILENAME, _ENTRY_FILENAME_DELETED):
                continue

            char_count = min(name_entry[3], 15)
            for k in range(char_count):
                if chars_read >= name_length:
                    break
                ch = struct.unpack_from("<H", name_entry, 0x04 + k * 2)[0]
                if ch == 0:
                    break
                name_chars.append(chr(ch))
                chars_read += 1

        name = "".join(name_chars) if name_chars else f"file_cluster_{start_cluster}"

        return {
            "name": name,
            "is_directory": is_directory,
            "is_deleted": is_deleted,
            "start_cluster": start_cluster,
            "data_length": data_length if data_length > 0 else valid_data_length,
            "no_fat_chain": no_fat_chain,
            "create_timestamp": create_ts,
            "modify_timestamp": modify_ts,
            "access_timestamp": access_ts,
        }


def _exfat_timestamp(value: int):
    """exFAT 时间戳 (10ms 单位从 1980-01-01) 转 Python datetime。"""
    if value == 0:
        return None
    try:
        ms = value * 10
        dt = _EXFAT_EPOCH + __import__("datetime").timedelta(milliseconds=ms)
        return dt
    except (OverflowError, ValueError):
        return None
