"""分区扫描器 - 解析 MBR/GPT 分区表, 搜索丢失分区。"""

import logging
import struct
from typing import Callable

from core.disk_access import ReadOnlyDiskReader
from core.models import PartitionInfo, PartitionScheme

logger = logging.getLogger(__name__)

# MBR 签名
_MBR_SIGNATURE = 0x55AA

# GPT 签名
_GPT_SIGNATURE = b"EFI PART"

# MBR 分区类型
_MBR_FAT12_TYPE = 0x01
_MBR_FAT16_TYPES = {0x04, 0x06, 0x0E}
_MBR_FAT32_TYPES = {0x0B, 0x0C}
_MBR_NTFS_EXFAT_TYPE = 0x07  # NTFS 和 exFAT 都用此类型
_MBR_GPT_PROTECTIVE = 0xEE

# GPT 分区类型 GUID
_GPT_BASIC_DATA_GUID = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"  # Microsoft Basic Data
_GPT_EFI_SYSTEM_GUID = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"  # EFI System Partition (FAT32)

# 引导扇区签名 (用于丢失分区搜索)
_NTFS_OEM_ID = b"NTFS    "
_EXFAT_OEM_ID = b"EXFAT   "


class PartitionScanner:
    """分区表解析和丢失分区扫描。"""

    def __init__(self, reader: ReadOnlyDiskReader):
        self.reader = reader

    def detect_scheme(self) -> PartitionScheme:
        """检测磁盘使用的分区方案 (MBR 或 GPT)。"""
        data = self.reader.read_bytes(0, 512)
        if len(data) < 512:
            return PartitionScheme.UNKNOWN

        signature = struct.unpack_from("<H", data, 0x1FE)[0]
        if signature != _MBR_SIGNATURE:
            return PartitionScheme.UNKNOWN

        # 检查是否为 GPT 保护分区
        first_type = data[0x1BE + 4]
        if first_type == _MBR_GPT_PROTECTIVE:
            return PartitionScheme.GPT

        return PartitionScheme.MBR

    def parse_partitions(self) -> list[PartitionInfo]:
        """解析现有分区表。

        Returns:
            已识别的分区信息列表。
        """
        scheme = self.detect_scheme()
        if scheme == PartitionScheme.GPT:
            return self.parse_gpt()
        elif scheme == PartitionScheme.MBR:
            return self.parse_mbr()
        return []

    def parse_mbr(self) -> list[PartitionInfo]:
        """解析 MBR 分区表。"""
        data = self.reader.read_bytes(0, 512)
        if len(data) < 512:
            return []

        signature = struct.unpack_from("<H", data, 0x1FE)[0]
        if signature != _MBR_SIGNATURE:
            return []

        partitions = []
        for i in range(4):
            entry_offset = 0x1BE + i * 16
            entry = data[entry_offset:entry_offset + 16]

            ptype = entry[4]
            if ptype == 0:
                continue

            start_lba = struct.unpack_from("<I", entry, 8)[0]
            size_sectors = struct.unpack_from("<I", entry, 12)[0]

            if start_lba == 0 or size_sectors == 0:
                continue

            fs_type = _mbr_type_to_name(ptype)

            partitions.append(PartitionInfo(
                partition_type=fs_type,
                start_lba=start_lba,
                size_sectors=size_sectors,
                size_bytes=size_sectors * 512,
                scheme=PartitionScheme.MBR,
            ))

        # 处理扩展分区 (EBR 链)
        for i in range(4):
            entry_offset = 0x1BE + i * 16
            ptype = data[entry_offset + 4]
            # 扩展分区类型: 0x05, 0x0F
            if ptype in (0x05, 0x0F):
                ext_start = struct.unpack_from("<I", data, entry_offset + 8)[0]
                self._parse_ebr_chain(ext_start, partitions)

        return partitions

    def _parse_ebr_chain(self, ext_start: int, partitions: list):
        """解析 EBR (Extended Boot Record) 链。"""
        current_ebr_lba = ext_start
        visited = set()

        for _ in range(128):  # 安全上限
            if current_ebr_lba in visited:
                break
            visited.add(current_ebr_lba)

            data = self.reader.read_bytes(current_ebr_lba * 512, 512)
            if len(data) < 512:
                break

            signature = struct.unpack_from("<H", data, 0x1FE)[0]
            if signature != _MBR_SIGNATURE:
                break

            # 第一个条目: 逻辑分区
            entry1 = data[0x1BE:0x1BE + 16]
            ptype1 = entry1[4]
            if ptype1 != 0:
                start_lba = struct.unpack_from("<I", entry1, 8)[0]
                size_sectors = struct.unpack_from("<I", entry1, 12)[0]
                if start_lba > 0 and size_sectors > 0:
                    fs_type = _mbr_type_to_name(ptype1)
                    partitions.append(PartitionInfo(
                        partition_type=fs_type,
                        start_lba=current_ebr_lba + start_lba,
                        size_sectors=size_sectors,
                        size_bytes=size_sectors * 512,
                        scheme=PartitionScheme.MBR,
                    ))

            # 第二个条目: 下一个 EBR
            entry2 = data[0x1CE:0x1CE + 16]
            ptype2 = entry2[4]
            if ptype2 == 0:
                break

            next_offset = struct.unpack_from("<I", entry2, 8)[0]
            if next_offset == 0:
                break
            current_ebr_lba = ext_start + next_offset

    def parse_gpt(self) -> list[PartitionInfo]:
        """解析 GPT 分区表。"""
        # GPT 头在 LBA 1
        header_data = self.reader.read_bytes(512, 512)
        if len(header_data) < 92:
            return []

        # 验证 GPT 签名
        if header_data[0:8] != _GPT_SIGNATURE:
            return []

        # 解析 GPT 头
        partition_entry_lba = struct.unpack_from("<Q", header_data, 0x48)[0]
        num_entries = struct.unpack_from("<I", header_data, 0x50)[0]
        entry_size = struct.unpack_from("<I", header_data, 0x54)[0]

        if num_entries > 128 or entry_size == 0:
            num_entries = min(num_entries, 128)

        # 读取分区表项
        entries_data = self.reader.read_bytes(
            partition_entry_lba * 512,
            num_entries * entry_size,
        )

        partitions = []
        for i in range(num_entries):
            offset = i * entry_size
            if offset + entry_size > len(entries_data):
                break

            entry = entries_data[offset:offset + entry_size]

            # 检查类型 GUID 是否为全零 (空条目)
            type_guid = entry[0:16]
            if type_guid == b"\x00" * 16:
                continue

            start_lba = struct.unpack_from("<Q", entry, 0x20)[0]
            end_lba = struct.unpack_from("<Q", entry, 0x28)[0]
            size_sectors = end_lba - start_lba + 1 if end_lba >= start_lba else 0

            # 读取分区名 (UTF-16LE, 72 字节 = 36 字符)
            name_bytes = entry[0x38:0x38 + 72]
            try:
                name = name_bytes.decode("utf-16-le").rstrip("\x00")
            except UnicodeDecodeError:
                name = ""

            # 格式化 GUID 为标准字符串形式
            guid_str = self._format_guid(type_guid)

            fs_type = _gpt_guid_to_name(guid_str)

            partitions.append(PartitionInfo(
                partition_type=fs_type,
                start_lba=start_lba,
                size_sectors=size_sectors,
                size_bytes=size_sectors * 512,
                scheme=PartitionScheme.GPT,
                partition_name=name,
                type_guid=guid_str,
            ))

        return partitions

    def scan_for_lost_partitions(
        self,
        progress_callback: Callable[[int, str], None] | None = None,
    ) -> list[PartitionInfo]:
        """扫描磁盘搜索丢失的分区 (支持 NTFS, FAT, exFAT)。"""
        disk_size = self.reader.get_disk_size()
        if disk_size == 0:
            return []

        chunk_size = 1024 * 1024  # 1 MB
        found = []
        offset = 0

        while offset < disk_size:
            if progress_callback:
                pct = int(offset / disk_size * 100)
                progress_callback(pct, f"扫描丢失分区... {pct}%")

            data = self.reader.read_bytes(offset, min(chunk_size + 512, disk_size - offset))

            # 搜索引导扇区签名
            search_end = min(len(data) - 11, chunk_size)
            pos = 0
            while pos < search_end:
                # 检测 0x55AA 签名 (FAT/exFAT) 或 NTFS OEM ID
                candidate_offset = None

                # NTFS 签名搜索
                idx = data.find(_NTFS_OEM_ID, pos + 3, pos + 3 + search_end)
                if idx != -1 and idx >= 3:
                    candidate_offset = offset + idx - 3

                # 0x55AA 签名搜索 (FAT/exFAT)
                if candidate_offset is None:
                    sig_pos = data.find(b"\x55\xAA", pos, len(data) - 1)
                    if sig_pos != -1 and sig_pos >= 0x1FE:
                        candidate_offset = offset + sig_pos - 0x1FE

                if candidate_offset is None:
                    break

                boot_data = self.reader.read_bytes(candidate_offset, 512)
                fs_info = self._validate_boot_sector(boot_data)
                if fs_info:
                    estimated_lba = candidate_offset // 512
                    found.append(PartitionInfo(
                        partition_type=fs_info["fs_type"],
                        start_lba=estimated_lba,
                        size_sectors=fs_info["total_sectors"],
                        size_bytes=fs_info["total_sectors"] * 512,
                        scheme=PartitionScheme.UNKNOWN,
                        is_lost=True,
                        partition_name=f"丢失的{fs_info['fs_type']}分区 @ {estimated_lba}",
                    ))
                    logger.info(
                        "发现丢失分区 LBA=%d, 类型=%s, 大小=%d GB",
                        estimated_lba, fs_info["fs_type"],
                        fs_info["total_sectors"] * 512 // (1024**3),
                    )

                pos = (candidate_offset - offset) + 512 if candidate_offset else pos + 512

            offset += chunk_size

        if progress_callback:
            progress_callback(100, f"扫描完成, 发现 {len(found)} 个丢失分区")

        return found

    def _validate_boot_sector(self, data: bytes) -> dict | None:
        """验证引导扇区并提取分区信息 (支持 NTFS, FAT, exFAT)。"""
        if len(data) < 512:
            return None

        from core.fs.detector import detect_fs_type
        from core.fs import FileSystemType

        fs_type = detect_fs_type(data)
        if fs_type == FileSystemType.UNKNOWN:
            return None

        total_sectors = 0
        try:
            if fs_type == FileSystemType.NTFS:
                total_sectors = struct.unpack_from("<Q", data, 0x28)[0]
            elif fs_type == FileSystemType.EXFAT:
                total_sectors = struct.unpack_from("<Q", data, 0x48)[0]
            elif fs_type in (FileSystemType.FAT12, FileSystemType.FAT16, FileSystemType.FAT32):
                ts16 = struct.unpack_from("<H", data, 0x13)[0]
                ts32 = struct.unpack_from("<I", data, 0x20)[0]
                total_sectors = ts16 if ts16 != 0 else ts32
        except struct.error:
            return None

        if total_sectors == 0:
            return None

        return {"fs_type": fs_type, "total_sectors": total_sectors}

    @staticmethod
    def _format_guid(guid_bytes: bytes) -> str:
        """将 16 字节 GUID 格式化为标准字符串。"""
        if len(guid_bytes) < 16:
            return ""
        p1 = guid_bytes[0:4][::-1]
        p2 = guid_bytes[4:6][::-1]
        p3 = guid_bytes[6:8][::-1]
        p4 = guid_bytes[8:10]
        p5 = guid_bytes[10:16]
        return (
            f"{int.from_bytes(p1, 'little'):08x}-"
            f"{int.from_bytes(p2, 'little'):04x}-"
            f"{int.from_bytes(p3, 'little'):04x}-"
            f"{p4.hex()}-"
            f"{p5.hex()}"
        )


def _mbr_type_to_name(ptype: int) -> str:
    """MBR 分区类型字节转可读名称。"""
    if ptype == _MBR_NTFS_EXFAT_TYPE:
        return "NTFS/exFAT"  # 需要读 BPB 才能区分
    if ptype == _MBR_FAT12_TYPE:
        return "FAT12"
    if ptype in _MBR_FAT16_TYPES:
        return "FAT16"
    if ptype in _MBR_FAT32_TYPES:
        return "FAT32"
    return f"0x{ptype:02X}"


def _gpt_guid_to_name(guid_str: str) -> str:
    """GPT 类型 GUID 转可读名称。"""
    if guid_str == _GPT_BASIC_DATA_GUID:
        return "NTFS/exFAT"  # Microsoft Basic Data, 需要读 BPB 区分
    if guid_str == _GPT_EFI_SYSTEM_GUID:
        return "FAT32 (EFI)"
    return f"GPT({guid_str[:8]})"
