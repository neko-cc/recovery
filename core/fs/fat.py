"""FAT12/16/32 文件系统实现。

FAT 系列共享大部分逻辑: 目录项格式 (32 字节)、LFN 长文件名、簇链读取。
区别仅在于: FAT 表项位数 (12/16/32) 和根目录位置 (固定区域 vs 簇链)。
"""

import logging
import struct
import threading
from typing import Callable

from core.fs import BootSector, FileSystemScanner, FileSystemType
from core.disk_access import ReadOnlyDiskReader
from core.models import RecoverableFile, FileTimestamps, ScanMode

logger = logging.getLogger(__name__)

# FAT 目录项属性
_ATTR_READ_ONLY = 0x01
_ATTR_HIDDEN = 0x02
_ATTR_SYSTEM = 0x04
_ATTR_VOLUME_ID = 0x08
_ATTR_DIRECTORY = 0x10
_ATTR_ARCHIVE = 0x20
_ATTR_LFN = 0x0F

# FAT 表结束标记
_FAT12_EOC = 0xFF8
_FAT16_EOC = 0xFFF8
_FAT32_EOC = 0x0FFFFFF8

# 已删除文件标记
_DELETED_MARKER = 0xE5
_NEVER_USED = 0x00


class FATBootSector(BootSector):
    """FAT12/16/32 引导扇区解析器。"""

    def __init__(
        self,
        bytes_per_sector: int,
        sectors_per_cluster: int,
        reserved_sectors: int,
        num_fats: int,
        root_entry_count: int,
        total_sectors: int,
        fat_size: int,
        cluster_count: int,
        # FAT32 专用
        root_cluster: int = 0,
        fat_size_32: int = 0,
        # 通用
        volume_serial: int = 0,
        hidden_sectors: int = 0,
        sectors_per_track: int = 0,
        num_heads: int = 0,
    ):
        self._bytes_per_sector = bytes_per_sector
        self._sectors_per_cluster = sectors_per_cluster
        self.reserved_sectors = reserved_sectors
        self.num_fats = num_fats
        self.root_entry_count = root_entry_count
        self._total_sectors = total_sectors
        self.fat_size = fat_size
        self._cluster_count = cluster_count
        self.root_cluster = root_cluster
        self.fat_size_32 = fat_size_32
        self._volume_serial = volume_serial
        self.hidden_sectors = hidden_sectors
        self.sectors_per_track = sectors_per_track
        self.num_heads = num_heads

    @property
    def bytes_per_sector(self) -> int:
        return self._bytes_per_sector

    @property
    def sectors_per_cluster(self) -> int:
        return self._sectors_per_cluster

    @property
    def cluster_size(self) -> int:
        return self._bytes_per_sector * self._sectors_per_cluster

    @property
    def total_sectors(self) -> int:
        return self._total_sectors

    @property
    def volume_serial(self) -> int:
        return self._volume_serial

    def volume_size(self) -> int:
        return self._total_sectors * self._bytes_per_sector

    def fs_type(self) -> str:
        return self.fat_type()

    def fat_type(self) -> str:
        if self._cluster_count < 4085:
            return FileSystemType.FAT12
        elif self._cluster_count < 65525:
            return FileSystemType.FAT16
        return FileSystemType.FAT32

    @property
    def cluster_count(self) -> int:
        return self._cluster_count

    def fat_table_offset(self, fat_index: int = 0) -> int:
        """FAT 表的字节偏移量。"""
        return self.reserved_sectors * self._bytes_per_sector + fat_index * self.fat_size * self._bytes_per_sector

    def root_dir_sectors(self) -> int:
        """根目录占用扇区数 (FAT12/16 专用)。"""
        if self.root_entry_count == 0:
            return 0
        return ((self.root_entry_count * 32) + (self._bytes_per_sector - 1)) // self._bytes_per_sector

    def root_dir_offset(self) -> int:
        """根目录起始字节偏移。"""
        if self.fat_type() == FileSystemType.FAT32:
            return self.cluster_to_offset(self.root_cluster)
        fat_end = self.fat_table_offset(0) + self.num_fats * self.fat_size * self._bytes_per_sector
        return fat_end

    def root_dir_size(self) -> int:
        """根目录区域字节大小 (FAT12/16)。FAT32 返回 0 (簇链方式)。"""
        if self.fat_type() == FileSystemType.FAT32:
            return 0
        return self.root_entry_count * 32

    def data_start_offset(self) -> int:
        """数据区域起始字节偏移 (簇 2 的位置)。"""
        if self.fat_type() == FileSystemType.FAT32:
            fat_end = self.fat_table_offset(0) + self.num_fats * self.fat_size * self._bytes_per_sector
            return fat_end
        return self.root_dir_offset() + self.root_dir_size()

    def cluster_to_offset(self, cluster: int) -> int:
        """簇号转字节偏移。"""
        return self.data_start_offset() + (cluster - 2) * self.cluster_size

    @classmethod
    def from_bytes(cls, data: bytes) -> "FATBootSector | None":
        if len(data) < 512:
            return None

        sig = struct.unpack_from("<H", data, 0x1FE)[0]
        if sig != 0x55AA:
            return None

        try:
            bps = struct.unpack_from("<H", data, 0x0B)[0]
            spc = data[0x0D]
            reserved = struct.unpack_from("<H", data, 0x0E)[0]
            num_fats = data[0x10]
            root_entry_count = struct.unpack_from("<H", data, 0x11)[0]
            total_sectors_16 = struct.unpack_from("<H", data, 0x13)[0]
            fat_size_16 = struct.unpack_from("<H", data, 0x16)[0]
            total_sectors_32 = struct.unpack_from("<I", data, 0x20)[0]
            hidden = struct.unpack_from("<I", data, 0x1C)[0]
            spt = struct.unpack_from("<H", data, 0x18)[0]
            heads = struct.unpack_from("<H", data, 0x1A)[0]

            if bps not in (512, 1024, 2048, 4096):
                return None
            if spc == 0 or (spc & (spc - 1)) != 0:
                return None
            if reserved == 0 or num_fats not in (1, 2):
                return None

            total_sectors = total_sectors_16 if total_sectors_16 != 0 else total_sectors_32
            if total_sectors == 0:
                return None

            volume_serial = 0
            root_cluster = 0
            fat_size_32 = 0

            # FAT32 特有字段
            if root_entry_count == 0 and fat_size_16 == 0:
                fat_size_32 = struct.unpack_from("<I", data, 0x24)[0]
                root_cluster = struct.unpack_from("<I", data, 0x2C)[0]
                fat_size = fat_size_32
            else:
                fat_size = fat_size_16

            if fat_size == 0:
                return None

            # 读取卷序列号
            boot_sig = data[0x26] if len(data) > 0x27 else 0
            if root_entry_count == 0 and fat_size_16 == 0:
                boot_sig = data[0x42] if len(data) > 0x43 else 0
            if boot_sig == 0x29:
                if root_entry_count == 0:
                    volume_serial = struct.unpack_from("<I", data, 0x43)[0]
                else:
                    volume_serial = struct.unpack_from("<I", data, 0x27)[0]

            # 计算簇数
            root_dir_sectors = ((root_entry_count * 32) + (bps - 1)) // bps
            data_sectors = total_sectors - (reserved + num_fats * fat_size + root_dir_sectors)
            if data_sectors <= 0:
                return None
            cluster_count = data_sectors // spc

            return cls(
                bytes_per_sector=bps,
                sectors_per_cluster=spc,
                reserved_sectors=reserved,
                num_fats=num_fats,
                root_entry_count=root_entry_count,
                total_sectors=total_sectors,
                fat_size=fat_size,
                cluster_count=cluster_count,
                root_cluster=root_cluster,
                fat_size_32=fat_size_32,
                volume_serial=volume_serial,
                hidden_sectors=hidden,
                sectors_per_track=spt,
                num_heads=heads,
            )
        except struct.error as e:
            from utils.log_manager import log_parse_error
            log_parse_error("FAT-BPB", f"struct.error: {e}")
            return None


class FATScanner(FileSystemScanner):
    """FAT12/16/32 文件系统扫描器。"""

    def __init__(self, reader: ReadOnlyDiskReader, boot_sector: FATBootSector):
        super().__init__(reader, boot_sector)
        self._bs = boot_sector
        self._fat_type = boot_sector.fat_type()
        self._fat_cache: dict[int, int] = {}

    def scan(
        self,
        mode: ScanMode = ScanMode.NORMAL,
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[RecoverableFile]:
        results: list[RecoverableFile] = []

        if progress_callback:
            progress_callback(0, "扫描 FAT 目录...")

        self._walk_root(results, progress_callback, cancel_event)

        if progress_callback:
            progress_callback(100, f"扫描完成, 发现 {len(results)} 个可恢复文件")

        return results

    def read_file_data(self, file: RecoverableFile) -> bytes | None:
        """沿 FAT 簇链读取文件数据。"""
        if file.start_cluster < 2:
            return None

        cluster_chain = file.cluster_chain
        if not cluster_chain:
            cluster_chain = self._follow_chain(file.start_cluster, file.file_size)

        if not cluster_chain:
            return None

        cs = self._bs.cluster_size
        result = bytearray()
        for cluster in cluster_chain:
            offset = self._bs.cluster_to_offset(cluster)
            data = self.reader.read_bytes(offset, cs)
            result.extend(data)

        if file.file_size > 0 and len(result) > file.file_size:
            result = result[:file.file_size]

        return bytes(result)

    # ---- FAT 表操作 ----

    def _read_fat_entry(self, cluster: int) -> int:
        """读取 FAT 表中指定簇的下一簇号。"""
        if cluster in self._fat_cache:
            return self._fat_cache[cluster]

        try:
            fat_offset = self._bs.fat_table_offset(0)

            if self._fat_type == FileSystemType.FAT12:
                byte_offset = fat_offset + cluster * 3 // 2
                data = self.reader.read_bytes(byte_offset, 2)
                if cluster % 2 == 0:
                    value = (data[1] << 8 | data[0]) & 0x0FFF
                else:
                    value = (data[1] << 8 | data[0]) >> 4
            elif self._fat_type == FileSystemType.FAT16:
                byte_offset = fat_offset + cluster * 2
                data = self.reader.read_bytes(byte_offset, 2)
                value = struct.unpack_from("<H", data, 0)[0]
            else:  # FAT32
                byte_offset = fat_offset + cluster * 4
                data = self.reader.read_bytes(byte_offset, 4)
                value = struct.unpack_from("<I", data, 0)[0] & 0x0FFFFFFF

            self._fat_cache[cluster] = value
            return value
        except Exception as e:
            logger.warning("FAT 表读取失败 cluster=%d: %s", cluster, e)
            return 0x0FFFFFFF  # 返回 EOC 防止无限循环

    def _is_eoc(self, cluster: int) -> bool:
        """判断是否为簇链结束。"""
        if self._fat_type == FileSystemType.FAT12:
            return cluster >= _FAT12_EOC
        elif self._fat_type == FileSystemType.FAT16:
            return cluster >= _FAT16_EOC
        return cluster >= _FAT32_EOC

    def _follow_chain(self, start_cluster: int, max_size: int = 0) -> list[int]:
        """沿 FAT 簇链追踪。"""
        chain = []
        current = start_cluster
        max_clusters = max_size // self._bs.cluster_size + 2 if max_size > 0 else 0x100000

        for _ in range(max_clusters):
            if current < 2 or self._is_eoc(current):
                break
            chain.append(current)
            current = self._read_fat_entry(current)
            if current in chain:  # 防环
                break

        return chain

    # ---- 目录遍历 ----

    def _walk_root(
        self,
        results: list[RecoverableFile],
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ):
        """从根目录开始遍历。"""
        if self._fat_type == FileSystemType.FAT32:
            root_chain = self._follow_chain(self._bs.root_cluster)
            self._walk_directory(root_chain, "\\", results, progress_callback, cancel_event)
        else:
            root_data = self.reader.read_bytes(
                self._bs.root_dir_offset(),
                self._bs.root_dir_size(),
            )
            entries = self._parse_entries(root_data)
            self._process_entries(entries, "\\", results, progress_callback, cancel_event)

    def _walk_directory(
        self,
        cluster_chain: list[int],
        path: str,
        results: list[RecoverableFile],
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ):
        """遍历簇链中的目录项。"""
        dir_data = bytearray()
        cs = self._bs.cluster_size
        for cluster in cluster_chain:
            offset = self._bs.cluster_to_offset(cluster)
            dir_data.extend(self.reader.read_bytes(offset, cs))

        entries = self._parse_entries(bytes(dir_data))
        self._process_entries(entries, path, results, progress_callback, cancel_event)

    def _parse_entries(self, data: bytes) -> list[dict]:
        """解析 FAT 目录项序列。"""
        entries = []
        lfn_parts: dict[int, str] = {}
        lfn_checksum = -1

        for i in range(0, len(data) - 31, 32):
            entry = data[i:i + 32]
            first_byte = entry[0]

            if first_byte == _NEVER_USED:
                break

            if first_byte == _DELETED_MARKER:
                # 已删除的目录项
                attrs = entry[0x0B]
                if attrs == _ATTR_LFN:
                    # 删除的 LFN 项 — 尝试保留用于长文件名恢复
                    lfn = self._parse_lfn_entry(entry)
                    if lfn:
                        lfn_parts[lfn[0]] = lfn[1]
                    continue

                short_name = self._parse_short_name(entry)
                if short_name:
                    first_cluster = (struct.unpack_from("<H", entry, 0x14)[0] << 16) | struct.unpack_from("<H", entry, 0x1A)[0]
                    file_size = struct.unpack_from("<I", entry, 0x1C)[0]
                    is_dir = bool(entry[0x0B] & _ATTR_DIRECTORY)

                    # 重建长文件名
                    long_name = self._reconstruct_lfn(lfn_parts)
                    lfn_parts.clear()

                    entries.append({
                        "name": long_name if long_name else short_name,
                        "short_name": short_name,
                        "first_cluster": first_cluster,
                        "file_size": file_size,
                        "is_directory": is_dir,
                        "is_deleted": True,
                        "attributes": entry[0x0B],
                        "write_date": struct.unpack_from("<H", entry, 0x18)[0],
                        "write_time": struct.unpack_from("<H", entry, 0x16)[0],
                        "create_date": struct.unpack_from("<H", entry, 0x10)[0],
                        "create_time": struct.unpack_from("<H", entry, 0x0E)[0],
                    })
                continue

            # 活跃 (未删除) 的 LFN 项
            attrs = entry[0x0B]
            if attrs == _ATTR_LFN:
                lfn = self._parse_lfn_entry(entry)
                if lfn:
                    lfn_parts[lfn[0]] = lfn[1]
                continue

            # 活跃的短名项 — 跳过 (我们只找已删除文件)
            lfn_parts.clear()
            continue

        return entries

    def _process_entries(
        self,
        entries: list[dict],
        path: str,
        results: list[RecoverableFile],
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ):
        """处理解析出的目录项, 递归进入子目录。"""
        for entry in entries:
            if cancel_event and cancel_event.is_set():
                return

            name = entry["name"]
            if not name or name in (".", ".."):
                continue

            full_path = path.rstrip("\\") + "\\" + name if path != "\\" else name

            if entry["is_directory"]:
                # 递归进入子目录
                cluster_chain = self._follow_chain(entry["first_cluster"])
                if cluster_chain:
                    self._walk_directory(cluster_chain, full_path + "\\", results, progress_callback, cancel_event)
                continue

            # 计算恢复概率
            cluster_chain = self._follow_chain(entry["first_cluster"], entry["file_size"])
            probability = self._estimate_probability(entry, cluster_chain)

            timestamps = FileTimestamps(
                creation=_fat_datetime(entry.get("create_date", 0), entry.get("create_time", 0)),
                modification=_fat_datetime(entry.get("write_date", 0), entry.get("write_time", 0)),
                access=_fat_datetime(entry.get("write_date", 0), 0),
            )

            results.append(RecoverableFile(
                record_number=len(results),
                filename=name,
                original_path=full_path,
                file_size=entry["file_size"],
                is_directory=False,
                is_deleted=True,
                recovery_probability=probability,
                timestamps=timestamps,
                parent_ref=0,
                start_cluster=entry["first_cluster"],
                cluster_chain=cluster_chain,
                fs_type=self._fat_type,
            ))

    def _estimate_probability(self, entry: dict, cluster_chain: list[int]) -> float:
        if entry["file_size"] == 0:
            return 0.1

        if not cluster_chain:
            # FAT 表项已清零, 只能顺序读取
            return 0.3

        # 簇链完整
        expected_clusters = (entry["file_size"] + self._bs.cluster_size - 1) // self._bs.cluster_size
        if len(cluster_chain) >= expected_clusters:
            return 0.9

        return 0.5

    # ---- LFN 处理 ----

    def _parse_lfn_entry(self, entry: bytes) -> tuple[int, str] | None:
        """解析单个 LFN 目录项, 返回 (sequence, chars)。"""
        seq = entry[0] & 0x3F
        if seq == 0:
            return None

        chars = []
        for start, count in ((0x01, 5), (0x0E, 6), (0x1C, 2)):
            for j in range(count):
                off = start + j * 2
                if off + 2 > len(entry):
                    break
                ch = struct.unpack_from("<H", entry, off)[0]
                if ch == 0x0000 or ch == 0xFFFF:
                    break
                chars.append(chr(ch))

        return (seq, "".join(chars))

    def _reconstruct_lfn(self, parts: dict[int, str]) -> str | None:
        """从 LFN 片段重建完整文件名。"""
        if not parts:
            return None

        name_chars: list[str] = []
        for seq in sorted(parts.keys()):
            name_chars.append(parts[seq])

        return "".join(name_chars) if name_chars else None

    @staticmethod
    def _parse_short_name(entry: bytes) -> str | None:
        """解析 8.3 短文件名。"""
        name_raw = entry[0:8]
        ext_raw = entry[0x08:0x0B]

        if name_raw == b"\x00" * 8:
            return None

        name = name_raw.decode("ascii", errors="replace").rstrip()
        ext = ext_raw.decode("ascii", errors="replace").rstrip()

        if name.startswith("\x05"):
            name = "\xe5" + name[1:]

        if ext:
            return f"{name}.{ext}"
        return name


def _fat_datetime(date_val: int, time_val: int):
    """FAT 日期/时间转 Python datetime。"""
    if date_val == 0:
        return None
    from datetime import datetime as dt
    try:
        year = ((date_val >> 9) & 0x7F) + 1980
        month = (date_val >> 5) & 0x0F
        day = date_val & 0x1F
        hour = (time_val >> 11) & 0x1F
        minute = (time_val >> 5) & 0x3F
        second = (time_val & 0x1F) * 2
        return dt(year, month, day, hour, minute, second)
    except (ValueError, OverflowError):
        return None  # 无效时间戳, 返回 None 即可, 不需要记录
