"""文件系统自动检测器。

从引导扇区原始字节判断文件系统类型, 并创建对应的扫描器实例。
检测顺序: exFAT → NTFS → FAT32 → FAT16/12。
"""

import logging
import struct

from core.fs import FileSystemType, BootSector, FileSystemScanner
from core.disk_access import ReadOnlyDiskReader

logger = logging.getLogger(__name__)


def detect_fs_type(data: bytes) -> str:
    """从引导扇区原始字节检测文件系统类型。

    Args:
        data: 引导扇区原始数据 (至少 512 字节)

    Returns:
        FileSystemType 常量字符串。
    """
    if len(data) < 512:
        return FileSystemType.UNKNOWN

    # 检查引导扇区签名
    sig = struct.unpack_from("<H", data, 0x1FE)[0]

    # Step 1: exFAT — 签名 "EXFAT   " + bytes_per_sector(0x0B)==0 + sectors_per_cluster(0x0C)==0
    oem_id = data[0x03:0x0B]
    if oem_id == b"EXFAT   " and data[0x0B] == 0 and data[0x0C] == 0:
        return FileSystemType.EXFAT

    # Step 2: NTFS — 签名 "NTFS    "
    if oem_id == b"NTFS    ":
        # NTFS 不一定有 0x55AA 签名 (虽然通常有), 但 BPB 字段必须有效
        bps = struct.unpack_from("<H", data, 0x0B)[0]
        spc = data[0x0D]
        if bps in (512, 1024, 2048, 4096) and spc > 0 and (spc & (spc - 1)) == 0:
            return FileSystemType.NTFS

    # 以下 FAT 系列都需要 0x55AA 签名
    if sig != 0x55AA:
        return FileSystemType.UNKNOWN

    # 读取通用 BPB 字段
    bps = struct.unpack_from("<H", data, 0x0B)[0]
    spc = data[0x0D]

    # 验证 BPB 基本合理性
    if bps not in (512, 1024, 2048, 4096):
        return FileSystemType.UNKNOWN
    if spc == 0 or (spc & (spc - 1)) != 0:
        return FileSystemType.UNKNOWN

    reserved = struct.unpack_from("<H", data, 0x0E)[0]
    num_fats = data[0x10]
    root_entry_count = struct.unpack_from("<H", data, 0x11)[0]
    total_sectors_16 = struct.unpack_from("<H", data, 0x13)[0]
    fat_size_16 = struct.unpack_from("<H", data, 0x16)[0]
    total_sectors_32 = struct.unpack_from("<I", data, 0x20)[0]

    if reserved == 0 or num_fats not in (1, 2):
        return FileSystemType.UNKNOWN

    total_sectors = total_sectors_16 if total_sectors_16 != 0 else total_sectors_32
    if total_sectors == 0:
        return FileSystemType.UNKNOWN

    # Step 3: FAT32 — root_entry_count==0, fat_size_16==0, fat_size_32>0
    if root_entry_count == 0 and fat_size_16 == 0:
        fat_size_32 = struct.unpack_from("<I", data, 0x24)[0]
        root_cluster = struct.unpack_from("<I", data, 0x2C)[0]
        if fat_size_32 > 0 and root_cluster >= 2:
            return FileSystemType.FAT32

    # Step 4: FAT12/16 — 通过簇数区分
    fat_size = fat_size_16 if fat_size_16 != 0 else struct.unpack_from("<I", data, 0x24)[0]
    if fat_size == 0:
        return FileSystemType.UNKNOWN

    root_dir_sectors = ((root_entry_count * 32) + (bps - 1)) // bps
    data_sectors = total_sectors - (reserved + num_fats * fat_size + root_dir_sectors)
    if data_sectors <= 0:
        return FileSystemType.UNKNOWN

    cluster_count = data_sectors // spc

    if cluster_count < 4085:
        return FileSystemType.FAT12
    elif cluster_count < 65525:
        return FileSystemType.FAT16

    # cluster_count >= 65525 但没被 FAT32 分支捕获 (可能 fat_size_16 != 0)
    return FileSystemType.FAT32


def create_boot_sector(
    fs_type: str,
    data: bytes,
) -> BootSector | None:
    """根据文件系统类型创建对应的 BootSector 实例。

    Args:
        fs_type: detect_fs_type() 返回的类型
        data: 引导扇区原始字节

    Returns:
        解析后的 BootSector 实例, 失败返回 None。
    """
    if fs_type == FileSystemType.NTFS:
        from core.fs.ntfs import NTFSBootSectorAdapter
        return NTFSBootSectorAdapter.from_bytes(data)

    if fs_type in (FileSystemType.FAT12, FileSystemType.FAT16, FileSystemType.FAT32):
        from core.fs.fat import FATBootSector
        bs = FATBootSector.from_bytes(data)
        if bs and bs.fat_type() == fs_type:
            return bs
        return bs  # 返回检测到的实际类型

    if fs_type == FileSystemType.EXFAT:
        from core.fs.exfat import ExFATBootSector
        return ExFATBootSector.from_bytes(data)

    return None


def create_scanner(
    fs_type: str,
    reader: ReadOnlyDiskReader,
    boot_sector: BootSector,
) -> FileSystemScanner | None:
    """根据文件系统类型创建对应的扫描器。

    Args:
        fs_type: 文件系统类型
        reader: 磁盘读取器
        boot_sector: 引导扇区实例

    Returns:
        FileSystemScanner 实例, 不支持的类型返回 None。
    """
    if fs_type == FileSystemType.NTFS:
        from core.fs.ntfs import NTFSScanner, NTFSBootSectorAdapter
        if isinstance(boot_sector, NTFSBootSectorAdapter):
            return NTFSScanner(reader, boot_sector)

    if fs_type in (FileSystemType.FAT12, FileSystemType.FAT16, FileSystemType.FAT32):
        from core.fs.fat import FATScanner, FATBootSector
        if isinstance(boot_sector, FATBootSector):
            return FATScanner(reader, boot_sector)

    if fs_type == FileSystemType.EXFAT:
        from core.fs.exfat import ExFATScanner, ExFATBootSector
        if isinstance(boot_sector, ExFATBootSector):
            return ExFATScanner(reader, boot_sector)

    logger.warning("不支持的文件系统类型: %s", fs_type)
    return None
