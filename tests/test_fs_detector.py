"""测试文件系统检测器 - 验证所有支持的文件系统类型能被正确识别。"""

import struct
import unittest

from core.fs import FileSystemType
from core.fs.detector import detect_fs_type, create_boot_sector, create_scanner
from core.fs.ntfs import NTFSBootSectorAdapter
from core.fs.fat import FATBootSector, FATScanner
from core.fs.exfat import ExFATBootSector, ExFATScanner


def _make_ntfs_bpb(total_sectors=1000000, bps=512, spc=8):
    """构造合法的 NTFS BPB。"""
    data = bytearray(512)
    data[0x03:0x0B] = b"NTFS    "
    struct.pack_into("<H", data, 0x0B, bps)
    data[0x0D] = spc
    struct.pack_into("<Q", data, 0x28, total_sectors)
    struct.pack_into("<Q", data, 0x30, 786432)   # mft_cluster
    struct.pack_into("<Q", data, 0x38, 2451352)   # mft_mirror
    struct.pack_into("<i", data, 0x40, -10)        # mft_record_size
    struct.pack_into("<i", data, 0x44, -12)        # index_block_size
    struct.pack_into("<Q", data, 0x48, 0x12345678) # volume_serial
    return bytes(data)


def _make_fat32_bpb(total_sectors=2000000, bps=512, spc=8, fat_size=4000, root_cluster=2):
    """构造合法的 FAT32 BPB。"""
    data = bytearray(512)
    struct.pack_into("<H", data, 0x0B, bps)
    data[0x0D] = spc
    struct.pack_into("<H", data, 0x0E, 32)         # reserved
    data[0x10] = 2                                   # num_fats
    struct.pack_into("<H", data, 0x11, 0)           # root_entry_count=0 (FAT32)
    struct.pack_into("<H", data, 0x16, 0)           # fat_size_16=0 (FAT32)
    struct.pack_into("<I", data, 0x20, total_sectors)
    struct.pack_into("<I", data, 0x24, fat_size)    # fat_size_32
    struct.pack_into("<I", data, 0x2C, root_cluster) # root_cluster
    struct.pack_into("<H", data, 0x1FE, 0x55AA)
    return bytes(data)


def _make_fat16_bpb(total_sectors=64000, bps=512, spc=4, fat_size=250):
    """构造合法的 FAT16 BPB。"""
    data = bytearray(512)
    struct.pack_into("<H", data, 0x0B, bps)
    data[0x0D] = spc
    struct.pack_into("<H", data, 0x0E, 1)           # reserved
    data[0x10] = 2                                   # num_fats
    struct.pack_into("<H", data, 0x11, 512)         # root_entry_count
    struct.pack_into("<H", data, 0x16, fat_size)    # fat_size_16
    struct.pack_into("<H", data, 0x13, total_sectors)
    struct.pack_into("<H", data, 0x1FE, 0x55AA)
    return bytes(data)


def _make_fat12_bpb(total_sectors=2880, bps=512, spc=1, fat_size=9):
    """构造合法的 FAT12 BPB (1.44MB 软盘)。"""
    data = bytearray(512)
    struct.pack_into("<H", data, 0x0B, bps)
    data[0x0D] = spc
    struct.pack_into("<H", data, 0x0E, 1)
    data[0x10] = 2
    struct.pack_into("<H", data, 0x11, 224)         # root_entry_count
    struct.pack_into("<H", data, 0x16, fat_size)
    struct.pack_into("<H", data, 0x13, total_sectors)
    data[0x15] = 0xF0                                # media type: floppy
    struct.pack_into("<H", data, 0x1FE, 0x55AA)
    return bytes(data)


def _make_exfat_bpb(volume_length=2000000, cluster_count=500000, root_cluster=2):
    """构造合法的 exFAT BPB。"""
    data = bytearray(512)
    data[0x03:0x0B] = b"EXFAT   "
    data[0x0B] = 0
    data[0x0C] = 0
    struct.pack_into("<Q", data, 0x40, 0)            # partition_offset
    struct.pack_into("<Q", data, 0x48, volume_length) # VolumeLength (8 bytes)
    struct.pack_into("<I", data, 0x50, 1024)          # FatOffset
    struct.pack_into("<I", data, 0x54, 4096)          # FatLength
    struct.pack_into("<I", data, 0x58, 12288)         # ClusterHeapOffset
    struct.pack_into("<I", data, 0x5C, cluster_count) # ClusterCount
    struct.pack_into("<I", data, 0x60, root_cluster)  # FirstClusterOfRootDir
    struct.pack_into("<I", data, 0x64, 0xDEADBEEF)    # VolumeSerialNumber
    data[0x6C] = 9                                    # BytesPerSectorShift (512)
    data[0x6D] = 3                                    # SectorsPerClusterShift (8)
    data[0x6E] = 1                                    # NumberOfFATs
    struct.pack_into("<H", data, 0x1FE, 0x55AA)
    return bytes(data)


class TestFSDetector(unittest.TestCase):
    """文件系统自动检测测试。"""

    def test_detect_ntfs(self):
        result = detect_fs_type(_make_ntfs_bpb())
        self.assertEqual(result, FileSystemType.NTFS)

    def test_detect_fat32(self):
        result = detect_fs_type(_make_fat32_bpb())
        self.assertEqual(result, FileSystemType.FAT32)

    def test_detect_fat16(self):
        result = detect_fs_type(_make_fat16_bpb())
        self.assertEqual(result, FileSystemType.FAT16)

    def test_detect_fat12(self):
        result = detect_fs_type(_make_fat12_bpb())
        self.assertEqual(result, FileSystemType.FAT12)

    def test_detect_exfat(self):
        result = detect_fs_type(_make_exfat_bpb())
        self.assertEqual(result, FileSystemType.EXFAT)

    def test_detect_empty(self):
        result = detect_fs_type(bytes(512))
        self.assertEqual(result, FileSystemType.UNKNOWN)

    def test_detect_too_short(self):
        result = detect_fs_type(bytes(100))
        self.assertEqual(result, FileSystemType.UNKNOWN)

    def test_detect_random_data(self):
        import random
        random.seed(42)
        data = bytes(random.randint(0, 255) for _ in range(512))
        result = detect_fs_type(data)
        self.assertEqual(result, FileSystemType.UNKNOWN)

    def test_detect_ntfs_invalid_bps(self):
        data = bytearray(_make_ntfs_bpb())
        struct.pack_into("<H", data, 0x0B, 2048)  # 合法但与 NTFS OEM 组合
        result = detect_fs_type(bytes(data))
        self.assertEqual(result, FileSystemType.NTFS)  # still valid NTFS

    def test_detect_fat32_no_signature(self):
        """无 0x55AA 签名的 FAT BPB 应被拒绝。"""
        data = bytearray(_make_fat32_bpb())
        struct.pack_into("<H", data, 0x1FE, 0x0000)
        result = detect_fs_type(bytes(data))
        self.assertEqual(result, FileSystemType.UNKNOWN)

    def test_detect_fat_invalid_bps(self):
        data = bytearray(_make_fat16_bpb())
        struct.pack_into("<H", data, 0x0B, 0)  # 无效
        result = detect_fs_type(bytes(data))
        self.assertEqual(result, FileSystemType.UNKNOWN)

    def test_detect_fat_zero_reserved(self):
        data = bytearray(_make_fat16_bpb())
        struct.pack_into("<H", data, 0x0E, 0)
        result = detect_fs_type(bytes(data))
        self.assertEqual(result, FileSystemType.UNKNOWN)


class TestNTFSBootSectorAdapter(unittest.TestCase):
    """NTFS 引导扇区适配器测试。"""

    def test_parse_valid(self):
        bs = NTFSBootSectorAdapter.from_bytes(_make_ntfs_bpb())
        self.assertIsNotNone(bs)
        self.assertEqual(bs.bytes_per_sector, 512)
        self.assertEqual(bs.sectors_per_cluster, 8)
        self.assertEqual(bs.cluster_size, 4096)
        self.assertEqual(bs.fs_type(), FileSystemType.NTFS)
        self.assertEqual(bs.total_sectors, 1000000)
        self.assertAlmostEqual(bs.volume_size(), 1000000 * 512)

    def test_parse_invalid(self):
        bs = NTFSBootSectorAdapter.from_bytes(bytes(512))
        self.assertIsNone(bs)

    def test_inner_accessible(self):
        bs = NTFSBootSectorAdapter.from_bytes(_make_ntfs_bpb())
        self.assertIsNotNone(bs.inner)
        self.assertEqual(bs.mft_record_size, 1024)


class TestFATBootSector(unittest.TestCase):
    """FAT 引导扇区解析测试。"""

    def test_parse_fat32(self):
        bs = FATBootSector.from_bytes(_make_fat32_bpb())
        self.assertIsNotNone(bs)
        self.assertEqual(bs.fat_type(), FileSystemType.FAT32)
        self.assertEqual(bs.bytes_per_sector, 512)
        self.assertEqual(bs.cluster_size, 512 * 8)
        self.assertEqual(bs.root_cluster, 2)
        self.assertTrue(bs.root_dir_sectors() == 0)  # FAT32 根目录不在固定区域

    def test_parse_fat16(self):
        bs = FATBootSector.from_bytes(_make_fat16_bpb())
        self.assertIsNotNone(bs)
        self.assertEqual(bs.fat_type(), FileSystemType.FAT16)
        self.assertEqual(bs.root_entry_count, 512)
        self.assertGreater(bs.root_dir_offset(), 0)
        self.assertGreater(bs.root_dir_size(), 0)

    def test_parse_fat12(self):
        bs = FATBootSector.from_bytes(_make_fat12_bpb())
        self.assertIsNotNone(bs)
        self.assertEqual(bs.fat_type(), FileSystemType.FAT12)
        self.assertEqual(bs.bytes_per_sector, 512)
        self.assertEqual(bs.total_sectors, 2880)

    def test_fat32_offsets(self):
        bs = FATBootSector.from_bytes(_make_fat32_bpb(fat_size=4000))
        self.assertIsNotNone(bs)
        # FAT 表应在 reserved_sectors 之后
        self.assertEqual(bs.fat_table_offset(), 32 * 512)
        # 数据区应在 FAT 表之后
        self.assertGreater(bs.data_start_offset(), bs.fat_table_offset())

    def test_fat16_cluster_count(self):
        bs = FATBootSector.from_bytes(_make_fat16_bpb())
        self.assertIsNotNone(bs)
        # FAT16: 4085 <= cluster_count < 65525
        self.assertGreaterEqual(bs.cluster_count, 4085)
        self.assertLess(bs.cluster_count, 65525)

    def test_parse_invalid(self):
        bs = FATBootSector.from_bytes(bytes(512))
        self.assertIsNone(bs)

    def test_cluster_to_offset(self):
        bs = FATBootSector.from_bytes(_make_fat32_bpb())
        self.assertIsNotNone(bs)
        # 簇 2 应映射到数据区起始
        self.assertEqual(bs.cluster_to_offset(2), bs.data_start_offset())
        # 簇 3 应在簇 2 之后一个簇大小
        self.assertEqual(bs.cluster_to_offset(3), bs.data_start_offset() + bs.cluster_size)


class TestExFATBootSector(unittest.TestCase):
    """exFAT 引导扇区解析测试。"""

    def test_parse_valid(self):
        bs = ExFATBootSector.from_bytes(_make_exfat_bpb())
        self.assertIsNotNone(bs)
        self.assertEqual(bs.fs_type(), FileSystemType.EXFAT)
        self.assertEqual(bs.bytes_per_sector, 512)
        self.assertEqual(bs.sectors_per_cluster, 8)
        self.assertEqual(bs.cluster_size, 4096)
        self.assertEqual(bs.total_sectors, 2000000)
        self.assertEqual(bs.root_dir_cluster, 2)

    def test_parse_invalid(self):
        bs = ExFATBootSector.from_bytes(bytes(512))
        self.assertIsNone(bs)

    def test_cluster_to_offset(self):
        bs = ExFATBootSector.from_bytes(_make_exfat_bpb())
        self.assertIsNotNone(bs)
        expected = bs.cluster_heap_offset * bs.bytes_per_sector
        self.assertEqual(bs.cluster_to_offset(2), expected)

    def test_volume_size(self):
        bs = ExFATBootSector.from_bytes(_make_exfat_bpb(volume_length=1000000))
        self.assertIsNotNone(bs)
        self.assertEqual(bs.volume_size(), 1000000 * 512)


class TestCreateBootSector(unittest.TestCase):
    """create_boot_sector 工厂函数测试。"""

    def test_create_ntfs(self):
        bs = create_boot_sector(FileSystemType.NTFS, _make_ntfs_bpb())
        self.assertIsInstance(bs, NTFSBootSectorAdapter)

    def test_create_fat32(self):
        bs = create_boot_sector(FileSystemType.FAT32, _make_fat32_bpb())
        self.assertIsInstance(bs, FATBootSector)
        self.assertEqual(bs.fat_type(), FileSystemType.FAT32)

    def test_create_fat16(self):
        bs = create_boot_sector(FileSystemType.FAT16, _make_fat16_bpb())
        self.assertIsInstance(bs, FATBootSector)

    def test_create_exfat(self):
        bs = create_boot_sector(FileSystemType.EXFAT, _make_exfat_bpb())
        self.assertIsInstance(bs, ExFATBootSector)

    def test_create_unknown(self):
        bs = create_boot_sector(FileSystemType.UNKNOWN, bytes(512))
        self.assertIsNone(bs)


class TestPartitionScannerHelpers(unittest.TestCase):
    """分区扫描器辅助函数测试。"""

    def test_mbr_type_mapping(self):
        from core.partition_scanner import _mbr_type_to_name
        self.assertEqual(_mbr_type_to_name(0x07), "NTFS/exFAT")
        self.assertEqual(_mbr_type_to_name(0x01), "FAT12")
        self.assertEqual(_mbr_type_to_name(0x04), "FAT16")
        self.assertEqual(_mbr_type_to_name(0x06), "FAT16")
        self.assertEqual(_mbr_type_to_name(0x0E), "FAT16")
        self.assertEqual(_mbr_type_to_name(0x0B), "FAT32")
        self.assertEqual(_mbr_type_to_name(0x0C), "FAT32")
        self.assertEqual(_mbr_type_to_name(0x82), "0x82")

    def test_gpt_guid_mapping(self):
        from core.partition_scanner import _gpt_guid_to_name
        from core.partition_scanner import _GPT_BASIC_DATA_GUID, _GPT_EFI_SYSTEM_GUID
        self.assertEqual(_gpt_guid_to_name(_GPT_BASIC_DATA_GUID), "NTFS/exFAT")
        self.assertEqual(_gpt_guid_to_name(_GPT_EFI_SYSTEM_GUID), "FAT32 (EFI)")
        self.assertTrue(_gpt_guid_to_name("deadbeef").startswith("GPT("))


if __name__ == "__main__":
    unittest.main()
